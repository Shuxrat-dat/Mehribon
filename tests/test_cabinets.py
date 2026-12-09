"""Кабинеты курьера и владельца на сайте."""

from datetime import datetime

import pytest
from argon2 import PasswordHasher
from sqlalchemy import select

from app.bot import courier as bot_courier
from app.business import TASHKENT
from app.db.models import Courier, DeliveryType, Order, OrderStatus
from tests.conftest import TEST_PASSWORD
from tests.test_admin import ORIGIN, client, login  # noqa: F401
from tests.test_stats import order, seed

PASSWORD = "courier-test-password"
HASH = PasswordHasher().hash(PASSWORD)


def delivery(status=OrderStatus.READY, **changes) -> Order:
    now = datetime.now(TASHKENT)
    values = {
        "delivery_type": DeliveryType.DELIVERY,
        "address": "DEMO ko‘cha 5",
        "lat": 39.7,
        "lon": 66.6,
        "distance_m": 3200,
        "delivery_fee": 10_000,
        "customer_name": "Aziza",
        "phone": "+998935550000",
        "when": now,
    }
    return order(150_000, status, **(values | changes))


async def add_couriers(session_maker):
    async with session_maker() as session:
        session.add_all(
            [
                Courier(name="DEMO kuryer", login="demo.kuryer", password_hash=HASH),
                Courier(name="Boshqa", login="boshqa", password_hash=HASH),
                Courier(name="Faol emas", login="off", password_hash=HASH, is_active=False),
                Courier(name="Faqat Telegram", tg_user_id=777),
            ]
        )
        await session.commit()


async def sign_in(client, name="demo.kuryer", password=PASSWORD):  # noqa: F811
    return await client.post(
        "/courier/login", data={"login": name, "password": password}, headers=ORIGIN
    )


async def act(client, order_id, action):  # noqa: F811
    return await client.post(f"/courier/order/{order_id}/{action}", headers=ORIGIN)


async def stored(session_maker) -> Order:
    async with session_maker() as session:
        return await session.scalar(select(Order).order_by(Order.id))


async def test_courier_login_cookie_and_page(client, session_maker):  # noqa: F811
    await add_couriers(session_maker)
    response = await sign_in(client)
    assert response.status_code == 303 and response.headers["location"] == "/courier"
    cookie = response.headers["set-cookie"].lower()
    for flag in ("httponly", "secure", "samesite=strict", "path=/courier"):
        assert flag in cookie
    page = await client.get("/courier")
    assert page.status_code == 200 and "DEMO kuryer" in page.text


@pytest.mark.parametrize(
    "name, password",
    [("demo.kuryer", "wrong"), ("nobody", PASSWORD), ("off", PASSWORD), ("", ""), ("A" * 99, "x")],
)
async def test_courier_login_rejected(client, session_maker, name, password):  # noqa: F811
    await add_couriers(session_maker)
    response = await sign_in(client, name, password)
    assert response.status_code == 400 and "Login yoki parol noto‘g‘ri" in response.text
    assert (await client.get("/courier")).status_code == 303


async def test_courier_password_bruteforce_is_blocked(client, session_maker):  # noqa: F811
    await add_couriers(session_maker)
    for _ in range(5):
        assert (await sign_in(client, password="wrong")).status_code == 400
    assert (await sign_in(client)).status_code == 429


async def test_courier_actions_need_login_and_origin(client, session_maker):  # noqa: F811
    await add_couriers(session_maker)
    await seed(session_maker, delivery())
    assert (await act(client, 1, "take")).status_code == 303
    assert (await stored(session_maker)).courier_id is None
    await sign_in(client)
    foreign = await client.post("/courier/order/1/take", headers={"Origin": "https://evil.test"})
    assert foreign.status_code == 403
    assert (await stored(session_maker)).courier_id is None


