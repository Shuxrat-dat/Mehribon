"""Экраны для работы смены: доска заказов на день, список для кухни, база клиентов.

Только просмотр: статус заказа меняют админы из списка кнопками в Telegram.
"""

from collections import defaultdict
from datetime import date, datetime, time, timedelta

from sqladmin import BaseView, expose
from sqlalchemy import case, func, or_, select
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import selectinload
from starlette.requests import Request
from starlette.responses import Response

from app import business
from app.admin.views import UZ
from app.db.models import Order, OrderStatus
from app.services.orders import amount_text

# колонки доски слева направо: путь заказа от нового до выданного
COLUMNS = [
    OrderStatus.NEW,
    OrderStatus.ACCEPTED,
    OrderStatus.PREPARING,
    OrderStatus.READY,
    OrderStatus.DELIVERING,
    OrderStatus.DONE,
    OrderStatus.REJECTED,
]
SORTS = {"count": "Ko‘p buyurtma", "spent": "Ko‘p xarid", "last": "Yaqinda"}


def _day(text: str, today: date) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        return today


def _no_cache(response: Response) -> Response:
    response.headers["Cache-Control"] = "no-store"
    return response


async def day_orders(session, day: date) -> list[Order]:
    start = datetime.combine(day, time(0), business.TASHKENT)
    rows = await session.scalars(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.due_at >= start, Order.due_at < start + timedelta(days=1))
        .order_by(Order.due_at, Order.id)
    )
    return list(rows)


def kitchen_plan(orders: list[Order]) -> tuple[list[tuple], list[tuple]]:
    """Что приготовить: итог по товарам и строки по времени выдачи (без отклонённых)."""
    totals: dict[tuple, int] = defaultdict(int)
    lines = []
    for order in orders:
        if order.status == OrderStatus.REJECTED:
            continue
        for item in order.items:
            totals[(item.product_name, item.unit)] += item.quantity
            details = [f"«{item.inscription}»" if item.inscription else "", item.design_summary]
            lines.append(
                (
                    order.due_at.astimezone(business.TASHKENT).strftime("%H:%M"),
                    order.id,
                    item.product_name,
                    amount_text(item.quantity, item.unit),
                    "; ".join(part for part in details if part),
                    order.status == OrderStatus.DONE,
                )
            )
    summary = sorted(
        (name, amount_text(quantity, unit)) for (name, unit), quantity in totals.items()
    )
    return summary, lines


class DayView(BaseView):
    name = "Kun rejasi"
    icon = "fa-solid fa-table-columns"
    sessions: async_sessionmaker  # задаётся при сборке приложения

    @expose("/day", methods=["GET"])
    async def day(self, request: Request) -> Response:
        today = datetime.now(business.TASHKENT).date()
        day = _day(request.query_params.get("date", ""), today)
        async with self.sessions() as session:
            orders = await day_orders(session, day)
        summary, lines = kitchen_plan(orders)
        context = {
            "title": "Kun rejasi",
            "day": day,
            "today": today,
            "prev": day - timedelta(days=1),
            "next": day + timedelta(days=1),
            "kitchen": request.query_params.get("view") == "kitchen",
            "columns": [
                (status, UZ[status], [order for order in orders if order.status == status])
                for status in COLUMNS
            ],
            "summary": summary,
            "lines": lines,
            "count": sum(order.status != OrderStatus.REJECTED for order in orders),
            "money": business.money,
            "tz": business.TASHKENT,
            "amount": amount_text,
        }
        return _no_cache(await self.templates.TemplateResponse(request, "day.html", context))


class CustomersView(BaseView):
    name = "Mijozlar"
    icon = "fa-solid fa-users"
    sessions: async_sessionmaker

    # поиск идёт через POST: телефон не должен попасть в адрес и в логи
    @expose("/customers", methods=["GET", "POST"])
    async def customers(self, request: Request) -> Response:
        form = await request.form() if request.method == "POST" else {}
        query = str(form.get("query", "")).strip()[:50]
        sort = str(form.get("sort", "count"))
        sort = sort if sort in SORTS else "count"
        done = Order.status == OrderStatus.DONE
        orders = func.count().label("orders")
        spent = func.coalesce(func.sum(case((done, Order.total_price), else_=0)), 0)
        last_at = func.max(Order.created_at).label("last_at")
        rows = (
            select(
                Order.phone.label("phone"),
                # имя из последнего заказа: клиент мог представиться по-разному
                func.array_agg(aggregate_order_by(Order.customer_name, Order.created_at.desc()))[
                    1
                ].label("name"),
                orders,
                spent.label("spent"),
                last_at,
            )
            .where(Order.status != OrderStatus.REJECTED)
            .group_by(Order.phone)
            .order_by({"count": orders, "spent": spent, "last": last_at}[sort].desc())
        )
        if query:
            digits = "".join(ch for ch in query if ch.isdigit())
            conditions = [func.bool_or(Order.customer_name.ilike(f"%{query}%"))]
            if digits:
                conditions.append(func.bool_or(Order.phone.contains(digits)))
            rows = rows.having(or_(*conditions))
        async with self.sessions() as session:
            total = await session.scalar(select(func.count()).select_from(rows.subquery()))
            result = (await session.execute(rows.limit(100))).all()
        context = {
            "title": "Mijozlar",
            "rows": result,
            "total": total,
            "query": query,
            "sort": sort,
            "sorts": list(SORTS.items()),
            "money": business.money,
            "tz": business.TASHKENT,
        }
        return _no_cache(await self.templates.TemplateResponse(request, "customers.html", context))
