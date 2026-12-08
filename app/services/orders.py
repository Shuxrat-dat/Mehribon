"""Правила заказа и смены статуса. Без Telegram, чтобы их было легко проверить."""

import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app import business
from app.business import TASHKENT
from app.db.models import DeliveryType, Order, OrderItem, OrderStatus, Unit
from app.services.menu import get_product


class InputError(ValueError):
    """Неверный ввод. Текст показывается клиенту."""


class ProductGone(Exception):
    pass


class PriceChanged(Exception):
    def __init__(self, price: int) -> None:
        self.price = price


def now() -> datetime:
    return datetime.now(TASHKENT)


def parse_quantity(text: str, unit: str) -> int:
    """Штуки для piece, граммы для kg."""
    text = text.strip().lower().replace(",", ".").removesuffix("kg").removesuffix("dona").strip()
    if unit == Unit.KG:
        if not re.fullmatch(r"[0-9]{1,2}(\.[0-9]{1,3})?", text):
            raise InputError("Og‘irlikni son bilan yozing, masalan: 1,5")
        grams = round(float(text) * 1000)
        if not business.MIN_GRAMS <= grams <= business.MAX_GRAMS:
            raise InputError(
                f"Og‘irlik {business.MIN_GRAMS // 1000} dan "
                f"{business.MAX_GRAMS // 1000} kg gacha bo‘lsin"
            )
        if (grams - business.MIN_GRAMS) % business.STEP_GRAMS:
            raise InputError("Og‘irlik 0,5 kg qadam bilan bo‘lsin, masalan: 1,5")
        return grams
    if not re.fullmatch(r"[0-9]{1,3}", text) or not 1 <= int(text) <= business.MAX_PIECES:
        raise InputError(f"Sonini 1 dan {business.MAX_PIECES} gacha yozing")
    return int(text)


def line_total(unit_price: int, quantity: int, unit: str) -> int:
    # цена за кг, количество в граммах: считаем только в целых числах
    return (unit_price * quantity + 500) // 1000 if unit == Unit.KG else unit_price * quantity


def amount_text(quantity: int, unit: str) -> str:
    if unit == Unit.KG:
        return f"{quantity / 1000:g}".replace(".", ",") + " kg"
    return f"{quantity} dona"


def parse_date(text: str, current: datetime) -> date:
    match = re.fullmatch(r"\s*([0-9]{1,2})[./]([0-9]{1,2})(?:[./]([0-9]{4}))?\s*", text)
    if not match:
        raise InputError("Sanani kun.oy ko‘rinishida yozing, masalan: 25.12")
    day, month, year = match.groups()
    today = current.date()
    try:
        value = date(int(year or today.year), int(month), int(day))
        if year is None and value < today:
            value = value.replace(year=today.year + 1)
    except ValueError as error:
        raise InputError("Bunday sana yo‘q") from error
    earliest = (current + timedelta(hours=business.MIN_LEAD_HOURS)).date()
    if not earliest <= value <= today + timedelta(days=business.MAX_DAYS_AHEAD):
        raise InputError(
            f"Buyurtma kamida {business.MIN_LEAD_HOURS} soat oldin va "
            f"ko‘pi bilan {business.MAX_DAYS_AHEAD} kun oldin qabul qilinadi"
        )
    return value


def make_due(day: date, text: str, current: datetime) -> datetime:
    match = re.fullmatch(r"\s*([0-9]{1,2})[:.]([0-9]{2})\s*", text)
    if not match or int(match[1]) > 23 or int(match[2]) > 59:
        raise InputError("Vaqtni soat:daqiqa ko‘rinishida yozing, masalan: 15:00")
    due = datetime.combine(day, time(int(match[1]), int(match[2])), TASHKENT)
    check_due(due, current)
    return due


def check_due(due: datetime, current: datetime) -> None:
    local = due.astimezone(TASHKENT)
    if not time(business.OPEN_HOUR) <= local.time() <= time(business.CLOSE_HOUR):
        raise InputError(f"Ish vaqtimiz {business.HOURS_TEXT}")
    if due < current + timedelta(hours=business.MIN_LEAD_HOURS):
        raise InputError(f"Buyurtma kamida {business.MIN_LEAD_HOURS} soat oldin qabul qilinadi")
    if local.date() > current.date() + timedelta(days=business.MAX_DAYS_AHEAD):
        raise InputError(f"Ko‘pi bilan {business.MAX_DAYS_AHEAD} kun oldin buyurtma bering")


def available_dates(current: datetime, count: int = 8) -> list[date]:
    earliest = current + timedelta(hours=business.MIN_LEAD_HOURS)
    first = earliest.date()
    if earliest.time() > time(business.CLOSE_HOUR):
        first += timedelta(days=1)
    return [first + timedelta(days=offset) for offset in range(count)]


def normalize_phone(text: str) -> str:
    digits = re.sub(r"[\s()+-]", "", text)
    if len(digits) == 9:
        digits = "998" + digits
    if not re.fullmatch(r"998[0-9]{9}", digits):
        raise InputError("Telefon raqamini +998 90 123 45 67 ko‘rinishida yozing")
    return "+" + digits


def clean_text(text: str, min_length: int, max_length: int) -> str:
    value = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    if not min_length <= len(value) <= max_length:
        raise InputError(f"Matn {min_length} dan {max_length} ta belgigacha bo‘lsin")
    return value


@dataclass
class Draft:
    key: uuid.UUID
    tg_user_id: int
    customer_name: str
    product_id: int
    unit_price: int  # цена, которую видел клиент
    quantity: int
    inscription: str | None
    due_at: datetime
    delivery_type: DeliveryType
    address: str | None
    phone: str


async def get_order(session: AsyncSession, *where) -> Order | None:
    return await session.scalar(select(Order).options(selectinload(Order.items)).where(*where))


async def create_order(
    session: AsyncSession, draft: Draft, current: datetime
) -> tuple[Order, bool]:
    """Возвращает заказ и признак «создан сейчас». Повтор с тем же ключом не создаёт дубль."""
    existing = await get_order(session, Order.idempotency_key == draft.key)
    if existing:
        return existing, False

    product = await get_product(session, product_id=draft.product_id)
    if product is None:
        raise ProductGone
    if product.price != draft.unit_price:
        raise PriceChanged(product.price)
    check_due(draft.due_at, current)

    total = line_total(product.price, draft.quantity, product.unit)
    order = Order(
        idempotency_key=draft.key,
        tg_user_id=draft.tg_user_id,
        customer_name=draft.customer_name[:150],
        phone=draft.phone,
        delivery_type=draft.delivery_type,
        address=draft.address if draft.delivery_type == DeliveryType.DELIVERY else None,
        due_at=draft.due_at,
        total_price=total,
        items=[
            OrderItem(
                product_id=product.id,
                product_name=product.name,
                unit=product.unit,
                unit_price=product.price,
                quantity=draft.quantity,
                inscription=draft.inscription if product.allows_inscription else None,
                line_total=total,
            )
        ],
    )
    session.add(order)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing = await get_order(session, Order.idempotency_key == draft.key)
        if existing is None:
            raise
        return existing, False
    return order, True


async def decide_order(
    session: AsyncSession, order_id: int, status: OrderStatus, admin_id: int
) -> Order | None:
    """Принять или отклонить можно только новый заказ. None, если решение уже есть."""
    changed = await session.scalar(
        update(Order)
        .where(Order.id == order_id, Order.status == OrderStatus.NEW)
        .values(status=status, decided_by=admin_id, decided_at=func.now())
        .returning(Order.id)
    )
    await session.commit()
    return await get_order(session, Order.id == order_id) if changed else None
