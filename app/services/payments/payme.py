"""Payme Business: Merchant API (JSON-RPC, Payme вызывает нас) и чек по методу GET.

По документации https://developer.help.paycom.uz/ : protokol-merchant-api, metody-merchant-api,
initsializatsiya-platezhey/otpravka-cheka-po-metodu-get.
Возврат мерчант делает в кабинете Payme Business; Payme присылает CancelTransaction.
"""

import base64
import binascii
import hmac
import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.models import OrderStatus, Payment, PaymentState, PaymentStatus
from app.services.payments import core

TIMEOUT_MS = 43_200_000  # 12 часов: после этого Payme отменяет транзакцию с причиной 4
ACCOUNT_FIELD = "order_id"  # поле Account в настройках кассы; значение — номер попытки оплаты

STATE = {
    PaymentStatus.PENDING: 1,
    PaymentStatus.SUCCESS: 2,
    PaymentStatus.CANCELLED: -1,
    PaymentStatus.FAILED: -1,
    PaymentStatus.REFUNDED: -2,
}


def _ms(moment) -> int:
    return int(moment.timestamp() * 1000) if moment else 0


def _now_ms() -> int:
    return int(time.time() * 1000)


class Fail(Exception):
    def __init__(self, code: int, uz: str, ru: str, en: str, data: str | None = None) -> None:
        self.error = {"code": code, "message": {"uz": uz, "ru": ru, "en": en}}
        if data:
            self.error["data"] = data


NOT_FOUND = (-31003, "Tranzaksiya topilmadi", "Транзакция не найдена", "Transaction not found")
CANNOT = (-31008, "Amalni bajarib bo‘lmaydi", "Невозможно выполнить операцию", "Unable to perform")
WRONG_AMOUNT = (-31001, "Noto‘g‘ri summa", "Неверная сумма", "Incorrect amount")
BAD_REQUEST = (-32600, "Noto‘g‘ri so‘rov", "Неверный запрос", "Invalid request")


class PaymeAdapter(core.Adapter):
    code, title = "payme", "Payme"
    refund_note = (
        "Payme: pul Payme Business kabinetida qaytariladi. Payme CancelTransaction "
        "yuborgach, to‘lov holati avtomatik «qaytarilgan» bo‘ladi."
    )

    def configured(self, settings: Settings) -> bool:
        return bool(
            settings.payme_merchant_id
            and settings.payme_login
            and settings.payme_key.get_secret_value()
        )

    async def start(self, payment, order, settings, return_url):
        params = (
            f"m={settings.payme_merchant_id};ac.{ACCOUNT_FIELD}={payment.id};"
            f"a={payment.amount};c={return_url};l=uz"
        )
        encoded = base64.b64encode(params.encode()).decode()
        return f"{settings.payme_checkout_url.rstrip('/')}/{encoded}"


def authorized(header: str, settings: Settings) -> bool:
    """Basic base64(login:password); пароль — ключ кассы."""
    if not header.startswith("Basic ") or not settings.payme_key.get_secret_value():
        return False
    try:
        login, _, password = base64.b64decode(header[6:]).decode().partition(":")
    except (binascii.Error, UnicodeDecodeError):
        return False
    return hmac.compare_digest(login, settings.payme_login) and hmac.compare_digest(
        password, settings.payme_key.get_secret_value()
    )


async def _by_account(session: AsyncSession, params: dict) -> Payment:
    account = params.get("account")
    amount = params.get("amount")
    if not isinstance(account, dict) or not isinstance(amount, int):
        raise Fail(*BAD_REQUEST)
    try:
        payment_id = int(str(account.get(ACCOUNT_FIELD, "")))
    except ValueError:
        payment_id = 0
    payment = await session.get(Payment, payment_id, with_for_update=True) if payment_id else None
    if payment is None or payment.provider != "payme":
        raise Fail(
            -31050, "Buyurtma topilmadi", "Заказ не найден", "Order not found", ACCOUNT_FIELD
        )
    order = await core.lock_order(session, payment.order_id)
    if order.payment_state != PaymentState.PENDING or payment.status not in (
        PaymentStatus.CREATED,
        PaymentStatus.PENDING,
    ):
        raise Fail(
            -31051,
            "Buyurtma to‘langan yoki bekor qilingan",
            "Заказ уже оплачен или отменён",
            "Order is already paid or cancelled",
            ACCOUNT_FIELD,
        )
    if amount != payment.amount:
        raise Fail(*WRONG_AMOUNT)
    return payment


async def _by_id(session: AsyncSession, params: dict) -> Payment:
    payment = await session.scalar(
        select(Payment)
        .where(Payment.provider == "payme", Payment.provider_txn_id == str(params.get("id")))
        .with_for_update()
    )
    if payment is None:
        raise Fail(*NOT_FOUND)
    return payment


async def _expire(session: AsyncSession, payment: Payment) -> bool:
    if payment.status == PaymentStatus.PENDING and _now_ms() - payment.provider_time > TIMEOUT_MS:
        await core.mark_cancelled(session, payment, "payme", 4)
        return True
    return False


