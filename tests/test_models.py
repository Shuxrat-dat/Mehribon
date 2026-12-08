import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

from app.db.models import Category, DeliveryType, Order, OrderItem, Product, Unit


def make_order(key: uuid.UUID | None = None, **changes) -> Order:
    values = {
        "idempotency_key": key or uuid.uuid4(),
        "tg_user_id": 1,
        "customer_name": "DEMO",
        "phone": "+998000000000",
        "delivery_type": DeliveryType.PICKUP,
        "due_at": datetime.now(UTC),
        "total_price": 100,
    }
    return Order(**(values | changes))


async def add_product(session) -> Product:
    product = Product(name="DEMO", price=100, category=Category(name="DEMO"))
    session.add(product)
    await session.commit()
    return product


async def test_order_keeps_price_after_menu_changes(session_maker):
    async with session_maker() as session:
        product = await add_product(session)
        item = OrderItem(
            product_id=product.id,
            product_name=product.name,
            unit=Unit.PIECE,
            unit_price=product.price,
            quantity=2,
            line_total=200,
        )
        session.add(make_order(items=[item], total_price=200))
        await session.commit()

        product.price = 999
        await session.commit()
        await session.delete(product)
        await session.commit()
        await session.refresh(item)

        assert (item.unit_price, item.product_name, item.product_id) == (100, "DEMO", None)


async def test_idempotency_key_is_unique(session_maker):
    key = uuid.uuid4()
    async with session_maker() as session:
        session.add(make_order(key))
        await session.commit()
        session.add(make_order(key))
        with pytest.raises(IntegrityError):
            await session.commit()


async def test_delivery_requires_address(session_maker):
    async with session_maker() as session:
        session.add(make_order(delivery_type=DeliveryType.DELIVERY))
        with pytest.raises(IntegrityError):
            await session.commit()


async def test_category_with_products_cannot_be_deleted(session_maker):
    async with session_maker() as session:
        product = await add_product(session)
        await session.delete(await session.get(Category, product.category_id))
        with pytest.raises(IntegrityError):
            await session.commit()
