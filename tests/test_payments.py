"""Онлайн-оплата: создание платежа, callback провайдеров, повторы, возврат, ручной QR.

Ключи провайдеров здесь только тестовые (DEMO): к провайдерам запросы не уходят,
ответы Uzum подставляются вместо сетевого вызова.
"""

import base64
import time

import pytest
from sqlalchemy import select, update

from app.config import get_settings
from app.db.models import (
    Order,
    Payment,
    PaymentProvider,
    PaymentState,
    PaymentStatus,
    PaymentWebhookLog,
    Refund,
)
from app.services.payments import click, core
from tests.test_admin import login
from tests.test_cart import checkout_form, client, fill_cart, sweets  # noqa: F401

DEMO_KEYS = {
    "CLICK_SERVICE_ID": "101",
    "CLICK_MERCHANT_ID": "202",
    "CLICK_MERCHANT_USER_ID": "303",
    "CLICK_SECRET_KEY": "DEMO-click-secret",
    "PAYME_MERCHANT_ID": "DEMOmerchant",
    "PAYME_LOGIN": "Paycom",
    "PAYME_KEY": "DEMO-payme-key",
    "PAYNET_SERVICE_ID": "77",
    "PAYNET_LOGIN": "paynet",
    "PAYNET_PASSWORD": "DEMO-paynet-pass",
    "UZUM_BASE_URL": "https://checkout.demo.invalid",
    "UZUM_TERMINAL_ID": "00000000-0000-0000-0000-000000000000",
    "UZUM_API_KEY": "DEMO-uzum-key",
}


def basic(login_: str, password: str) -> dict:
    return {"Authorization": "Basic " + base64.b64encode(f"{login_}:{password}".encode()).decode()}


@pytest.fixture
async def keys(monkeypatch, session_maker):
    for name, value in DEMO_KEYS.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
async def providers(session_maker):
    async with session_maker() as session:
        await session.execute(update(PaymentProvider).values(is_enabled=True, qr_image=None))
        await session.commit()
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def place(client, sweets, method: str):  # noqa: F811
    page = await fill_cart(client, *sweets)  # 234 000 so‘m, самовывоз — без доставки
    return await client.post(
        "/checkout", data=checkout_form(page, delivery_type="pickup", payment=method)
    )


async def rows(session_maker, model):
    async with session_maker() as session:
        return (await session.scalars(select(model).order_by(model.id))).all()


async def payme(client, method: str, **params):  # noqa: F811
    body = {"id": 1, "method": method, "params": params}
    response = await client.post(
        "/api/payments/payme", json=body, headers=basic("Paycom", "DEMO-payme-key")
    )
    return response.json()


async def test_checkout_creates_pending_order_and_payme_link(client, sweets, keys, session_maker):  # noqa: F811
    response = await place(client, sweets, "payme")
    assert response.status_code == 303
    url = response.headers["location"]
    assert url.startswith("https://checkout.paycom.uz/")
    params = base64.b64decode(url.rsplit("/", 1)[1]).decode()
    [order] = await rows(session_maker, Order)
    [payment] = await rows(session_maker, Payment)
    # сумма для провайдера считается на сервере из заказа, в тийинах
    assert payment.amount == order.total_price * 100 == 23_400_000
    assert f"m=DEMOmerchant;ac.order_id={payment.id};a=23400000;" in params
    assert order.payment_state == PaymentState.PENDING and order.payment_method == "payme"
    assert payment.status == PaymentStatus.CREATED
    # пока не оплачен, заказ не считается оплаченным и в группу админов не уходит
    page = (await client.get(f"/pay/{order.id}")).text
    assert "To‘lov sahifasini ochish" in page

    # чужой браузер страницу оплаты не видит
    client.cookies.clear()
    assert (await client.get(f"/pay/{order.id}")).status_code == 404


