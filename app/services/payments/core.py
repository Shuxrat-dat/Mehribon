"""Payment Engine: общая логика оплаты заказа, одна для всех провайдеров.

Провайдер (адаптер) умеет только своё: выдать ссылку на оплату, понять свой callback,
попросить возврат. Статусы заказа и попытки меняют функции этого модуля — в транзакции
и с блокировкой строки заказа, поэтому один заказ нельзя оплатить дважды.
"""

import json
import logging
from dataclasses import dataclass
from datetime import datetime

import aiohttp
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.business import TASHKENT
from app.config import Settings
from app.db.models import (
    Order,
    Payment,
    PaymentAuditLog,
    PaymentProvider,
    PaymentState,
    PaymentStatus,
    PaymentWebhookLog,
    Refund,
)

logger = logging.getLogger(__name__)

# провайдеры, у которых может быть статический QR для ручной оплаты
QR_PROVIDERS = ("click", "payme", "paynet")


class PaymentError(Exception):
    """Понятный текст для клиента или админа."""


class NotSupported(PaymentError):
    """У провайдера нет такого API: ничего не имитируем, только объясняем."""


@dataclass(frozen=True)
class Method:
    code: str  # что выбрал клиент
    title: str
    provider: str  # чей адаптер проводит оплату
    logo: str


METHODS = {
    method.code: method
    for method in (
        Method("click", "Click", "click", "click.svg"),
        Method("payme", "Payme", "payme", "payme.svg"),
        Method("paynet", "Paynet", "paynet", "paynet.svg"),
        Method("uzum", "Uzum Bank", "uzum", "uzum.svg"),
        # Visa и Mastercard принимает платёжная форма Uzum Checkout (терминал «card»)
        Method("visa", "Visa", "card", "visa.svg"),
        Method("mastercard", "Mastercard", "card", "mastercard.svg"),
    )
}


@dataclass(frozen=True)
class RefundResult:
    status: str  # success — провайдер уже вернул; pending — ждём подтверждения
    reference: str | None = None


class Adapter:
    """Общий вид адаптера. Новый провайдер — новый подкласс, логика заказов не меняется."""

    code = ""
    title = ""
    refund_note = "Bu provayder orqali qaytarish API yo‘q."

    def configured(self, settings: Settings) -> bool:
        return False

    async def start(
        self, payment: Payment, order: Order, settings: Settings, return_url: str
    ) -> str | None:
        """Адрес страницы оплаты или None, если клиент платит сам в приложении провайдера."""
        return None

    async def refund(self, payment: Payment, settings: Settings) -> RefundResult:
        raise NotSupported(self.refund_note)

    async def check(self, session: AsyncSession, payment: Payment, settings: Settings) -> None:
        """Серверная проверка статуса у провайдера, если такой метод есть."""


ADAPTERS: dict[str, Adapter] = {}  # заполняет __init__.py


def is_live(settings: Settings, provider: str) -> bool:
    return provider in {part.strip() for part in settings.payments_live.split(",")}


def now() -> datetime:
    return datetime.now(TASHKENT)


@dataclass(frozen=True)
class Option:
    method: Method
    mode: str  # online, manual (статический QR) или off
    qr_image: str | None = None


async def options(session: AsyncSession, settings: Settings) -> list[Option]:
    rows = {row.code: row for row in await session.scalars(select(PaymentProvider))}
    result = []
    for method in METHODS.values():
        row = rows.get(method.provider)
        mode, qr = "off", None
        if row is not None and row.is_enabled:
            if ADAPTERS[method.provider].configured(settings):
                mode = "online"
            elif row.qr_image and method.provider in QR_PROVIDERS:
                mode, qr = "manual", row.qr_image
        result.append(Option(method, mode, qr))
    return result


async def audit(
    session: AsyncSession, order_id: int, actor: str, action: str, payment=None, detail=None
) -> None:
    session.add(
        PaymentAuditLog(
            order_id=order_id,
            payment_id=payment.id if payment else None,
            actor=actor[:50],
            action=action,
            detail=detail[:300] if detail else None,
        )
    )


# ключи, которые не сохраняются в журнале callback
_SECRET_PARTS = ("sign", "password", "key", "token", "phone", "card", "pan")


