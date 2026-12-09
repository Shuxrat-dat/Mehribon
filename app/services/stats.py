"""Статистика и история заказов для владельца."""

import csv
import io
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import BigInteger, Date, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.business import TASHKENT
from app.db.models import Courier, Order, OrderItem, OrderStatus

PAGE_SIZE = 50
DEFAULT_DAYS = 30


@dataclass
class Filters:
    date_from: date
    date_to: date
    branch: str = ""
    status: str = ""
    query: str = ""


def _date(value: str, default: date) -> date:
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return default
    return parsed if 2000 <= parsed.year <= 2100 else default


def parse_filters(form, today: date) -> Filters:
    date_to = _date(str(form.get("date_to", "")), today)
    date_from = _date(str(form.get("date_from", "")), date_to - timedelta(days=DEFAULT_DAYS - 1))
    status = str(form.get("status", ""))
    return Filters(
        date_from=date_from,
        date_to=date_to,
        branch=str(form.get("branch", ""))[:100],
        status=status if status in set(OrderStatus) else "",
        query=str(form.get("query", "")).strip()[:50],
    )


def _period(filters: Filters) -> list:
    """Период и филиал: общие условия для цифр и для истории. День считается по Ташкенту."""
    start = datetime.combine(filters.date_from, time.min, TASHKENT)
    end = datetime.combine(filters.date_to, time.min, TASHKENT) + timedelta(days=1)
    conditions = [Order.created_at >= start, Order.created_at < end]
    if filters.branch:
        conditions.append(Order.branch_name == filters.branch)
    return conditions


async def summary(session: AsyncSession, filters: Filters) -> dict:
    """Выручка только по выполненным заказам: остальное ещё не продано."""
    period = _period(filters)
    done = [*period, Order.status == OrderStatus.DONE]
    # сумма BIGINT приходит из базы как Decimal и на странице выглядела бы как 1.0E+7
    money = cast(func.coalesce(func.sum(Order.total_price), 0), BigInteger)

    by_status = {
        status: (count, total)
        for status, count, total in await session.execute(
            select(Order.status, func.count(), money).where(*period).group_by(Order.status)
        )
    }
    count, revenue = by_status.get(OrderStatus.DONE, (0, 0))
    open_rows = [
        row
        for status, row in by_status.items()
        if status not in (OrderStatus.DONE, OrderStatus.REJECTED)
    ]
    delivery = await session.scalar(
        select(func.coalesce(func.sum(Order.delivery_fee), 0)).where(*done)
    )
    day = cast(func.timezone(TASHKENT.key, Order.created_at), Date).label("day")
    days = await session.execute(
        select(day, func.count(), money).where(*done).group_by(day).order_by(day.desc())
    )
    branches = await session.execute(
        select(Order.branch_name, func.count(), money)
        .where(*done)
        .group_by(Order.branch_name)
        .order_by(money.desc())
    )
    line_money = cast(func.sum(OrderItem.line_total), BigInteger)
    top = await session.execute(
        select(OrderItem.product_name, OrderItem.unit, func.sum(OrderItem.quantity), line_money)
        .join(Order)
        .where(*done)
        .group_by(OrderItem.product_name, OrderItem.unit)
        .order_by(line_money.desc())
        .limit(10)
    )
    return {
        "revenue": int(revenue),
        "count": count,
        "average": int(revenue) // count if count else 0,
        "delivery": int(delivery),
        "open_count": sum(row[0] for row in open_rows),
        "open_total": int(sum(row[1] for row in open_rows)),
        "rejected": by_status.get(OrderStatus.REJECTED, (0, 0))[0],
        "days": days.all(),
        "branches": branches.all(),
        "top": top.all(),
    }


LIVE = (
    OrderStatus.NEW,
    OrderStatus.ACCEPTED,
    OrderStatus.PREPARING,
    OrderStatus.READY,
    OrderStatus.DELIVERING,
)


