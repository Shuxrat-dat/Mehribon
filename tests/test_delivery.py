"""Тариф, зона доставки, цена на сайте и в боте."""

import pytest
from aiogram.types import Location
from sqlalchemy import update

from app.bot import ui
from app.db.models import Branch
from app.services import delivery, orders
from tests.test_bot import GROUP, a_day, all_orders, cake, chat  # noqa: F401 (фикстуры)
from tests.test_cart import checkout_form, client, fill_cart, sweets  # noqa: F401

CAFE = (39.716, 66.664)
NEAR = (39.752, 66.664)  # около 4 км на север
FAR = (39.9, 66.664)  # около 20 км


@pytest.fixture
async def located(session_maker):
    async with session_maker() as session:
        await session.execute(update(Branch).values(lat=CAFE[0], lon=CAFE[1]))
        await session.commit()


@pytest.mark.parametrize(
    "meters, price", [(0, 10_000), (2000, 10_000), (2001, 13_000), (4003, 19_000)]
)
def test_fee(meters, price):
    assert delivery.fee(meters) == price


@pytest.mark.parametrize("lat, lon", [("nan", "1"), ("91", "1"), ("1", ""), ("a", "b")])
def test_bad_point(lat, lon):
    with pytest.raises(orders.InputError):
        delivery.parse_point(lat, lon)


async def test_site_shows_price_and_saves_it(client, sweets, session_maker, located):  # noqa: F811
    page = await fill_cart(client, *sweets)
    point = {"lat": str(NEAR[0]), "lon": str(NEAR[1])}
    shown = (await client.post("/delivery/quote", data={"branch_id": "1", **point})).json()
    assert shown["ok"] and "19 000 so‘m (4.0 km)" in shown["text"]
    assert "253 000 so‘m" in shown["text"]  # 234 000 товары + 19 000 доставка

    far = {"lat": str(FAR[0]), "lon": str(FAR[1])}
    response = await client.post("/checkout", data=checkout_form(page, **far))
    assert response.status_code == 400 and "hududidan tashqarida" in response.text

    assert (await client.post("/checkout", data=checkout_form(page, **point))).status_code == 303
    [order] = await all_orders(session_maker)
    assert (order.delivery_fee, order.total_price, order.lat) == (19_000, 253_000, NEAR[0])


async def test_bot_location(chat, cake, session_maker, located):  # noqa: F811
    await chat.press(f"b:{cake}")
    await chat.say("1")
    await chat.say(ui.SKIP)
    await chat.press("co")
    for text in (a_day(), "15:00", ui.DELIVERY):
        await chat.say(text)
    await chat.say(location=Location(latitude=FAR[0], longitude=FAR[1]))
    assert "hududidan tashqarida" in chat.last()
    await chat.say(location=Location(latitude=NEAR[0], longitude=NEAR[1]))
    await chat.say("DEMO ko‘cha 1-uy")
    await chat.say("90 123 45 67")
    await chat.say(ui.NO_PROMO)
    assert "To‘lanadi: 139 000 so‘m" in chat.last()
    await chat.say(ui.CONFIRM)
    [order] = await all_orders(session_maker)
    assert (order.delivery_fee, order.total_price) == (19_000, 139_000)
    assert "maps.google.com/?q=39.752,66.664" in chat.last(GROUP)