async def test_courier_full_delivery_on_the_site(client, session_maker):  # noqa: F811
    await add_couriers(session_maker)
    await seed(session_maker, delivery())
    await sign_in(client)

    free = (await client.get("/courier")).text
    assert "DEMO ko‘cha 5" in free and "Olaman" in free
    assert "+998935550000" not in free and "Aziza" not in free

    assert (await act(client, 1, "take")).headers["location"] == "/courier"
    taken = await stored(session_maker)
    assert taken.web_event == "take"
    mine = (await client.get("/courier")).text
    assert "+998935550000" in mine and "Aziza" in mine and "destination=39.7,66.6" in mine

    await act(client, 1, "go")
    await act(client, 1, "delivered")
    done = await stored(session_maker)
    assert (done.status, done.web_event) == (OrderStatus.DONE, "delivered")
    assert done.done_at is not None

    history = (await client.get("/courier/history")).text
    assert "DEMO ko‘cha 5" in history
    assert "+998935550000" not in history


async def test_other_courier_cannot_touch_the_order(client, session_maker):  # noqa: F811
    await add_couriers(session_maker)
    await seed(session_maker, delivery())
    await sign_in(client)
    await act(client, 1, "take")
    await client.post("/courier/logout", headers=ORIGIN)

    await sign_in(client, "boshqa")
    response = await act(client, 1, "go")
    assert response.headers["location"].endswith("?m=changed")
    assert (await stored(session_maker)).status == OrderStatus.READY
    assert "+998935550000" not in (await client.get("/courier")).text


async def test_deactivated_courier_loses_access_at_once(client, session_maker):  # noqa: F811
    await add_couriers(session_maker)
    await sign_in(client)
    async with session_maker() as session:
        courier = await session.scalar(select(Courier).where(Courier.login == "demo.kuryer"))
        courier.is_active = False
        await session.commit()
    assert (await client.get("/courier")).status_code == 303


async def test_order_for_pickup_is_not_offered(client, session_maker):  # noqa: F811
    await add_couriers(session_maker)
    await seed(session_maker, order(1000, OrderStatus.READY))
    await sign_in(client)
    assert "Olaman" not in (await client.get("/courier")).text


class StubBot:
    def __init__(self):
        self.sent, self.edited = [], []

    async def send_message(self, chat_id, text, **_):
        self.sent.append((chat_id, text))

    async def edit_message_text(self, text, **options):
        self.edited.append((text, options.get("message_id")))


async def test_bot_announces_what_the_courier_did_on_the_site(client, session_maker):  # noqa: F811
    await add_couriers(session_maker)
    await seed(session_maker, delivery(tg_user_id=4242, admin_message_id=99))
    await sign_in(client)
    await act(client, 1, "take")
    await act(client, 1, "go")

    bot = StubBot()
    await bot_courier.sync_web_events(bot, session_maker, -100)
    assert [chat for chat, _ in bot.sent][:1] == [4242]
    assert (await stored(session_maker)).web_event is None

    sent = len(bot.sent)
    await bot_courier.sync_web_events(bot, session_maker, -100)
    assert len(bot.sent) == sent


async def test_owner_cabinet_needs_the_admin_password(client, session_maker):  # noqa: F811
    assert (await client.get("/owner")).status_code == 303
    bad = await client.post(
        "/owner/login", data={"login": "admin", "password": "nope"}, headers=ORIGIN
    )
    assert bad.status_code == 400
    wrong_name = await client.post(
        "/owner/login", data={"login": "root", "password": TEST_PASSWORD}, headers=ORIGIN
    )
    assert wrong_name.status_code == 400 and (await client.get("/owner")).status_code == 303

    ok = await client.post(
        "/owner/login", data={"login": "admin", "password": TEST_PASSWORD}, headers=ORIGIN
    )
    assert ok.status_code == 303 and "path=/owner" in ok.headers["set-cookie"].lower()


async def test_courier_session_does_not_open_owner_cabinet(client, session_maker):  # noqa: F811
    await add_couriers(session_maker)
    await sign_in(client)
    assert (await client.get("/owner")).status_code == 303


