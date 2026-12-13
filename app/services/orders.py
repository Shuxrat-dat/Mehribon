"""Правила заказа и смены статуса. Без Telegram, чтобы их было легко проверить."""

import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app import business
from app.business import TASHKENT
from app.db.models import (
    Branch,
    CakeDesign,
    ClosedDay,
    DeliveryType,
    Order,
    OrderItem,
    OrderStatus,
    PaymentState,
    Product,
    PromoCode,
    SiteSettings,
    Unit,
)
from app.services.menu import get_product


class InputError(ValueError):
    """Неверный ввод. Текст показывается клиенту."""


class ProductGone(Exception):
    def __init__(self, name: str = "") -> None:
        self.name = name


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


def check_quantity(quantity: int, unit: str) -> int:
    """Проверка уже разобранного количества, в том числе после сложения в корзине."""
    shown = f"{quantity / 1000:g}" if unit == Unit.KG else str(quantity)
    return parse_quantity(shown, unit)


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


def make_due(
    day: date,
    text: str,
    current: datetime,
    open_hour: int = business.OPEN_HOUR,
    close_hour: int = business.CLOSE_HOUR,
) -> datetime:
    match = re.fullmatch(r"\s*([0-9]{1,2})[:.]([0-9]{2})\s*", text)
    if not match or int(match[1]) > 23 or int(match[2]) > 59:
        raise InputError("Vaqtni soat:daqiqa ko‘rinishida yozing, masalan: 15:00")
    due = datetime.combine(day, time(int(match[1]), int(match[2])), TASHKENT)
    check_due(due, current, open_hour, close_hour)
    return due


def check_due(
    due: datetime,
    current: datetime,
    open_hour: int = business.OPEN_HOUR,
    close_hour: int = business.CLOSE_HOUR,
) -> None:
    local = due.astimezone(TASHKENT)
    if not time(open_hour) <= local.time() <= time(close_hour):
        raise InputError(f"Ish vaqtimiz {open_hour}:00–{close_hour}:00")
    if due < current + timedelta(hours=business.MIN_LEAD_HOURS):
        raise InputError(f"Buyurtma kamida {business.MIN_LEAD_HOURS} soat oldin qabul qilinadi")
    if local.date() > current.date() + timedelta(days=business.MAX_DAYS_AHEAD):
        raise InputError(f"Ko‘pi bilan {business.MAX_DAYS_AHEAD} kun oldin buyurtma bering")


def available_dates(
    current: datetime, count: int = 8, close_hour: int = business.CLOSE_HOUR
) -> list[date]:
    earliest = current + timedelta(hours=business.MIN_LEAD_HOURS)
    first = earliest.date()
    if earliest.time() > time(close_hour):
        first += timedelta(days=1)
    return [first + timedelta(days=offset) for offset in range(count)]


def check_in_stock(product: Product, current: datetime) -> None:
    """«Bugun tugadi»: товар на сегодня закончился, завтра снова доступен сам."""
    if product.sold_out_on == current.astimezone(TASHKENT).date():
        raise InputError(f"«{product.name}» bugun tugadi. Ertaga yana bo‘ladi.")


async def site_settings(session: AsyncSession) -> SiteSettings:
    return await session.get(SiteSettings, 1) or SiteSettings(theme="", day_limit=None)


async def check_day(session: AsyncSession, day: date) -> None:
    """Выходной день или день, на который заказов уже набрано по лимиту."""
    closed = await session.get(ClosedDay, day)
    if closed:
        note = f" ({closed.note})" if closed.note else ""
        raise InputError(f"{day:%d.%m} kuni ishlamaymiz{note}. Boshqa kunni tanlang.")
    limit = (await site_settings(session)).day_limit
    if limit is None:
        return
    start = datetime.combine(day, time(0), TASHKENT)
    taken = await session.scalar(
        select(func.count())
        .select_from(Order)
        .where(
            Order.due_at >= start,
            Order.due_at < start + timedelta(days=1),
            Order.status != OrderStatus.REJECTED,
        )
    )
    # shortcut: два заказа в одну секунду могут превысить лимит на один, для кафе это не страшно
    if taken >= limit:
        raise InputError(f"{day:%d.%m} kuniga buyurtmalar to‘ldi. Boshqa kunni tanlang.")


async def open_dates(
    session: AsyncSession, current: datetime, count: int = 8, close_hour: int = business.CLOSE_HOUR
) -> list[date]:
    """Ближайшие дни, на которые ещё можно заказать: без выходных и заполненных дней."""
    last = current.astimezone(TASHKENT).date() + timedelta(days=business.MAX_DAYS_AHEAD)
    result = []
    for day in available_dates(current, business.MAX_DAYS_AHEAD + 2, close_hour):
        if day > last or len(result) == count:
            break
        try:
            await check_day(session, day)
        except InputError:
            continue
        result.append(day)
    return result


def clean_promo(text: str) -> str:
    code = text.strip().upper()
    if not re.fullmatch(r"[A-Z0-9-]{3,30}", code):
        raise InputError("Promokod lotin harflari va raqamlardan iborat bo‘ladi")
    return code


