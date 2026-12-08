"""Движение заказа после решения оператора.

Каждый переход это одно UPDATE с условием на прежний статус, поэтому повторное или
одновременное нажатие кнопки ничего не меняет.
"""

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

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


async def take(session: AsyncSession, order_id: int, courier: Courier) -> Order | None:
    return await _change(session, order_id, _free(courier), {"courier_id": courier.id})


async def release(session: AsyncSession, order_id: int, courier: Courier) -> Order | None:
    where = [Order.status == OrderStatus.READY, Order.courier_id == courier.id]
    return await _change(session, order_id, where, {"courier_id": None})


async def go(session: AsyncSession, order_id: int, courier: Courier) -> Order | None:
    where = [Order.status == OrderStatus.READY, Order.courier_id == courier.id]
    return await _change(session, order_id, where, {"status": OrderStatus.DELIVERING})


async def delivered(session: AsyncSession, order_id: int, courier: Courier) -> Order | None:
    where = [Order.status == OrderStatus.DELIVERING, Order.courier_id == courier.id]
    values = {"status": OrderStatus.DONE, "done_at": func.now()}
    return await _change(session, order_id, where, values)


async def courier_orders(
    session: AsyncSession, courier: Courier
) -> tuple[list[Order], list[Order]]:
    """Мои незавершённые и свободные."""
    query = select(Order).order_by(Order.due_at).limit(20)
    mine = await session.scalars(
        query.where(Order.courier_id == courier.id, Order.status.in_(ACTIVE))
    )
    free = await session.scalars(query.where(*_free(courier)))
    return list(mine), list(free)
