"""Uzum Checkout: платёжная форма Uzum Bank для карт Uzcard, Humo, Visa и Mastercard.

По документации https://developer.uzumbank.uz/checkout/ : /api/v1/payment/register,
/api/v1/payment/getOrderStatus, /api/v1/acquiring/refund, заголовки X-Terminal-Id и X-API-Key.
Подпись callback в документации не описана, поэтому callback ничего не решает сам:
статус всегда перепроверяется запросом getOrderStatus с нашим ключом.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.models import Payment, PaymentStatus
from app.services.payments import core

UZS = 860


class UzumAdapter(core.Adapter):
    refund_note = "Uzum: qaytarish faqat COMPLETED holatidagi to‘lov uchun."

    def __init__(self, code: str, title: str) -> None:
        self.code, self.title = code, title

    def configured(self, settings: Settings) -> bool:
        return bool(
            settings.uzum_base_url
            and settings.uzum_terminal_id
            and settings.uzum_api_key.get_secret_value()
        )

    def _headers(self, settings: Settings, **extra: str) -> dict:
        return {
            "Content-Type": "application/json",
            "Content-Language": "uz-UZ",
            "X-Terminal-Id": settings.uzum_terminal_id,
            "X-API-Key": settings.uzum_api_key.get_secret_value(),
            **extra,
        }

    async def _call(self, settings: Settings, path: str, body: dict, **headers: str) -> dict:
        url = settings.uzum_base_url.rstrip("/") + path
        answer = await core.http_json("POST", url, self._headers(settings, **headers), body)
        if answer.get("errorCode") != 0:
            raise core.PaymentError(f"Uzum: xato {answer.get('errorCode')}")
        return answer.get("result") or {}

    async def start(self, payment, order, settings, return_url):
        result = await self._call(
            settings,
            "/api/v1/payment/register",
            {
                "amount": payment.amount,
                "clientId": f"order-{order.id}",
                "currency": UZS,
                "paymentDetails": f"Mehribon buyurtma №{order.id}",
                "viewType": "REDIRECT",
                "sessionTimeoutSecs": 1800,
                "successUrl": return_url,
                "failureUrl": return_url,
                "orderNumber": str(payment.id),
                "paymentParams": {"operationType": "PAYMENT", "payType": "ONE_STEP"},
            },
        )
        if not result.get("orderId") or not result.get("paymentRedirectUrl"):
            raise core.PaymentError("Uzum: to‘lov sahifasi berilmadi")
        payment.provider_txn_id = str(result["orderId"])
        return result["paymentRedirectUrl"]

    async def refund(self, payment, settings):
        operation = str(uuid.uuid4())  # ключ идемпотентности возврата
        await self._call(
            settings,
            "/api/v1/acquiring/refund",
            {"orderId": payment.provider_txn_id, "amount": payment.amount},
            **{"X-Operation-Id": operation},
        )
        # деньги вернутся после обработки: подтверждение придёт статусом REFUNDED
        return core.RefundResult("pending", operation)

    async def check(self, session: AsyncSession, payment: Payment, settings: Settings) -> None:
        result = await self._call(
            settings, "/api/v1/payment/getOrderStatus", {"orderId": payment.provider_txn_id}
        )
        status = result.get("status")
        amount = result.get("amount")
        if amount is not None and amount != payment.amount:
            payment.error = "Uzum: summa mos emas"
            await core.audit(session, payment.order_id, self.code, "amount_mismatch", payment)
            return
        waiting = payment.status in (PaymentStatus.CREATED, PaymentStatus.PENDING)
        if status == "COMPLETED" and waiting:
            await core.mark_paid(session, payment, self.code)
        elif status == "DECLINED" and waiting:
            payment.status, payment.cancelled_at = PaymentStatus.FAILED, core.now()
            await core.audit(session, payment.order_id, self.code, "declined", payment)
        elif status == "REFUNDED" and payment.status == PaymentStatus.SUCCESS:
            await core.provider_refunded(session, payment, self.code)


async def find(session: AsyncSession, order_id: str) -> Payment | None:
    return await session.scalar(
        select(Payment)
        .where(Payment.provider.in_(("uzum", "card")), Payment.provider_txn_id == order_id)
        .with_for_update()
    )
