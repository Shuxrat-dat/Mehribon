"""Click: SHOP API (Prepare/Complete), кнопка оплаты и Merchant API для отмены платежа.

По документации https://docs.click.uz/shop-api/requests, /shop-api/errors, /click-button,
/merchant-api/requests.
"""

import hashlib
import hmac
import time
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

from sqlalchemy.ext.asyncio import AsyncSession

from app.business import TASHKENT
from app.config import Settings
from app.db.models import Payment, PaymentState, PaymentStatus
from app.services.payments import core

PAY_URL = "https://my.click.uz/services/pay/"
API_URL = "https://api.click.uz/v2/merchant"

ERRORS = {
    0: "Success",
    -1: "SIGN CHECK FAILED!",
    -2: "Incorrect parameter amount",
    -3: "Action not found",
    -4: "Already paid",
    -5: "User does not exist",
    -6: "Transaction does not exist",
    -7: "Failed to update user",
    -8: "Error in request from click",
    -9: "Transaction cancelled",
}
PREPARE_FIELDS = (
    *("click_trans_id", "service_id", "click_paydoc_id", "merchant_trans_id", "amount"),
    *("action", "error", "error_note", "sign_time", "sign_string"),
)


def sign(form: dict, secret: str, complete: bool) -> str:
    parts = [form["click_trans_id"], form["service_id"], secret, form["merchant_trans_id"]]
    if complete:
        parts.append(form["merchant_prepare_id"])
    parts += [form["amount"], form["action"], form["sign_time"]]
    return hashlib.md5("".join(parts).encode()).hexdigest()


class ClickAdapter(core.Adapter):
    code, title = "click", "Click"

    def configured(self, settings: Settings) -> bool:
        return bool(
            settings.click_service_id
            and settings.click_merchant_id
            and settings.click_secret_key.get_secret_value()
        )

    async def start(self, payment, order, settings, return_url):
        amount = f"{payment.amount // 100}.{payment.amount % 100:02d}"  # формат N.NN
        query = {
            "service_id": settings.click_service_id,
            "merchant_id": settings.click_merchant_id,
            "amount": amount,
            "transaction_param": payment.id,  # придёт обратно как merchant_trans_id
            "return_url": return_url,
        }
        return f"{PAY_URL}?{urlencode(query)}"

    def _auth(self, settings: Settings) -> dict:
        stamp = str(int(time.time()))
        digest = hashlib.sha1((stamp + settings.click_secret_key.get_secret_value()).encode())
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Auth": f"{settings.click_merchant_user_id}:{digest.hexdigest()}:{stamp}",
        }

    async def refund(self, payment: Payment, settings: Settings) -> core.RefundResult:
        if not settings.click_merchant_user_id:
            raise core.NotSupported("Click: CLICK_MERCHANT_USER_ID kiritilmagan")
        day = payment.paid_at.astimezone(TASHKENT).date().isoformat()
        service = settings.click_service_id
        found = await core.http_json(
            "GET",
            f"{API_URL}/payment/status_by_mti/{service}/{payment.id}/{day}",
            self._auth(settings),
        )
        if found.get("error_code") != 0 or not found.get("payment_id"):
            raise core.PaymentError(f"Click: {found.get('error_note') or 'to‘lov topilmadi'}")
        # условия Click: только онлайн-карта и только текущий отчётный месяц
        reversed_ = await core.http_json(
            "DELETE",
            f"{API_URL}/payment/reversal/{service}/{found['payment_id']}",
            self._auth(settings),
        )
        if reversed_.get("error_code") != 0:
            raise core.PaymentError(f"Click: {reversed_.get('error_note') or 'rad etildi'}")
        return core.RefundResult("success", str(found["payment_id"]))


def _answer(form: dict, error: int, **extra) -> dict:
    answer = {
        "click_trans_id": form.get("click_trans_id"),
        "merchant_trans_id": form.get("merchant_trans_id"),
        "error": error,
        "error_note": ERRORS[error],
    }
    return {**answer, **extra}


async def handle(session: AsyncSession, form: dict, settings: Settings, complete: bool) -> dict:
    """Prepare (action=0) или Complete (action=1). Повторный запрос даёт тот же ответ."""
    answer, payment = await _handle(session, form, settings, complete)
    core.log_webhook(
        session, "click", "complete" if complete else "prepare", form, payment, answer["error"]
    )
    await session.commit()
    return answer


async def _handle(session, form, settings, complete):
    needed = (*PREPARE_FIELDS, "merchant_prepare_id") if complete else PREPARE_FIELDS
    if any(name not in form for name in needed):
        return _answer(form, -8), None
    expected = sign(form, settings.click_secret_key.get_secret_value(), complete)
    if not hmac.compare_digest(expected, form["sign_string"].lower()):
        return _answer(form, -1), None
    if form["action"] != ("1" if complete else "0"):
        return _answer(form, -3), None
    if form["service_id"] != str(settings.click_service_id):
        return _answer(form, -8), None
    try:
        payment_id = int(form["merchant_trans_id"])
        amount = Decimal(form["amount"]) * 100
        click_error = int(form["error"])
    except (ValueError, InvalidOperation):
        return _answer(form, -8), None

    payment = await session.get(Payment, payment_id, with_for_update=True)
    if payment is None or payment.provider != "click":
        return _answer(form, -5), None
    if amount != payment.amount:
        return _answer(form, -2), payment
    if complete and form["merchant_prepare_id"] != str(payment.id):
        return _answer(form, -6), payment
    if payment.status == PaymentStatus.SUCCESS:
        return _answer(form, -4), payment
    if payment.status not in (PaymentStatus.CREATED, PaymentStatus.PENDING):
        return _answer(form, -9), payment
    if click_error < 0:
        # Click сообщил об ошибке списания: попытку аннулируем
        await core.mark_cancelled(session, payment, "click", click_error)
        return _answer(form, -9), payment

    if not complete:
        order = await core.lock_order(session, payment.order_id)
        if order.payment_state != PaymentState.PENDING:
            return _answer(form, -4), payment
        payment.status, payment.started_at = PaymentStatus.PENDING, core.now()
        payment.provider_txn_id = form["click_trans_id"]
        await core.audit(session, payment.order_id, "click", "prepared", payment)
        return _answer(form, 0, merchant_prepare_id=payment.id), payment

    if not await core.mark_paid(session, payment, "click"):
        return _answer(form, -4), payment
    return _answer(form, 0, merchant_confirm_id=payment.id), payment