async def test_owner_sees_everything(client, session_maker):  # noqa: F811
    await add_couriers(session_maker)
    now = datetime.now(TASHKENT)
    await seed(
        session_maker,
        delivery(OrderStatus.DELIVERING),
        order(200_000, when=now),
        order(5_000, OrderStatus.NEW, when=now, customer_name="Yangi mijoz"),
    )
    await client.post(
        "/owner/login", data={"login": "admin", "password": TEST_PASSWORD}, headers=ORIGIN
    )
    page = await client.get("/owner?days=30")
    assert page.status_code == 200
    for text in ("200 000", "DEMO ko‘cha 5", "+998935550000", "DEMO kuryer", "Yangi mijoz"):
        assert text in page.text, text
    assert (await client.get("/owner?days=999")).status_code == 200
    out = await client.post("/owner/logout", headers=ORIGIN)
    assert out.status_code == 303 and (await client.get("/owner")).status_code == 303


async def test_courier_with_an_order_sees_only_it_and_cannot_take_another(client, session_maker):  # noqa: F811
    await add_couriers(session_maker)
    await seed(session_maker, delivery(address="Birinchi manzil"), delivery(address="Ikkinchi"))
    await sign_in(client)
    await act(client, 1, "take")

    page = (await client.get("/courier")).text
    assert "Birinchi manzil" in page and "Marshrutni ochish" in page
    assert "Ikkinchi" not in page and "Olaman" not in page

    await act(client, 2, "take")  # прямой запрос в обход экрана
    async with session_maker() as session:
        second = await session.scalar(select(Order).where(Order.id == 2))
    assert second.courier_id is None

    await act(client, 1, "go")
    await act(client, 1, "delivered")
    assert "Ikkinchi" in (await client.get("/courier")).text
    await act(client, 2, "take")
    async with session_maker() as session:
        assert (await session.scalar(select(Order).where(Order.id == 2))).courier_id is not None


async def test_poll_reports_new_orders_for_the_signal(client, session_maker):  # noqa: F811
    await add_couriers(session_maker)
    assert (await client.get("/courier/poll")).status_code == 401
    await sign_in(client)
    assert (await client.get("/courier/poll")).json() == {"auth": True, "mine": [], "free": []}

    await seed(session_maker, delivery())
    assert (await client.get("/courier/poll")).json()["free"] == [1]
    page = (await client.get("/courier")).text
    assert 'data-free="1"' in page and "courier.js" in page

    await act(client, 1, "take")
    assert (await client.get("/courier/poll")).json() == {"auth": True, "mine": [1], "free": []}


FORM = {"name": "Yangi", "login": "yangi", "password": "long-enough-password", "is_active": "y"}


async def test_admin_saves_courier_login_only_as_hash(client, session_maker):  # noqa: F811
    await login(client)
    response = await client.post(
        "/admin/courier/create", data=FORM | {"save": "Save"}, headers=ORIGIN
    )
    assert response.status_code == 302, response.text
    async with session_maker() as session:
        courier = await session.scalar(select(Courier))
    assert courier.login == "yangi" and courier.tg_user_id is None
    assert courier.password_hash.startswith("$argon2")
    assert "long-enough" not in courier.password_hash
    assert (await sign_in(client, "yangi", "long-enough-password")).status_code == 303


@pytest.mark.parametrize(
    "changes",
    [{"password": ""}, {"password": "short"}, {"login": "Bad Login!"}],
    ids=["no-password", "short-password", "bad-login"],
)
async def test_admin_rejects_bad_courier_credentials(client, session_maker, changes):  # noqa: F811
    await login(client)
    response = await client.post(
        "/admin/courier/create", data=FORM | changes | {"save": "Save"}, headers=ORIGIN
    )
    assert response.status_code == 400
    async with session_maker() as session:
        assert await session.scalar(select(Courier)) is None


async def test_two_couriers_without_login_or_telegram_can_coexist(client, session_maker):  # noqa: F811
    await login(client)
    for name in ("A", "B"):
        response = await client.post(
            "/admin/courier/create",
            data={"name": name, "is_active": "y", "save": "Save"},
            headers=ORIGIN,
        )
        assert response.status_code == 302, response.text