def log_webhook(
    session: AsyncSession,
    provider: str,
    action: str,
    body: dict,
    payment: Payment | None = None,
    error_code: object = None,
) -> None:
    def clean(value):
        if isinstance(value, dict):
            return {
                key: clean(item)
                for key, item in value.items()
                if not any(part in key.lower() for part in _SECRET_PARTS)
            }
        return value

    session.add(
        PaymentWebhookLog(
            provider=provider,
            action=action[:40],
            payment_id=payment.id if payment else None,
            error_code=None if error_code in (None, 0) else str(error_code)[:20],
            body=clean(body),
        )
    )


async def lock_order(session: AsyncSession, order_id: int) -> Order:
    return await session.scalar(
        select(Order)
        .where(Order.id == order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def start(
    session: AsyncSession, order_id: int, method_code: str, settings: Settings, base_url: str
) -> Payment:
    """Новая попытка оплаты. Сумма берётся из заказа, посчитанного на сервере."""
    order = await lock_order(session, order_id)
    if order is None:
        raise PaymentError("Buyurtma topilmadi")
    if order.payment_state == PaymentState.PAID:
        raise PaymentError("Bu buyurtma allaqachon to‘langan")
    if order.payment_state != PaymentState.PENDING:
        raise PaymentError("Bu buyurtma uchun onlayn to‘lov kutilmayapti")
    option = next(
        (o for o in await options(session, settings) if o.method.code == method_code), None
    )
    if option is None or option.mode == "off":
        raise PaymentError("Bu to‘lov usuli hozir ishlamayapti")

    # прежние выданные ссылки больше не нужны; начатые провайдером попытки не трогаем
    await session.execute(
        update(Payment)
        .where(Payment.order_id == order.id, Payment.status == PaymentStatus.CREATED)
        .values(status=PaymentStatus.CANCELLED, cancelled_at=now())
    )
    provider = option.method.provider if option.mode == "online" else "qr"
    payment = Payment(
        order_id=order.id,
        provider=provider,
        method=method_code,
        amount=order.total_price * 100,
        currency="UZS",
    )
    session.add(payment)
    await session.flush()
    if provider != "qr":
        try:
            payment.pay_url = await ADAPTERS[provider].start(
                payment, order, settings, f"{base_url}/pay/{order.id}/return"
            )
        except PaymentError as error:
            payment.status, payment.error = PaymentStatus.FAILED, str(error)[:200]
            await audit(session, order.id, "system", "start_failed", payment, str(error))
            await session.commit()
            raise
    order.payment_method = method_code
    await audit(session, order.id, "system", "started", payment, f"{method_code} via {provider}")
    await session.commit()
    return payment


async def mark_paid(session: AsyncSession, payment: Payment, actor: str) -> bool:
    """False — заказ уже оплачен другой попыткой: эту нельзя засчитать."""
    order = await lock_order(session, payment.order_id)
    if payment.status == PaymentStatus.SUCCESS:
        return True
    if order.payment_state in (PaymentState.PAID, PaymentState.REFUNDED):
        await audit(session, order.id, actor, "duplicate_rejected", payment)
        return False
    payment.status, payment.paid_at = PaymentStatus.SUCCESS, now()
    payment.started_at = payment.started_at or payment.paid_at
    payment.error = None
    order.payment_state = PaymentState.PAID
    await audit(session, order.id, actor, "paid", payment, f"{payment.amount} tiyin")
    return True


async def mark_cancelled(
    session: AsyncSession,
    payment: Payment,
    actor: str,
    reason: int | None = None,
    status: PaymentStatus = PaymentStatus.CANCELLED,
) -> None:
    payment.status, payment.cancelled_at, payment.cancel_reason = status, now(), reason
    if status == PaymentStatus.REFUNDED:
        order = await lock_order(session, payment.order_id)
        order.payment_state = PaymentState.REFUNDED
    await audit(session, payment.order_id, actor, status.value, payment, f"reason={reason}")


async def provider_refunded(session: AsyncSession, payment: Payment, actor: str, reason=None):
    """Провайдер сам сообщил о возврате (Payme, Paynet, Uzum): фиксируем и закрываем заявки."""
    await mark_cancelled(session, payment, actor, reason, PaymentStatus.REFUNDED)
    pending = (
        await session.scalars(
            select(Refund).where(Refund.payment_id == payment.id, Refund.status == "pending")
        )
    ).all()
    for refund in pending:
        refund.status, refund.confirmed_at = "success", now()
    if not pending:
        session.add(
            Refund(
                payment_id=payment.id,
                amount=payment.amount,
                status="success",
                admin=actor,
                confirmed_at=now(),
            )
        )


async def refund(session: AsyncSession, payment_id: int, admin: str, settings: Settings) -> Refund:
    payment = await session.get(Payment, payment_id, with_for_update=True)
    if payment is None or payment.status != PaymentStatus.SUCCESS:
        raise PaymentError("Faqat muvaffaqiyatli to‘lovni qaytarish mumkin")
    waiting = await session.scalar(
        select(Refund).where(Refund.payment_id == payment.id, Refund.status == "pending")
    )
    if waiting:
        raise PaymentError("Qaytarish so‘ralgan, provayder javobini kuting")
    if payment.provider == "qr":
        raise NotSupported("QR orqali to‘lov: pulni mijozga qo‘lda qaytaring.")
    adapter = ADAPTERS[payment.provider]
    if not adapter.configured(settings):
        raise NotSupported(f"{adapter.title} ulanmagan")
    try:
        result = await adapter.refund(payment, settings)
    except NotSupported:
        raise
    except PaymentError as error:
        record = Refund(
            payment_id=payment.id,
            amount=payment.amount,
            status="failed",
            admin=admin,
            error=str(error)[:200],
        )
        session.add(record)
        await audit(session, payment.order_id, admin, "refund_failed", payment, str(error))
        await session.commit()
        raise
    record = Refund(
        payment_id=payment.id,
        amount=payment.amount,
        status=result.status,
        provider_refund_id=result.reference,
        admin=admin,
    )
    session.add(record)
    await audit(session, payment.order_id, admin, "refund_requested", payment, result.status)
    if result.status == "success":
        record.confirmed_at = now()
        await mark_cancelled(session, payment, admin, status=PaymentStatus.REFUNDED)
    await session.commit()
    return record


async def claim_manual(session: AsyncSession, order_id: int) -> Payment:
    """Клиент нажал «To‘ladim». Это не оплата: админ сверит поступление и подтвердит."""
    order = await lock_order(session, order_id)
    payment = await session.scalar(
        select(Payment)
        .where(
            Payment.order_id == order_id,
            Payment.provider == "qr",
            Payment.status == PaymentStatus.CREATED,
        )
        .order_by(Payment.id.desc())
    )
    if order is None or payment is None or order.payment_state != PaymentState.PENDING:
        raise PaymentError("To‘lov topilmadi")
    payment.status, payment.started_at = PaymentStatus.PENDING, now()
    order.payment_state = PaymentState.AWAITING_MANUAL
    await audit(session, order_id, "client", "manual_claimed", payment)
    await session.commit()
    return payment


async def decide_manual(session: AsyncSession, payment_id: int, admin: str, approve: bool):
    payment = await session.get(Payment, payment_id, with_for_update=True)
    if payment is None or payment.provider != "qr" or payment.status != PaymentStatus.PENDING:
        raise PaymentError("Tekshiriladigan QR to‘lov topilmadi")
    if approve:
        if not await mark_paid(session, payment, admin):
            raise PaymentError("Buyurtma allaqachon boshqa to‘lov bilan to‘langan")
    else:
        payment.status, payment.cancelled_at = PaymentStatus.FAILED, now()
        order = await lock_order(session, payment.order_id)
        order.payment_state = PaymentState.PENDING
        await audit(session, payment.order_id, admin, "manual_rejected", payment)
    await session.commit()


async def http_json(method: str, url: str, headers: dict, body: dict | None = None) -> dict:
    """Запрос к API провайдера. Ключи в заголовках не попадают ни в логи, ни в ошибки."""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as client:
            async with client.request(method, url, headers=headers, json=body) as response:
                text = await response.text()
                return json.loads(text) if text else {}
    except (aiohttp.ClientError, TimeoutError, ValueError) as error:
        logger.warning("Платёжный API недоступен: %s", type(error).__name__)
        raise PaymentError("To‘lov tizimi javob bermadi. Birozdan keyin urinib ko‘ring.") from error
