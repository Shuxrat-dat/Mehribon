import asyncio
import uuid
from datetime import date, datetime

import pytest
from sqlalchemy import func, select

from app.business import TASHKENT
from app.db.models import Category, DeliveryType, Order, OrderStatus, Product, Unit
from app.logs import redact
from app.services import orders

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=TASHKENT)


@pytest.mark.parametrize(
    "text, unit, expected",
    [("1", Unit.KG, 1000), ("1,5 kg", Unit.KG, 1500), ("3", Unit.PIECE, 3)],
)
def test_quantity(text, unit, expected):
    assert orders.parse_quantity(text, unit) == expected


@pytest.mark.parametrize(
    "text, unit",
    [
        ("0,5", Unit.KG),
        ("1,2", Unit.KG),
        ("99", Unit.KG),
        ("0", Unit.PIECE),
        ("101", Unit.PIECE),
        ("-1", Unit.PIECE),
        ("1.5", Unit.PIECE),
        ("bir", Unit.PIECE),
    ],
)
def test_bad_quantity(text, unit):
    with pytest.raises(orders.InputError):
        orders.parse_quantity(text, unit)


def test_date_and_time_rules():
    assert orders.parse_date("09.12", NOW) == date(2026, 12, 9)
    assert orders.parse_date("05.01", NOW) == date(2027, 1, 5)  # через Новый год
    for bad in ("08.12", "31.02", "01.03", "ertaga"):
        with pytest.raises(orders.InputError):
            orders.parse_date(bad, NOW)

    assert orders.make_due(date(2026, 12, 9), "12:00", NOW).hour == 12
    assert orders.make_due(date(2026, 12, 9), "23:00", NOW).hour == 23
    # раньше открытия, после закрытия, меньше чем за 24 часа, не время
    for bad in ("10:59", "23:01", "11:00", "25:00"):
        with pytest.raises(orders.InputError):
            orders.make_due(date(2026, 12, 9), bad, NOW)


def test_phone():
    for text in ("+998 90 123-45-67", "998901234567", "90 123 45 67"):
        assert orders.normalize_phone(text) == "+998901234567"
    for bad in ("12345", "+7 900 123 45 67", "abc"):
        with pytest.raises(orders.InputError):
            orders.normalize_phone(bad)


def test_logs_hide_token_and_phone():
    token = "123456789:" + "A" * 35
    line = redact(f"https://api.telegram.org/bot{token}/send +998 90 123 45 67")
    assert token not in line and "123 45 67" not in line


async def add_cake(session_maker) -> int:
    async with session_maker() as session:
        product = Product(name="DEMO", price=120_000, unit=Unit.KG, category=Category(name="DEMO"))
        session.add(product)
        await session.commit()
        return product.id


def draft(product_id: int, **changes) -> orders.Draft:
    line = {"n": "000000", "id": product_id, "q": 1500, "p": 120_000, "t": "yozuv"}
    line["p"] = changes.pop("unit_price", line["p"])
    values = dict(
        key=uuid.uuid4(),
        tg_user_id=5,
        customer_name="DEMO",
        items=[line],
        branch_id=1,
        due_at=datetime(2026, 12, 10, 15, 0, tzinfo=TASHKENT),
        delivery_type=DeliveryType.PICKUP,
        address="eski manzil",
        phone="+998000000000",
    )
    return orders.Draft(**(values | changes))


async def count(session_maker) -> int:
    async with session_maker() as session:
        return await session.scalar(select(func.count()).select_from(Order))


async def test_create_order_calculates_total(session_maker):
    product_id = await add_cake(session_maker)
    async with session_maker() as session:
        order, created = await orders.create_order(session, draft(product_id), NOW)
    assert created and order.total_price == 180_000
    # самовывоз без адреса, надпись только там, где она разрешена
    assert order.address is None and order.items[0].inscription is None


async def test_parallel_confirm_creates_one_order(session_maker):
    one = draft(await add_cake(session_maker))

    async def submit():
        async with session_maker() as session:
            return await orders.create_order(session, one, NOW)

    results = await asyncio.gather(submit(), submit(), submit())
    assert sorted(created for _, created in results) == [False, False, True]
    assert await count(session_maker) == 1


async def test_changed_price_or_hidden_product_is_not_ordered(session_maker):
    product_id = await add_cake(session_maker)
    async with session_maker() as session:
        with pytest.raises(orders.PriceChanged):
            await orders.create_order(session, draft(product_id, unit_price=1), NOW)
        (await session.get(Product, product_id)).is_active = False
        await session.commit()
        with pytest.raises(orders.ProductGone):
            await orders.create_order(session, draft(product_id), NOW)
    assert await count(session_maker) == 0


async def test_decision_is_made_only_once(session_maker):
    product_id = await add_cake(session_maker)
    async with session_maker() as session:
        order, _ = await orders.create_order(session, draft(product_id), NOW)

    async def decide(status, admin_id):
        async with session_maker() as session:
            return await orders.decide_order(session, order.id, status, admin_id)

    results = await asyncio.gather(decide(OrderStatus.ACCEPTED, 1), decide(OrderStatus.REJECTED, 2))
    winners = [result for result in results if result]
    assert len(winners) == 1
    assert await decide(OrderStatus.REJECTED, 3) is None
    async with session_maker() as session:
        saved = await session.get(Order, order.id)
        assert (saved.status, saved.decided_by) == (winners[0].status, winners[0].decided_by)
