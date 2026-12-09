"""Push-уведомления курьерам."""

import json
from types import SimpleNamespace

from sqlalchemy import select

from app.bot import courier as bot_courier
from app.db.models import PushSubscription
from app.services import push
from tests.test_admin import ORIGIN, client  # noqa: F401
from tests.test_cabinets import StubBot, add_couriers, delivery, sign_in, stored
from tests.test_stats import seed

KEYS = {"p256dh": "P" * 30, "auth": "A" * 12}


def subscription(endpoint="https://push.example.test/abc1234567", **changes) -> dict:
    return {"endpoint": endpoint, "keys": KEYS} | changes


async def subscribe(client, **changes):  # noqa: F811
    return await client.post("/courier/push", json=subscription(**changes), headers=ORIGIN)


async def count(session_maker) -> int:
    async with session_maker() as session:
        return len((await session.scalars(select(PushSubscription))).all())


async def test_service_worker_is_served_as_javascript(client):  # noqa: F811
    response = await client.get("/courier/sw.js")
    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]
    assert "showNotification" in response.text


async def test_subscribe_needs_login_and_valid_data(client, session_maker):  # noqa: F811
    await add_couriers(session_maker)
    assert (await subscribe(client)).status_code == 401
    await sign_in(client)
    assert (await subscribe(client, endpoint="http://insecure.example.test/x")).status_code == 422
    assert (await subscribe(client, keys={"p256dh": "x", "auth": "y"})).status_code == 422
    assert await count(session_maker) == 0

    assert (await subscribe(client)).status_code == 200
    assert (await subscribe(client)).status_code == 200  # повтор не плодит дубли
    assert await count(session_maker) == 1


async def test_unsubscribe_removes_only_own_subscription(client, session_maker):  # noqa: F811
    await add_couriers(session_maker)
    await sign_in(client)
    await subscribe(client)
    other = await client.post("/courier/push/off", json={"endpoint": "https://x"}, headers=ORIGIN)
    assert other.status_code == 200 and await count(session_maker) == 1
    gone = await client.post(
        "/courier/push/off", json={"endpoint": subscription()["endpoint"]}, headers=ORIGIN
    )
    assert gone.status_code == 200 and await count(session_maker) == 0


async def test_ready_order_sends_push_without_personal_data(client, session_maker, monkeypatch):  # noqa: F811
    await add_couriers(session_maker)
    await seed(session_maker, delivery())
    await sign_in(client)
    await subscribe(client)

    sent = []
    monkeypatch.setattr(push, "_send", lambda sub, payload: sent.append(payload))
    await bot_courier.offer(StubBot(), session_maker, await stored(session_maker))

    assert len(sent) == 1
    message = json.loads(sent[0])
    assert message["url"] == "/courier" and "№1" in message["title"]
    assert "Aziza" not in sent[0] and "+998935550000" not in sent[0]
    assert "ko‘cha" not in sent[0]


async def test_dead_subscription_is_removed(client, session_maker, monkeypatch):  # noqa: F811
    await add_couriers(session_maker)
    await sign_in(client)
    await subscribe(client)
    monkeypatch.setattr(push, "_send", lambda sub, payload: 410)
    await push.notify_couriers(session_maker, [1], "t", "b")
    assert await count(session_maker) == 0


async def test_failed_push_keeps_subscription(client, session_maker, monkeypatch):  # noqa: F811
    await add_couriers(session_maker)
    await sign_in(client)
    await subscribe(client)
    monkeypatch.setattr(push, "_send", lambda sub, payload: 500)
    await push.notify_couriers(session_maker, [1], "t", "b")
    assert await count(session_maker) == 1


async def test_no_keys_means_no_push(session_maker, monkeypatch):
    called = []
    monkeypatch.setattr(push, "get_settings", lambda: SimpleNamespace(push_enabled=False))
    monkeypatch.setattr(push, "_send", lambda sub, payload: called.append(1))
    await push.notify_couriers(session_maker, [1], "t", "b")
    assert not called