async def quote_promo(
    session: AsyncSession, code: str, goods_total: int, current: datetime
) -> tuple[PromoCode, int]:
    """Промокод и скидка в сумах на товары. Неподходящий код — понятная ошибка."""
    promo = await session.scalar(
        select(PromoCode).where(PromoCode.code == code, PromoCode.is_active)
    )
    today = current.astimezone(TASHKENT).date()
    if (
        promo is None
        or (promo.starts_on and today < promo.starts_on)
        or (promo.ends_on and today > promo.ends_on)
    ):
        raise InputError("Bunday promokod yo‘q yoki muddati tugagan")
    if promo.max_uses is not None and promo.used >= promo.max_uses:
        raise InputError("Bu promokod tugagan")
    # сумма заказа после скидки остаётся больше нуля
    minimum = max(promo.min_total, (promo.amount or 0) + 1)
    if goods_total < minimum:
        raise InputError(f"Bu promokod {business.money(minimum)} dan katta buyurtmaga ishlaydi")
    return promo, promo.amount or goods_total * promo.percent // 100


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
    tg_user_id: int | None  # None у заказа с сайта
    customer_name: str
    items: list[dict]  # строки корзины, см. services/cart.py
    branch_id: int
    due_at: datetime
    delivery_type: DeliveryType
    address: str | None
    phone: str
    point: tuple[float, float] | None = None  # точка доставки на карте
    comment: str | None = None
    promo: str | None = None  # код уже очищен clean_promo
    payment_method: str = "cash"  # онлайн-способ проверен в services/payments


async def get_order(session: AsyncSession, *where) -> Order | None:
    return await session.scalar(select(Order).options(selectinload(Order.items)).where(*where))


async def create_order(
    session: AsyncSession, draft: Draft, current: datetime
) -> tuple[Order, bool]:
    """Возвращает заказ и признак «создан сейчас». Повтор с тем же ключом не создаёт дубль."""
    existing = await get_order(session, Order.idempotency_key == draft.key)
    if existing:
        return existing, False

    if not draft.items:
        raise InputError("Savat bo‘sh")
    branch = await session.scalar(
        select(Branch)
        .options(selectinload(Branch.stopped))
        .where(Branch.id == draft.branch_id, Branch.is_active)
        .execution_options(populate_existing=True)
    )
    if branch is None:
        raise InputError("Bu filial hozir ishlamayapti. Boshqasini tanlang.")
    stopped = {product.id for product in branch.stopped}

    # импорт здесь: cakes сам берёт InputError из этого модуля
    from app.services import cakes

    items = []
    for line in draft.items:
        product = await get_product(session, product_id=line["id"])
        if product is None:
            raise ProductGone
        if product.id in stopped:
            raise ProductGone(product.name)
        check_in_stock(product, current)
        name, unit, price = product.name, product.unit, product.price
        design_id, summary, variant_id = None, None, None
        if "d" in line:
            stored = await session.get(CakeDesign, uuid.UUID(line["d"]))
            if stored is None:
                raise ProductGone(product.name)
            options = await cakes.load_options(session)
            try:
                design = cakes.clean(stored.data, options)
            except InputError as error:
                raise ProductGone(product.name) from error
            name, unit = f"{product.name} (3D)"[:100], Unit.PIECE
            price = sum(amount for _, amount in cakes.quote(design, product, options))
            design_id, summary = stored.id, cakes.summary(design, options)
        elif "v" in line or product.variants:
            variant = next((v for v in product.variants if v.id == line.get("v")), None)
            if variant is None:
                raise ProductGone(product.name)
            name, price, variant_id = (
                f"{product.name} ({variant.name})"[:100],
                variant.price,
                variant.id,
            )
        if price != line["p"]:
            raise PriceChanged(price)
        quantity = check_quantity(line["q"], unit)
        items.append(
            OrderItem(
                product_id=product.id,
                product_name=name,
                unit=unit,
                unit_price=price,
                quantity=quantity,
                inscription=line.get("t") if product.allows_inscription else None,
                line_total=line_total(price, quantity, unit),
                design_id=design_id,
                design_summary=summary,
                variant_id=variant_id,
            )
        )
    check_due(draft.due_at, current, branch.open_hour, branch.close_hour)
    await check_day(session, draft.due_at.astimezone(TASHKENT).date())

    # импорт здесь: delivery сам берёт InputError из этого модуля
    from app.services import delivery

    delivering = draft.delivery_type == DeliveryType.DELIVERY
    point = draft.point if delivering else None
    meters, delivery_fee = delivery.quote(branch, point) or (None, None)
    online = draft.payment_method != "cash"
    if online and delivering and delivery_fee is None:
        # без точки на карте цену доставки называет оператор, а онлайн платят точную сумму
        raise InputError("Onlayn to‘lov uchun manzilni xaritada belgilang")

    goods_total = sum(item.line_total for item in items)
    promo, discount = None, None
    if draft.promo:
        promo, discount = await quote_promo(session, draft.promo, goods_total, current)
        # одно использование списывается вместе с заказом: при откате вернётся само
        taken = await session.execute(
            update(PromoCode)
            .where(
                PromoCode.id == promo.id,
                or_(PromoCode.max_uses.is_(None), PromoCode.used < PromoCode.max_uses),
            )
            .values(used=PromoCode.used + 1)
        )
        if taken.rowcount == 0:
            raise InputError("Bu promokod tugagan")

    order = Order(
        idempotency_key=draft.key,
        promo_code=promo.code if promo else None,
        discount=discount,
        lat=point[0] if point else None,
        lon=point[1] if point else None,
        distance_m=meters,
        courier=None,
        delivery_fee=delivery_fee,
        tg_user_id=draft.tg_user_id,
        branch_id=branch.id,
        branch_name=branch.name,
        customer_name=draft.customer_name[:150],
        phone=draft.phone,
        delivery_type=draft.delivery_type,
        address=draft.address if draft.delivery_type == DeliveryType.DELIVERY else None,
        comment=draft.comment,
        due_at=draft.due_at,
        total_price=goods_total - (discount or 0) + (delivery_fee or 0),
        items=items,
        payment_method=draft.payment_method,
        payment_state=PaymentState.PENDING if online else PaymentState.CASH,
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