async def test_payme_protocol_repeat_and_provider_refund(client, sweets, keys, session_maker):  # noqa: F811
    await place(client, sweets, "payme")
    [payment] = await rows(session_maker, Payment)
    account = {"order_id": str(payment.id)}

    bad = await client.post(
        "/api/payments/payme",
        json={"id": 1, "method": "CheckPerformTransaction", "params": {}},
        headers=basic("Paycom", "wrong"),
    )
    assert bad.status_code == 200 and bad.json()["error"]["code"] == -32504
    wrong = await payme(client, "CheckPerformTransaction", amount=100, account=account)
    assert wrong["error"]["code"] == -31001
    ok = await payme(client, "CheckPerformTransaction", amount=payment.amount, account=account)
    assert ok["result"] == {"allow": True}

    now_ms, txn = int(time.time() * 1000), "a" * 24
    create = {"time": now_ms, "amount": payment.amount, "account": account}
    created = await payme(client, "CreateTransaction", id=txn, **create)
    again = await payme(client, "CreateTransaction", id=txn, **create)
    assert created["result"] == again["result"] and created["result"]["state"] == 1
    other = await payme(client, "CreateTransaction", id="b" * 24, **create)
    assert other["error"]["code"] == -31052  # заказ уже ждёт другую транзакцию

    # клиент вернулся на сайт раньше уведомления: это не оплата
    await client.get(f"/pay/{payment.order_id}/return")
    [order] = await rows(session_maker, Order)
    assert order.payment_state == PaymentState.PENDING

    performed = await payme(client, "PerformTransaction", id=txn)
    assert performed["result"]["state"] == 2
    assert (await payme(client, "PerformTransaction", id=txn))["result"] == performed["result"]
    [order] = await rows(session_maker, Order)
    assert order.payment_state == PaymentState.PAID
    page = (await client.get(f"/pay/{order.id}")).text
    assert "To‘lov muvaffaqiyatli amalga oshirildi!" in page and "Buyurtmalarim" in page

    # повторно оплатить тот же заказ нельзя
    retry = await client.post(f"/pay/{order.id}", data={"payment": "click"})
    assert retry.status_code in (303, 400)
    assert len(await rows(session_maker, Payment)) == 1

    # возврат из кабинета Payme: Payme присылает CancelTransaction
    cancelled = await payme(client, "CancelTransaction", id=txn, reason=5)
    assert cancelled["result"]["state"] == -2
    [order] = await rows(session_maker, Order)
    [refund] = await rows(session_maker, Refund)
    assert order.payment_state == PaymentState.REFUNDED
    assert (refund.status, refund.amount) == ("success", payment.amount)
    statement = await payme(client, "GetStatement", **{"from": 0, "to": now_ms + 60_000})
    assert [item["id"] for item in statement["result"]["transactions"]] == [txn]


async def test_payme_transaction_expires_after_12_hours(client, sweets, keys, session_maker):  # noqa: F811
    await place(client, sweets, "payme")
    [payment] = await rows(session_maker, Payment)
    old = int(time.time() * 1000) - 43_200_001
    account = {"order_id": str(payment.id)}
    await payme(
        client, "CreateTransaction", id="c" * 24, time=old, amount=payment.amount, account=account
    )
    assert (await payme(client, "PerformTransaction", id="c" * 24))["error"]["code"] == -31008
    assert (await payme(client, "CheckTransaction", id="c" * 24))["result"]["reason"] == 4
    [order] = await rows(session_maker, Order)
    assert order.payment_state == PaymentState.PENDING


def click_form(payment: Payment, complete: bool = False, **changes) -> dict:
    form = {
        "click_trans_id": "555",
        "service_id": "101",
        "click_paydoc_id": "777",
        "merchant_trans_id": str(payment.id),
        "amount": f"{payment.amount // 100}.00",
        "action": "1" if complete else "0",
        "error": "0",
        "error_note": "Success",
        "sign_time": "2026-12-13 10:00:00",
    }
    if complete:
        form["merchant_prepare_id"] = str(payment.id)
    form |= changes
    form["sign_string"] = click.sign(form, "DEMO-click-secret", complete)
    return form


async def test_click_signature_amount_and_repeat(client, sweets, keys, session_maker):  # noqa: F811
    response = await place(client, sweets, "click")
    location = response.headers["location"]
    assert location.startswith("https://my.click.uz/services/pay/?")
    assert "amount=234000.00" in location and "service_id=101" in location
    [payment] = await rows(session_maker, Payment)

    prepare = "/api/payments/click/prepare"
    forged = click_form(payment) | {"sign_string": "0" * 32}
    assert (await client.post(prepare, data=forged)).json()["error"] == -1
    cheaper = click_form(payment, amount="1000.00")
    assert (await client.post(prepare, data=cheaper)).json()["error"] == -2
    answer = (await client.post(prepare, data=click_form(payment))).json()
    assert answer["error"] == 0 and answer["merchant_prepare_id"] == payment.id

    complete = "/api/payments/click/complete"
    answer = (await client.post(complete, data=click_form(payment, complete=True))).json()
    assert answer["error"] == 0 and answer["merchant_confirm_id"] == payment.id
    again = (await client.post(complete, data=click_form(payment, complete=True))).json()
    assert again["error"] == -4  # уже оплачено: повтор ничего не меняет
    [order] = await rows(session_maker, Order)
    [payment] = await rows(session_maker, Payment)
    assert order.payment_state == PaymentState.PAID and payment.status == PaymentStatus.SUCCESS
    for log in await rows(session_maker, PaymentWebhookLog):
        assert "sign_string" not in log.body


