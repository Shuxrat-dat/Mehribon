import csv
import io
import uuid
from datetime import date, datetime, timedelta

import pytest

from app.business import TASHKENT
from app.db.models import DeliveryType, Order, OrderItem, OrderStatus, Unit
from app.services import stats
from tests.test_admin import ORIGIN, client, login  # noqa: F401

NOON = datetime(2026, 3, 10, 12, 0, tzinfo=TASHKENT)
PERIOD = {"date_from": "2026-03-01", "date_to": "2026-03-31"}


def order(total: int, status=OrderStatus.DONE, when=NOON, **changes) -> Order:
    values = {
        "idempotency_key": uuid.uuid4(),
        "branch_id": 1,
        "branch_name": "DEMO filial",
        "customer_name": "DEMO mijoz",
        "phone": "+998901112233",
        "delivery_type": DeliveryType.PICKUP,
        "due_at": when,
        "created_at": when,
        "status": status,
        "total_price": total,
        "items": [
            OrderItem(
                product_name="DEMO Tort",
                unit=Unit.KG,
                unit_price=total,
                quantity=1500,
                line_total=total,
            )
        ],
    }
    return Order(**(values | changes))


async def seed(session_maker, *orders):
    async with session_maker() as session:
        session.add_all(orders)
        await session.commit()


def filters(**changes) -> stats.Filters:
    return stats.parse_filters(PERIOD | changes, date(2026, 3, 31))


async def test_revenue_counts_only_done_orders_in_period(session_maker):
    await seed(
        session_maker,
        order(100_000),
        order(200_000, delivery_fee=10_000),
        order(50_000, OrderStatus.NEW),
        order(70_000, OrderStatus.REJECTED),
        # 00:30 по Ташкенту это ещё 28 февраля по UTC, но день уже мартовский
        order(1_000, when=datetime(2026, 3, 1, 0, 30, tzinfo=TASHKENT)),
        order(999_000, when=NOON - timedelta(days=40)),
    )
    async with session_maker() as session:
        result = await stats.summary(session, filters())
    assert (result["revenue"], result["count"], result["average"]) == (301_000, 3, 100_333)
    assert (result["open_count"], result["open_total"], result["rejected"]) == (1, 50_000, 1)
    assert result["delivery"] == 10_000
    assert [(str(day), total) for day, _, total in result["days"]] == [
        ("2026-03-10", 300_000),
        ("2026-03-01", 1_000),
    ]
    assert [tuple(row) for row in result["top"]] == [("DEMO Tort", Unit.KG, 4500, 301_000)]
    sums = [row[-1] for key in ("days", "branches", "top") for row in result[key]]
    assert all(type(value) is int for value in sums)


@pytest.mark.parametrize(
    "query, found",
    [("№1", [1]), ("+998 90 111", [1]), ("aziza", [2]), ("%", []), ("²", [])],
)
async def test_history_search(session_maker, query, found):
    await seed(
        session_maker,
        order(1000),
        order(2000, customer_name="Aziza", phone="+998935550000"),
    )
    async with session_maker() as session:
        rows, total = await stats.history(session, filters(query=query), 1)
    assert [row.id for row in rows] == found and total == len(found)


def test_bad_filters_fall_back_to_defaults():
    parsed = stats.parse_filters(
        {"date_from": "x", "date_to": "9999-12-31", "status": "hack"}, date(2026, 3, 31)
    )
    assert (parsed.date_from, parsed.date_to, parsed.status) == (
        date(2026, 3, 2),
        date(2026, 3, 31),
        "",
    )


async def test_stats_page_needs_login_and_origin(client):  # noqa: F811
    assert (await client.get("/admin/stats")).status_code == 302
    response = await client.post("/admin/stats", data={"action": "export"}, headers=ORIGIN)
    assert response.status_code == 302 and "text/csv" not in response.headers.get(
        "content-type", ""
    )
    await login(client)
    foreign = {"Origin": "https://evil.example"}
    assert (await client.post("/admin/stats", headers=foreign)).status_code == 403


async def test_stats_page_and_export(client, session_maker):  # noqa: F811
    await seed(session_maker, order(100_000, customer_name='=HYPERLINK("x")<b>'))
    await login(client)
    page = await client.post("/admin/stats", data=PERIOD, headers=ORIGIN)
    assert page.status_code == 200 and "100 000 so‘m" in page.text
    assert "<b>" not in page.text and "/admin/order/details/1" in page.text
    assert (await client.get("/admin/stats")).status_code == 200

    response = await client.post("/admin/stats", data=PERIOD | {"action": "export"}, headers=ORIGIN)
    assert response.headers["content-disposition"].endswith('.csv"')
    assert response.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig")), delimiter=";"))
    assert len(rows) == 2
    assert rows[1][4].startswith("\t=") and rows[1][5] == "\t+998901112233"
    assert rows[1][10] == "100000"
