"""Движение заказа после решения оператора.

Каждый переход это одно UPDATE с условием на прежний статус, поэтому повторное или
одновременное нажатие кнопки ничего не меняет.
"""

from datetime import datetime

from sqlalchemy import BigInteger, cast, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Courier, DeliveryType, Order, OrderStatus
from app.services.orders import get_order

ACTIVE = (OrderStatus.READY, OrderStatus.DELIVERING)


async def _change(session: AsyncSession, order_id: int, where: list, values: dict) -> Order | None:
    changed = await session.scalar(
        update(Order).where(Order.id == order_id, *where).values(**values).returning(Order.id)
    )
    await session.commit()
    return await get_order(session, Order.id == order_id) if changed else None


async def set_status(session: AsyncSession, order_id: int, status: OrderStatus) -> Order | None:
    """Кнопки оператора в группе."""
    allowed = {
        OrderStatus.PREPARING: (OrderStatus.ACCEPTED,),
        OrderStatus.READY: (OrderStatus.PREPARING,),
        # выдан клиенту или доставлен без нашего курьера (такси)
        OrderStatus.DONE: ACTIVE,
    }
    values = {"status": status}
    if status == OrderStatus.DONE:
        values["done_at"] = func.now()
    return await _change(session, order_id, [Order.status.in_(allowed[status])], values)


async def get_courier(session: AsyncSession, tg_user_id: int) -> Courier | None:
    return await session.scalar(
        select(Courier).where(Courier.tg_user_id == tg_user_id, Courier.is_active)
    )


def _free(courier: Courier) -> list:
    """Готовые заказы на доставку без курьера из его филиала."""
    where = [
        Order.status == OrderStatus.READY,
        Order.delivery_type == DeliveryType.DELIVERY,
        Order.courier_id.is_(None),
    ]
    if courier.branch_id:
        where.append(Order.branch_id == courier.branch_id)
    return where


def _values(values: dict, event: str, via_web: bool) -> dict:
    """Действие на сайте помечается: бот сообщит о нём группе и клиенту."""
    return {**values, "web_event": event} if via_web else values


async def take(
    session: AsyncSession, order_id: int, courier: Courier, via_web: bool = False
) -> Order | None:
    values = _values({"courier_id": courier.id}, "take", via_web)
    # один курьер ведёт один заказ: пока не доставил, второй взять нельзя
    busy = select(Order.id).where(Order.courier_id == courier.id, Order.status.in_(ACTIVE)).exists()
    return await _change(session, order_id, [*_free(courier), ~busy], values)


async def release(
    session: AsyncSession, order_id: int, courier: Courier, via_web: bool = False
) -> Order | None:
    where = [Order.status == OrderStatus.READY, Order.courier_id == courier.id]
    return await _change(
        session, order_id, where, _values({"courier_id": None}, "release", via_web)
    )


async def go(
    session: AsyncSession, order_id: int, courier: Courier, via_web: bool = False
) -> Order | None:
    where = [Order.status == OrderStatus.READY, Order.courier_id == courier.id]
    values = _values({"status": OrderStatus.DELIVERING}, "go", via_web)
    return await _change(session, order_id, where, values)


async def delivered(
    session: AsyncSession, order_id: int, courier: Courier, via_web: bool = False
) -> Order | None:
    where = [Order.status == OrderStatus.DELIVERING, Order.courier_id == courier.id]
    values = _values({"status": OrderStatus.DONE, "done_at": func.now()}, "delivered", via_web)
    return await _change(session, order_id, where, values)


async def courier_history(
    session: AsyncSession, courier: Courier, since: datetime, limit: int = 100
) -> list[Order]:
    rows = await session.scalars(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.courier_id == courier.id, Order.status == OrderStatus.DONE)
        .where(Order.done_at >= since)
        .order_by(Order.done_at.desc())
        .limit(limit)
    )
    return list(rows)


async def courier_totals(
    session: AsyncSession, courier: Courier, today_start: datetime, month_start: datetime
) -> dict[str, int]:
    """Сколько заказов и на какую сумму курьер довёз сегодня и за месяц."""
    today = Order.done_at >= today_start
    row = (
        await session.execute(
            select(
                func.count().filter(today),
                cast(func.coalesce(func.sum(Order.total_price).filter(today), 0), BigInteger),
                func.count(),
                cast(func.coalesce(func.sum(Order.total_price), 0), BigInteger),
            ).where(
                Order.courier_id == courier.id,
                Order.status == OrderStatus.DONE,
                Order.done_at >= month_start,
            )
        )
    ).one()
    names = ("today_count", "today_total", "month_count", "month_total")
    return dict(zip(names, map(int, row), strict=True))


async def courier_orders(
    session: AsyncSession, courier: Courier
) -> tuple[list[Order], list[Order]]:
    """Мои незавершённые и свободные."""
    query = select(Order).options(selectinload(Order.items)).order_by(Order.due_at).limit(20)
    mine = await session.scalars(
        query.where(Order.courier_id == courier.id, Order.status.in_(ACTIVE))
    )
    free = await session.scalars(query.where(*_free(courier)))
    return list(mine), list(free)