async def test_click_failed_payment_can_be_retried(client, sweets, keys, session_maker):  # noqa: F811
    await place(client, sweets, "click")
    [payment] = await rows(session_maker, Payment)
    await client.post("/api/payments/click/prepare", data=click_form(payment))
    failed = click_form(payment, complete=True, error="-5017", error_note="Insufficient funds")
    answer = (await client.post("/api/payments/click/complete", data=failed)).json()
    assert answer["error"] == -9
    [order] = await rows(session_maker, Order)
    assert order.payment_state == PaymentState.PENDING
    page = (await client.get(f"/pay/{order.id}")).text
    assert "Boshqa usul bilan to‘lash" in page
    retry = await client.post(f"/pay/{order.id}", data={"payment": "payme"})
    assert retry.headers["location"].startswith("https://checkout.paycom.uz/")
    statuses = [p.status for p in await rows(session_maker, Payment)]
    assert statuses == [PaymentStatus.CANCELLED, PaymentStatus.CREATED]


async def test_paynet_protocol(client, sweets, keys, session_maker):  # noqa: F811
    response = await place(client, sweets, "paynet")
    [order] = await rows(session_maker, Order)
    assert response.headers["location"] == f"/pay/{order.id}"
    assert f"<b>{order.id}</b>" in (await client.get(f"/pay/{order.id}")).text

    url = "/api/payments/paynet"
    assert (await client.post(url, json={})).status_code == 401

    async def call(method, **params):
        body = {"jsonrpc": "2.0", "id": 9, "method": method, "params": {"serviceId": 77, **params}}
        response = await client.post(url, json=body, headers=basic("paynet", "DEMO-paynet-pass"))
        return response.json()

    fields, amount = {"order_id": str(order.id)}, order.total_price * 100
    info = await call("GetInformation", fields=fields)
    assert info["result"]["fields"]["amount"] == str(amount)
    wrong = await call("PerformTransaction", amount=100, transactionId=1, fields=fields)
    assert wrong["error"]["code"] == 413
    paid = await call("PerformTransaction", amount=amount, transactionId=1, fields=fields)
    assert paid["result"]["providerTrnId"] > 0
    repeat = await call("PerformTransaction", amount=amount, transactionId=1, fields=fields)
    assert repeat["error"]["code"] == 201
    stamp = "Mon Jun 16 06:12:41 UZT 2021"
    assert (await call("CheckTransaction", transactionId=1, timestamp=stamp))["result"][
        "transactionState"
    ] == 1
    assert (await call("CheckTransaction", transactionId=2, timestamp=stamp))["result"][
        "transactionState"
    ] == 3
    [order] = await rows(session_maker, Order)
    assert order.payment_state == PaymentState.PAID


async def test_card_via_uzum_is_checked_on_server(client, sweets, keys, session_maker, monkeypatch):  # noqa: F811
    calls, state = [], {"status": "REGISTERED"}

    async def fake_http(method, url, headers, body=None):
        calls.append((url.rsplit("/", 1)[1], body))
        if url.endswith("/register"):
            redirect = "https://pay.demo.invalid/1"
            return {"errorCode": 0, "result": {"orderId": "uz-1", "paymentRedirectUrl": redirect}}
        if url.endswith("/getOrderStatus"):
            return {"errorCode": 0, "result": {"status": state["status"], "amount": 23_400_000}}
        return {"errorCode": 0, "result": {}}

    monkeypatch.setattr(core, "http_json", fake_http)
    response = await place(client, sweets, "visa")
    assert response.headers["location"] == "https://pay.demo.invalid/1"
    register = calls[0][1]
    assert (register["amount"], register["currency"]) == (23_400_000, 860)

    # поддельное «оплачено» без подтверждения Uzum ничего не меняет
    await client.post("/api/payments/card", json={"orderId": "uz-1", "operationState": "SUCCESS"})
    [order] = await rows(session_maker, Order)
    assert order.payment_state == PaymentState.PENDING

    state["status"] = "COMPLETED"
    await client.get(f"/pay/{order.id}/return")
    [order] = await rows(session_maker, Order)
    [payment] = await rows(session_maker, Payment)
    assert order.payment_state == PaymentState.PAID and payment.provider == "card"

    # возврат из админки: «qaytarilgan» только после подтверждения Uzum
    await login(client)
    await client.post(f"/admin/payments/{payment.id}/action", data={"action": "refund"})
    [refund] = await rows(session_maker, Refund)
    [payment] = await rows(session_maker, Payment)
    assert (refund.status, refund.admin) == ("pending", "admin")
    assert payment.status == PaymentStatus.SUCCESS
    state["status"] = "REFUNDED"
    await client.post("/api/payments/card", json={"orderId": "uz-1"})
    [refund] = await rows(session_maker, Refund)
    [payment] = await rows(session_maker, Payment)
    assert refund.status == "success" and payment.status == PaymentStatus.REFUNDED


