"""Статусы заказа и работа курьера."""

import pytest
from aiogram.methods import SendMessage

from app.db.models import Courier, OrderStatus
from tests.test_admin import ORIGIN, login
from tests.test_bot import ADMIN, CLIENT, GROUP, all_orders, cake, chat, place_order  # noqa: F401
from tests.test_cart import client  # noqa: F401 (фикстура)

COURIER, OTHER = 555, 556


@pytest.fixture
async def couriers(session_maker):
    async with session_maker() as session:
        session.add_all(
            [Courier(name="DEMO kuryer", tg_user_id=COURIER), Courier(name="B", tg_user_id=OTHER)]
        )
        await session.commit()


async def operator(chat, order_id, *actions):  # noqa: F811
    for action in actions:
        await chat.press(f"o:{action}:{order_id}", user_id=ADMIN, chat_id=GROUP)


async def press(chat, order_id, action, who=COURIER):  # noqa: F811
    await chat.press(f"k:{action}:{order_id}", user_id=who, chat_id=who)


async def state(session_maker):
    [order] = await all_orders(session_maker)
    return order.status, order.courier.name if order.courier else None


async def test_full_delivery(chat, cake, session_maker, couriers):  # noqa: F811
    order_id = await place_order(chat, cake)
    await operator(chat, order_id, "a", "p", "g")
    # предложение приходит курьеру без имени и телефона клиента
    [offered] = chat.telegram.texts(COURIER)
    assert "DEMO ko‘cha 1-uy" in offered and "+998901234567" not in offered

    await press(chat, order_id, "t")
    await press(chat, order_id, "t", who=OTHER)  # уже занят
    assert await state(session_maker) == (OrderStatus.READY, "DEMO kuryer")
    assert "+998901234567" in chat.last(COURIER)

    await press(chat, order_id, "g", who=OTHER)  # чужой заказ
    await press(chat, order_id, "d")  # нельзя доставить, не выехав
    assert (await state(session_maker))[0] == OrderStatus.READY
    await press(chat, order_id, "g")
    await press(chat, order_id, "d")
    await press(chat, order_id, "d")
    assert (await state(session_maker))[0] == OrderStatus.DONE

    told = " ".join(chat.telegram.texts(CLIENT))
    for word in ("qabul qilindi", "tayyorlanmoqda", "tayyor,", "yo‘lda", "topshirildi"):
        assert told.count(word) == 1, word
    assert "Выполнен" in chat.last(GROUP) and "Курьер: DEMO kuryer" in chat.last(GROUP)


async def test_release_offers_again_and_strangers_are_refused(
    chat,  # noqa: F811
    cake,  # noqa: F811
    session_maker,
    couriers,
):
    order_id = await place_order(chat, cake)
    await operator(chat, order_id, "a", "p", "g")
    await press(chat, order_id, "t", who=999)
    assert await state(session_maker) == (OrderStatus.READY, None)
    await press(chat, order_id, "t")
    chat.telegram.calls.clear()
    await press(chat, order_id, "x")
    assert await state(session_maker) == (OrderStatus.READY, None)
    assert [c for c in chat.telegram.calls if isinstance(c, SendMessage) and c.chat_id == OTHER]


async def test_steps_cannot_be_skipped(chat, cake, session_maker):  # noqa: F811
    order_id = await place_order(chat, cake)
    await operator(chat, order_id, "g", "d", "p")
    assert (await state(session_maker))[0] == OrderStatus.NEW


async def test_courier_command(chat, couriers):  # noqa: F811
    await chat.say("/kuryer")
    assert str(CLIENT) in chat.last()
    await chat.feed(message=chat.message(COURIER, COURIER, text="/kuryer"))
    assert chat.last(COURIER) == "Hozircha buyurtma yo‘q."


async def test_admin_adds_courier(client, session_maker):  # noqa: F811
    await login(client)
    form = {"name": "DEMO", "tg_user_id": "12345", "is_active": "y", "save": "Save"}
    response = await client.post("/admin/courier/create", data=form, headers=ORIGIN)
    assert response.status_code == 302
    assert (await client.get("/admin/courier/list")).status_code == 200