async def live_orders(session: AsyncSession) -> list[Order]:
    """Всё, что сейчас в работе, по времени выдачи."""
    rows = await session.scalars(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.status.in_(LIVE))
        .order_by(Order.due_at)
        .limit(50)
    )
    return list(rows)


async def couriers_overview(session: AsyncSession, filters: Filters) -> list[tuple]:
    """Курьер, сколько заказов у него сейчас в пути и сколько довёз за период."""
    couriers = await session.scalars(
        select(Courier).options(selectinload(Courier.branch)).order_by(Courier.name)
    )
    active = {
        courier_id: count
        for courier_id, count in await session.execute(
            select(Order.courier_id, func.count())
            .where(Order.status.in_((OrderStatus.READY, OrderStatus.DELIVERING)))
            .where(Order.courier_id.is_not(None))
            .group_by(Order.courier_id)
        )
    }
    done = {
        courier_id: (count, int(total))
        for courier_id, count, total in await session.execute(
            select(
                Order.courier_id,
                func.count(),
                cast(func.coalesce(func.sum(Order.total_price), 0), BigInteger),
            )
            .where(*_period(filters), Order.status == OrderStatus.DONE)
            .where(Order.courier_id.is_not(None))
            .group_by(Order.courier_id)
        )
    }
    return [
        (courier, active.get(courier.id, 0), *done.get(courier.id, (0, 0))) for courier in couriers
    ]


async def branch_names(session: AsyncSession) -> list[str]:
    """Из самих заказов: история удалённого или переименованного филиала не теряется."""
    rows = await session.scalars(
        select(Order.branch_name).where(Order.branch_name.is_not(None)).distinct()
    )
    return sorted(rows)


def _history(filters: Filters) -> list:
    conditions = _period(filters)
    if filters.status:
        conditions.append(Order.status == filters.status)
    if filters.query:
        matches = [Order.customer_name.icontains(filters.query, autoescape=True)]
        digits = "".join(filters.query.removeprefix("№").split()).removeprefix("+")
        if digits.isascii() and digits.isdigit():
            matches.append(Order.phone.contains(digits))
            if len(digits) < 10:
                matches.append(Order.id == int(digits))
        conditions.append(or_(*matches))
    return conditions


async def history(session: AsyncSession, filters: Filters, page: int) -> tuple[list[Order], int]:
    conditions = _history(filters)
    total = await session.scalar(select(func.count()).select_from(Order).where(*conditions))
    rows = await session.scalars(
        select(Order)
        .where(*conditions)
        .order_by(Order.created_at.desc(), Order.id.desc())
        .limit(PAGE_SIZE)
        .offset((page - 1) * PAGE_SIZE)
    )
    return list(rows), total


def _cell(value) -> str:
    """Имя или адрес от клиента не должны выполниться в Excel как формула."""
    text = "" if value is None else str(value)
    # табуляция заодно не даёт Excel превратить телефон в число
    return "\t" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


async def export_csv(session: AsyncSession, filters: Filters, labels: dict[str, str]) -> bytes:
    orders = await session.scalars(
        select(Order)
        .where(*_history(filters))
        .options(selectinload(Order.items))
        .order_by(Order.created_at, Order.id)
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(
        [
            "№",
            "Sana",
            "Filial",
            "Holat",
            "Mijoz",
            "Telefon",
            "Turi",
            "Manzil",
            "Tarkibi",
            "Yetkazish (so‘m)",
            "Jami (so‘m)",
            "Kuryer",
        ]
    )
    for order in orders:
        writer.writerow(
            map(
                _cell,
                [
                    order.id,
                    order.created_at.astimezone(TASHKENT).strftime("%d.%m.%Y %H:%M"),
                    order.branch_name,
                    labels[order.status],
                    order.customer_name,
                    order.phone,
                    labels[order.delivery_type],
                    order.address,
                    " | ".join(str(item) for item in order.items),
                    order.delivery_fee,
                    order.total_price,
                    order.courier,
                ],
            )
        )
    # BOM: без него Excel читает узбекские буквы неправильно
    return buffer.getvalue().encode("utf-8-sig")