async def test_refund_without_api_is_not_faked(client, sweets, keys, session_maker):  # noqa: F811
    await place(client, sweets, "payme")
    [payment] = await rows(session_maker, Payment)
    async with session_maker() as session:
        await core.mark_paid(session, await session.get(Payment, payment.id), "test")
        await session.commit()
    await login(client)
    response = await client.post(f"/admin/payments/{payment.id}/action", data={"action": "refund"})
    page = (await client.get(response.headers["location"])).text
    assert "Payme Business kabinetida" in page
    [payment] = await rows(session_maker, Payment)
    assert payment.status == PaymentStatus.SUCCESS
    assert all(refund.status != "success" for refund in await rows(session_maker, Refund))


async def test_static_qr_needs_admin_check(client, sweets, session_maker):  # noqa: F811
    async with session_maker() as session:  # ключей нет: у Click только статический QR
        (await session.get(PaymentProvider, "click")).qr_image = "products/demo-qr.jpg"
        await session.commit()
    cart_page = await fill_cart(client, *sweets)
    assert "QR orqali" in cart_page and "Tez orada" in cart_page

    form = checkout_form(cart_page, delivery_type="pickup", payment="click")
    response = await client.post("/checkout", data=form)
    [order] = await rows(session_maker, Order)
    assert response.headers["location"] == f"/pay/{order.id}"
    page = (await client.get(f"/pay/{order.id}")).text
    assert "demo-qr.jpg" in page and "To‘ladim" in page

    await client.post(f"/pay/{order.id}/manual")
    [order] = await rows(session_maker, Order)
    [payment] = await rows(session_maker, Payment)
    # «To‘ladim» не оплачивает заказ: только отправляет на проверку
    assert order.payment_state == PaymentState.AWAITING_MANUAL
    assert (payment.provider, payment.status) == ("qr", PaymentStatus.PENDING)

    await login(client)
    await client.post(f"/admin/payments/{payment.id}/action", data={"action": "approve"})
    [order] = await rows(session_maker, Order)
    assert order.payment_state == PaymentState.PAID


async def test_admin_payments_section(client, sweets, keys, session_maker):  # noqa: F811
    await place(client, sweets, "payme")
    assert (await client.get("/admin/payments")).status_code in (302, 303)  # только после входа
    await login(client)
    page = (await client.get("/admin/payments?provider=payme")).text
    assert "DEMO mijoz" in page and "Yaratilgan" in page
    export = await client.get("/admin/payments/export.csv")
    assert export.headers["content-type"].startswith("text/csv")
    assert "234000.00" in export.text and "payme" in export.text
    settings = (await client.get("/admin/payments/settings")).text
    assert "Ulangan" in settings and "DEMO-payme-key" not in settings
    assert "To‘lov topilmadi" in (await client.get("/admin/payments?q=999999")).text


async def test_online_delivery_needs_point_on_map(client, sweets, keys, session_maker):  # noqa: F811
    page = await fill_cart(client, *sweets)
    response = await client.post("/checkout", data=checkout_form(page, payment="payme"))
    assert response.status_code == 400 and "xaritada belgilang" in response.text
    assert await rows(session_maker, Order) == []


async def test_method_without_keys_is_rejected(client, sweets, session_maker):  # noqa: F811
    response = await place(client, sweets, "uzum")
    assert response.status_code == 400 and "ishlamayapti" in response.text
    assert await rows(session_maker, Order) == []