def _result(payment: Payment) -> dict:
    performed = payment.status in (PaymentStatus.SUCCESS, PaymentStatus.REFUNDED)
    return {
        "create_time": _ms(payment.started_at),
        "perform_time": _ms(payment.paid_at) if performed else 0,
        "cancel_time": _ms(payment.cancelled_at),
        "transaction": str(payment.id),
        "state": STATE[payment.status],
        "reason": payment.cancel_reason,
    }


def _pick(payment: Payment, *keys: str) -> dict:
    result = _result(payment)
    return {key: result[key] for key in keys}


async def _check_perform(session, params):
    await _by_account(session, params)
    return {"allow": True}, None


async def _create(session, params):
    if not isinstance(params.get("id"), str) or not isinstance(params.get("time"), int):
        raise Fail(*BAD_REQUEST)
    existing = await session.scalar(
        select(Payment)
        .where(Payment.provider == "payme", Payment.provider_txn_id == params["id"])
        .with_for_update()
    )
    if existing:
        # повтор того же запроса: тот же ответ
        if existing.status != PaymentStatus.PENDING or await _expire(session, existing):
            raise Fail(*CANNOT)
        return _pick(existing, "create_time", "transaction", "state"), existing
    payment = await _by_account(session, params)
    if payment.status == PaymentStatus.PENDING:
        raise Fail(
            -31052,
            "Buyurtma boshqa to‘lovni kutmoqda",
            "Заказ ожидает другую оплату",
            "Order is waiting for another payment",
            ACCOUNT_FIELD,
        )
    payment.status, payment.started_at = PaymentStatus.PENDING, core.now()
    payment.provider_txn_id, payment.provider_time = params["id"], params["time"]
    await core.audit(session, payment.order_id, "payme", "created", payment)
    return _pick(payment, "create_time", "transaction", "state"), payment


async def _perform(session, params):
    payment = await _by_id(session, params)
    if payment.status == PaymentStatus.PENDING:
        if await _expire(session, payment):
            raise Fail(*CANNOT)
        if not await core.mark_paid(session, payment, "payme"):
            raise Fail(*CANNOT)
    if payment.status != PaymentStatus.SUCCESS:
        raise Fail(*CANNOT)
    return _pick(payment, "transaction", "perform_time", "state"), payment


async def _cancel(session, params):
    payment = await _by_id(session, params)
    reason = params.get("reason") if isinstance(params.get("reason"), int) else None
    if payment.status == PaymentStatus.PENDING:
        await core.mark_cancelled(session, payment, "payme", reason)
    elif payment.status == PaymentStatus.SUCCESS:
        order = await core.lock_order(session, payment.order_id)
        if order.status == OrderStatus.DONE:
            raise Fail(
                -31007,
                "Buyurtma bajarilgan, bekor qilib bo‘lmaydi",
                "Заказ выполнен. Невозможно отменить транзакцию",
                "Order is completed, cannot cancel",
            )
        await core.provider_refunded(session, payment, "payme", reason)
    return _pick(payment, "transaction", "cancel_time", "state"), payment


async def _check(session, params):
    payment = await _by_id(session, params)
    return _result(payment), payment


async def _statement(session, params):
    start, end = params.get("from"), params.get("to")
    if not isinstance(start, int) or not isinstance(end, int):
        raise Fail(*BAD_REQUEST)
    rows = await session.scalars(
        select(Payment)
        .where(
            Payment.provider == "payme",
            Payment.provider_time >= start,
            Payment.provider_time <= end,
        )
        .order_by(Payment.provider_time)
    )
    transactions = [
        {
            "id": payment.provider_txn_id,
            "time": payment.provider_time,
            "amount": payment.amount,
            "account": {ACCOUNT_FIELD: str(payment.id)},
            **_result(payment),
        }
        for payment in rows
    ]
    return {"transactions": transactions}, None


METHODS = {
    "CheckPerformTransaction": _check_perform,
    "CreateTransaction": _create,
    "PerformTransaction": _perform,
    "CancelTransaction": _cancel,
    "CheckTransaction": _check,
    "GetStatement": _statement,
}


async def handle(session: AsyncSession, body: object, auth_header: str, settings: Settings):
    """Ответ всегда с HTTP 200: ошибки Payme передаются в поле error."""
    request_id = body.get("id") if isinstance(body, dict) else None
    method = str(body.get("method", "")) if isinstance(body, dict) else ""
    params = body.get("params") if isinstance(body, dict) else None
    payment, response = None, {"id": request_id}
    try:
        if not authorized(auth_header, settings):
            raise Fail(-32504, "Ruxsat yo‘q", "Недостаточно привилегий", "Insufficient privileges")
        if not isinstance(params, dict):
            raise Fail(*BAD_REQUEST)
        handler = METHODS.get(method)
        if handler is None:
            raise Fail(-32601, "Metod topilmadi", "Метод не найден", "Method not found", method)
        response["result"], payment = await handler(session, params)
    except Fail as fail:
        response["error"] = fail.error
    error_code = response.get("error", {}).get("code")
    # без авторизации тело не сохраняем: это может быть кто угодно
    logged = params if isinstance(params, dict) and error_code != -32504 else {}
    core.log_webhook(session, "payme", method[:40] or "?", logged, payment, error_code)
    await session.commit()  # в том числе отмена по таймауту перед ошибкой -31008
    return response
