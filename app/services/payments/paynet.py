"""Paynet: протокол UWS 3.4 (JSON-RPC 2.0, Paynet вызывает наш адрес).

Спецификация: https://paynet.uz/developer-guide/OpenAPI%20(UWS)%20in%20Uzbek%20(Latin).yaml
Ссылки на оплату у Paynet нет: клиент находит наш сервис в приложении или кассе Paynet
и вводит номер заказа. Поле `order_id` в `fields` мы сами указываем в анкете
«Texnik o‘zaro aloqa tartibi».
"""

import base64
import binascii
import hmac
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.business import TASHKENT
from app.config import Settings
from app.db.models import Order, OrderStatus, Payment, PaymentState, PaymentStatus
from app.services.payments import core

FIELD = "order_id"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


class Fail(Exception):
    def __init__(self, code: int, message: str) -> None:
        self.error = {"code": code, "message": message}


class PaynetAdapter(core.Adapter):
    code, title = "paynet", "Paynet"
    refund_note = "Paynet: qaytarishni Paynet o‘zi CancelTransaction orqali boshlaydi."

    def configured(self, settings: Settings) -> bool:
        return bool(
            settings.paynet_service_id
            and settings.paynet_login
            and settings.paynet_password.get_secret_value()
        )


def authorized(header: str, settings: Settings) -> bool:
    if not header.startswith("Basic ") or not settings.paynet_password.get_secret_value():
        return False
    try:
        login, _, password = base64.b64decode(header[6:]).decode().partition(":")
    except (binascii.Error, UnicodeDecodeError):
        return False
    return hmac.compare_digest(login, settings.paynet_login) and hmac.compare_digest(
        password, settings.paynet_password.get_secret_value()
    )


def _stamp(moment: datetime | None = None) -> str:
    return (moment or core.now()).astimezone(TASHKENT).strftime(DATE_FORMAT)


async def _open_payment(session: AsyncSession, params: dict) -> Payment:
    """Ожидающая оплаты попытка Paynet по номеру заказа из fields."""
    fields = params.get("fields")
    try:
        order_id = int(str(fields.get(FIELD))) if isinstance(fields, dict) else 0
    except ValueError:
        order_id = 0
    order = await core.lock_order(session, order_id) if order_id else None
    payment = None
    if order is not None and order.payment_state == PaymentState.PENDING:
        payment = await session.scalar(
            select(Payment)
            .where(
                Payment.order_id == order.id,
                Payment.provider == "paynet",
                Payment.status.in_((PaymentStatus.CREATED, PaymentStatus.PENDING)),
            )
            .order_by(Payment.id.desc())
            .with_for_update()
        )
    if payment is None:
        raise Fail(302, "Buyurtma topilmadi")
    return payment


async def _by_txn(session: AsyncSession, params: dict) -> Payment | None:
    return await session.scalar(
        select(Payment)
        .where(
            Payment.provider == "paynet",
            Payment.provider_txn_id == str(params.get("transactionId")),
        )
        .with_for_update()
    )


async def _information(session, params):
    payment = await _open_payment(session, params)
    fields = {FIELD: str(payment.order_id), "amount": str(payment.amount)}
    return {"status": 0, "timestamp": _stamp(), "fields": fields}, payment


async def _perform(session, params):
    if not isinstance(params.get("amount"), int) or not isinstance(
        params.get("transactionId"), int
    ):
        raise Fail(411, "Majburiy parametrlar ko‘rsatilmagan")
    if await _by_txn(session, params):
        raise Fail(201, "Tranzaksiya mavjud")
    payment = await _open_payment(session, params)
    if params["amount"] != payment.amount:
        raise Fail(413, "Noto‘g‘ri summa")
    payment.provider_txn_id = str(params["transactionId"])
    payment.status, payment.started_at = PaymentStatus.PENDING, core.now()
    if not await core.mark_paid(session, payment, "paynet"):
        raise Fail(302, "Buyurtma topilmadi")
    result = {"providerTrnId": payment.id, "timestamp": _stamp(payment.paid_at)}
    return {**result, "fields": {FIELD: str(payment.order_id)}}, payment


async def _check(session, params):
    payment = await _by_txn(session, params)
    if payment is None:
        # неизвестная транзакция — не ошибка, а состояние 3
        return {"providerTrnId": 0, "timestamp": _stamp(), "transactionState": 3}, None
    state = 1 if payment.status == PaymentStatus.SUCCESS else 2
    return {"providerTrnId": payment.id, "timestamp": _stamp(), "transactionState": state}, payment


async def _cancel(session, params):
    payment = await _by_txn(session, params)
    if payment is None:
        raise Fail(203, "Tranzaksiya topilmadi")
    if payment.status != PaymentStatus.SUCCESS:
        raise Fail(202, "Tranzaksiya bekor qilingan")
    order = await session.get(Order, payment.order_id)
    if order.status == OrderStatus.DONE:
        raise Fail(306, "Buyurtma bajarilgan, bekor qilish muddati tugagan")
    await core.provider_refunded(session, payment, "paynet")
    return {"providerTrnId": payment.id, "timestamp": _stamp(), "transactionState": 2}, payment


async def _statement(session, params):
    try:
        start, end = (
            datetime.strptime(str(params.get(key)), DATE_FORMAT).replace(tzinfo=TASHKENT)
            for key in ("dateFrom", "dateTo")
        )
    except ValueError as error:
        raise Fail(414, "Sana va vaqt formati noto‘g‘ri") from error
    rows = await session.scalars(
        select(Payment)
        .where(
            Payment.provider == "paynet",
            Payment.status == PaymentStatus.SUCCESS,
            Payment.paid_at >= start,
            Payment.paid_at <= end,
        )
        .order_by(Payment.paid_at)
    )
    statements = [
        {
            "amount": payment.amount,
            "transactionId": int(payment.provider_txn_id),
            "providerTrnId": payment.id,
            "timestamp": _stamp(payment.paid_at),
        }
        for payment in rows
    ]
    return {"statements": statements}, None


METHODS = {
    "GetInformation": _information,
    "PerformTransaction": _perform,
    "CheckTransaction": _check,
    "CancelTransaction": _cancel,
    "GetStatement": _statement,
}


async def handle(session: AsyncSession, body: object, settings: Settings) -> dict:
    """Вызывается только после проверки Basic Auth (иначе HTTP 401)."""
    request_id = body.get("id") if isinstance(body, dict) else None
    method = str(body.get("method", "")) if isinstance(body, dict) else ""
    params = body.get("params") if isinstance(body, dict) else None
    payment, response = None, {"jsonrpc": "2.0", "id": request_id}
    try:
        if not isinstance(params, dict):
            raise Fail(-32600, "Invalid Request")
        handler = METHODS.get(method)
        if handler is None:
            raise Fail(-32601, "Method not found")
        if params.get("serviceId") != settings.paynet_service_id:
            raise Fail(305, "Xizmat topilmadi")
        response["result"], payment = await handler(session, params)
    except Fail as fail:
        response["error"] = fail.error
    error_code = response.get("error", {}).get("code")
    core.log_webhook(session, "paynet", method[:40] or "?", params or {}, payment, error_code)
    await session.commit()
    return response
