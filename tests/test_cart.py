"""Корзина и заказ с сайта, стоп-лист филиала."""

import re
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.db.models import (
    Branch,
    Category,
    ClosedDay,
    Order,
    OrderStatus,
    Product,
    ProductVariant,
    PromoCode,
    SiteSettings,
    Unit,
)
from app.services import orders
from app.web.main import create_app
from tests.conftest import TEST_PASSWORD

BASE = "https://testserver"


@pytest.fixture
async def client(session_maker):
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url=BASE, headers={"Origin": BASE}
    ) as http:
        yield http
    await app.state.engine.dispose()


@pytest.fixture
async def sweets(session_maker) -> tuple[int, int]:
    category = Category(name="DEMO")
    cake = Product(
        name="DEMO tort", price=120_000, unit=Unit.KG, allows_inscription=True, category=category
    )
    bun = Product(name="DEMO bulochka", price=18_000, category=category)
    async with session_maker() as session:
        session.add_all([cake, bun])
        await session.commit()
        return cake.id, bun.id


async def fill_cart(client, cake: int, bun: int) -> str:
    await client.post(
        "/cart/add", data={"product_id": cake, "quantity": "1.5", "inscription": "Tabrik"}
    )
    await client.post("/cart/add", data={"product_id": bun, "quantity": "2"})
    await client.post("/cart/add", data={"product_id": bun, "quantity": "1"})
    return (await client.get("/cart")).text


def checkout_form(page: str, **changes) -> dict:
    form = {
        "key": re.search(r'name="key" value="([^"]+)"', page)[1],
        "branch_id": "1",
        "day": orders.available_dates(orders.now())[1].isoformat(),
        "time": "15:00",
        "delivery_type": "delivery",
        "address": "DEMO ko‘cha 1-uy",
        "name": "DEMO mijoz",
        "phone": "90 123 45 67",
    }
    return form | changes


async def all_orders(session_maker) -> list[Order]:
    async with session_maker() as session:
        return list(await session.scalars(select(Order).options(selectinload(Order.items))))


async def stop(session_maker, *product_ids: int) -> None:
    async with session_maker() as session:
        branch = await session.scalar(select(Branch).options(selectinload(Branch.stopped)))
        branch.stopped = [await session.get(Product, item) for item in product_ids]
        await session.commit()


async def test_cart_order_with_several_products(client, sweets, session_maker):
    page = await fill_cart(client, *sweets)
    assert "234 000 so‘m" in page  # 180 000 + 3 × 18 000
    # торт считается за один, три булочки за три
    assert ">4</span>" in (await client.get("/menu")).text
    form = checkout_form(page)

    cart_cookie = client.cookies["cart"]
    response = await client.post("/checkout", data=form)
    assert response.status_code == 303 and response.headers["location"] == "/order/done"
    assert "buyurtmangiz yuborildi" in (await client.get("/order/done")).text
    assert "Savat bo‘sh" in (await client.get("/cart")).text

    # двойная отправка той же формы со старой корзиной не создаёт дубль
    client.cookies.clear()
    client.cookies.set("cart", cart_cookie)
    assert (await client.post("/checkout", data=form)).status_code == 303

    [order] = await all_orders(session_maker)
    assert order.tg_user_id is None and order.branch_name == "DEMO filial"
    assert order.total_price == 234_000 and order.phone == "+998901234567"
    assert sorted(item.quantity for item in order.items) == [3, 1500]


@pytest.mark.parametrize(
    "changes", [{"phone": "1"}, {"time": "03:00"}, {"branch_id": "99"}, {"address": ""}]
)
async def test_bad_checkout_creates_nothing(client, sweets, session_maker, changes):
    page = await fill_cart(client, *sweets)
    response = await client.post("/checkout", data=checkout_form(page, **changes))
    assert response.status_code == 400 and 'role="alert"' in response.text
    assert await all_orders(session_maker) == []


async def test_stopped_product_and_new_price_block_the_order(client, sweets, session_maker):
    cake, bun = sweets
    form = checkout_form(await fill_cart(client, cake, bun))
    await stop(session_maker, bun)
    response = await client.post("/checkout", data=form)
    assert response.status_code == 409 and "DEMO bulochka hozir mavjud emas" in response.text

    await stop(session_maker)
    async with session_maker() as session:
        (await session.get(Product, cake)).price = 130_000
        await session.commit()
    response = await client.post("/checkout", data=form)
    assert response.status_code == 409 and "Narx o‘zgardi" in response.text
    assert await all_orders(session_maker) == []


async def test_plus_minus_drawer_comment_and_my_orders(client, sweets, session_maker):
    page = await fill_cart(client, *sweets)
    number = re.findall(r'name="number" value="([0-9a-f]+)"', page)[-1]  # булочки, 3 штуки
    await client.post("/cart/quantity", data={"number": number, "delta": "1"})
    drawer = await client.get("/cart/drawer")
    assert "4 dona" in drawer.text and drawer.headers["X-Cart-Count"] == "5"
    for _ in range(9):  # ниже одной штуки «−» не опускает
        await client.post("/cart/quantity", data={"number": number, "delta": "-1"})
    assert "1 dona" in (await client.get("/cart/drawer")).text

    form = checkout_form((await client.get("/cart")).text, comment="DEMO izoh")
    assert (await client.post("/checkout", data=form)).status_code == 303
    (order,) = await all_orders(session_maker)
    assert order.comment == "DEMO izoh"
    assert f"№{order.id}" in (await client.get("/account")).text
    client.cookies.delete("orders")
    assert f"№{order.id}" not in (await client.get("/account")).text


async def test_repeat_own_order_only(client, sweets, session_maker):
    page = await fill_cart(client, *sweets)
    assert (await client.post("/checkout", data=checkout_form(page))).status_code == 303
    (order,) = await all_orders(session_maker)
    assert "Buyurtmani takrorlash" in (await client.get("/account")).text

    response = await client.post("/account/repeat", data={"order_id": order.id})
    assert response.status_code == 303 and response.headers["location"] == "/cart"
    # тот же торт с надписью и три булочки по нынешней цене
    cart = (await client.get("/cart")).text
    assert "234 000 so‘m" in cart and "Tabrik" in cart

    # номера нет в своей cookie: повторить нельзя
    client.cookies.delete("orders")
    assert (await client.post("/account/repeat", data={"order_id": order.id})).status_code == 404


async def test_remove_forged_cookie_and_foreign_site(client, sweets):
    page = await fill_cart(client, *sweets)
    number = re.search(r'name="number" value="([0-9a-f]+)"', page)[1]
    await client.post("/cart/remove", data={"number": number})
    assert (await client.get("/cart")).text.count('action="/cart/remove"') == 1
    quick = await client.post(
        "/cart/add",
        data={"product_id": sweets[1], "quantity": "1"},
        headers={"Accept": "application/json"},
    )
    assert quick.status_code == 200 and quick.json()["count"] >= 1

    foreign = await client.post(
        "/cart/add",
        data={"product_id": sweets[1], "quantity": "1"},
        headers={"Origin": "https://evil.example"},
    )
    assert foreign.status_code == 403

    client.cookies.clear()
    client.cookies.set("cart", "forged.value")
    assert "Savat bo‘sh" in (await client.get("/cart")).text


@pytest.mark.parametrize("quantity", ["0", "101", "abc", ""])
async def test_bad_quantity_is_not_added(client, sweets, quantity):
    response = await client.post("/cart/add", data={"product_id": sweets[1], "quantity": quantity})
    assert response.status_code == 400
    assert "Savat bo‘sh" in (await client.get("/cart")).text


async def test_sold_out_today_is_shown_but_not_ordered(client, sweets, session_maker):
    page = await fill_cart(client, *sweets)  # в корзине уже есть, потом товар закончился
    async with session_maker() as session:
        (await session.get(Product, sweets[1])).sold_out_on = orders.now().date()
        await session.commit()
    assert "Bugun tugadi" in (await client.get("/menu")).text
    response = await client.post("/cart/add", data={"product_id": sweets[1], "quantity": "1"})
    assert response.status_code == 400 and "bugun tugadi" in response.text
    response = await client.post("/checkout", data=checkout_form(page))
    assert response.status_code == 400 and "bugun tugadi" in response.text
    assert await all_orders(session_maker) == []

    # вчерашняя отметка не мешает: завтра товар продаётся сам
    async with session_maker() as session:
        product = await session.get(Product, sweets[1])
        product.sold_out_on = orders.now().date() - timedelta(days=1)
        await session.commit()
    response = await client.post("/checkout", data=checkout_form(page))
    assert response.status_code == 303


async def test_closed_day_and_day_limit(client, sweets, session_maker):
    day = orders.available_dates(orders.now())[1]
    async with session_maker() as session:
        session.add(ClosedDay(day=day, note="DEMO bayram"))
        await session.commit()
        assert day not in await orders.open_dates(session, orders.now())
    page = await fill_cart(client, *sweets)
    response = await client.post("/checkout", data=checkout_form(page))
    assert response.status_code == 400 and "ishlamaymiz (DEMO bayram)" in response.text

    async with session_maker() as session:
        await session.delete(await session.get(ClosedDay, day))
        (await session.get(SiteSettings, 1)).day_limit = 1
        await session.commit()
    assert (await client.post("/checkout", data=checkout_form(page))).status_code == 303
    page = await fill_cart(client, *sweets)
    response = await client.post("/checkout", data=checkout_form(page))
    assert response.status_code == 400 and "buyurtmalar to‘ldi" in response.text
    async with session_maker() as session:
        assert day not in await orders.open_dates(session, orders.now())
    # отклонённый заказ место не занимает
    async with session_maker() as session:
        (await session.scalar(select(Order))).status = OrderStatus.REJECTED
        await session.commit()
    assert (await client.post("/checkout", data=checkout_form(page))).status_code == 303


async def test_day_board_kitchen_and_customers(client, sweets, session_maker):
    page = await fill_cart(client, *sweets)
    form = checkout_form(page)
    assert (await client.post("/checkout", data=form)).status_code == 303
    day = form["day"]
    login = {"username": "admin", "password": TEST_PASSWORD}
    assert (await client.get(f"/admin/day?date={day}")).status_code == 302  # без входа нельзя
    await client.post("/admin/login", data=login)

    board = (await client.get(f"/admin/day?date={day}")).text
    assert "DEMO mijoz" in board and "DEMO tort" in board and "1 ta buyurtma" in board
    kitchen = (await client.get(f"/admin/day?date={day}&view=kitchen")).text
    assert "1,5 kg" in kitchen and "3 dona" in kitchen and "«Tabrik»" in kitchen
    assert (
        "Bu kunga buyurtma yo‘q"
        in (await client.get("/admin/day?date=2000-01-01&view=kitchen")).text
    )

    customers = (await client.post("/admin/customers", data={"query": "90 123"})).text
    assert "DEMO mijoz" in customers and "+998901234567" in customers
    nobody = (await client.post("/admin/customers", data={"query": "DEMO yo‘q"})).text
    assert "Mijoz topilmadi" in nobody


async def test_promo_code_on_site(client, sweets, session_maker):
    today = orders.now().date()
    async with session_maker() as session:
        session.add_all(
            [
                PromoCode(code="DEMO10", percent=10, max_uses=1),
                PromoCode(code="DEMOSUM", amount=500_000),
                PromoCode(code="DEMOOLD", percent=5, ends_on=today - timedelta(days=1)),
            ]
        )
        await session.commit()
    page = await fill_cart(client, *sweets)  # товары на 234 000
    check = (await client.post("/cart/promo", data={"promo": "demo10"})).json()
    assert check["ok"] and "−23 400 so‘m" in check["text"]
    for code, message in [
        ("DEMOOLD", "muddati tugagan"),
        ("DEMOSUM", "dan katta buyurtmaga"),
        ("<script>", "lotin harflari"),
    ]:
        check = (await client.post("/cart/promo", data={"promo": code})).json()
        assert not check["ok"] and message in check["text"], code

    response = await client.post("/checkout", data=checkout_form(page, promo="demo10"))
    assert response.status_code == 303
    [order] = await all_orders(session_maker)
    assert (order.promo_code, order.discount) == ("DEMO10", 23_400)
    assert order.total_price == 234_000 - 23_400 + (order.delivery_fee or 0)
    async with session_maker() as session:
        assert (await session.scalar(select(PromoCode).where(PromoCode.code == "DEMO10"))).used == 1

    # лимит в одно использование исчерпан
    page = await fill_cart(client, *sweets)
    response = await client.post("/checkout", data=checkout_form(page, promo="DEMO10"))
    assert response.status_code == 400 and "tugagan" in response.text


async def test_variants_on_site_and_in_order(client, sweets, session_maker):
    cake_id, _ = sweets
    async with session_maker() as session:
        cake = await session.get(Product, cake_id)
        cake.variants = [
            ProductVariant(name="DEMO kichik", price=100_000, sort_order=1),
            ProductVariant(name="DEMO katta", price=150_000, sort_order=2),
        ]
        await session.commit()
        small, big = (variant.id for variant in cake.variants)
    menu = (await client.get("/menu")).text
    assert "2 xil · Tanlash" in menu
    page = (await client.get("/product/" + cake.slug)).text
    assert "DEMO katta — <b>150 000 so‘m</b>" in page

    add = {"product_id": cake_id, "quantity": "1.5"}
    response = await client.post("/cart/add", data=add)
    assert response.status_code == 400 and "Variantni tanlang" in response.text
    await client.post("/cart/add", data=add | {"variant": big})
    await client.post("/cart/add", data=add | {"variant": big})  # та же строка
    await client.post("/cart/add", data=add | {"variant": small})
    page = (await client.get("/cart")).text
    assert "DEMO tort (DEMO katta)" in page and "450 000 so‘m" in page  # 3 kg × 150 000

    assert (await client.post("/checkout", data=checkout_form(page))).status_code == 303
    [order] = await all_orders(session_maker)
    items = {item.product_name: item for item in order.items}
    assert items["DEMO tort (DEMO katta)"].unit_price == 150_000
    assert items["DEMO tort (DEMO kichik)"].variant_id == small


async def test_dynamic_price_and_cart_totals_scenario(client, session_maker):
    category = Category(name="Pirojniylar")
    cheesecake = Product(name="Chizkeyk", price=25_000, category=category)
    medovik = Product(name="Medovik", price=30_000, category=category)
    tiramisu = Product(name="Tiramisu", price=35_000, category=category)
    async with session_maker() as session:
        session.add_all([cheesecake, medovik, tiramisu])
        await session.commit()
        cid, mid, tid = cheesecake.id, medovik.id, tiramisu.id
        c_slug, cat_slug = cheesecake.slug, category.slug

    # Карточки на всех страницах используют единые атрибуты расчёта стоимости
    for url in ("/", "/menu", f"/category/{cat_slug}", "/favorites", f"/product/{c_slug}"):
        html = (await client.get(url)).text
        assert "data-price-root" in html and "data-line-total" in html, url

    # 1) 2 чизкейка по 25 000 = 50 000
    r1 = await client.post(
        "/cart/add",
        data={"product_id": cid, "quantity": "2"},
        headers={"Accept": "application/json"},
    )
    assert r1.status_code == 200 and r1.json() == {"count": 2}
    assert r1.headers["X-Cart-Total"] == "50000"

    # 2) +1 чизкейк -> 3 чизкейка на 75 000 без дубликата строки
    r2 = await client.post(
        "/cart/add",
        data={"product_id": cid, "quantity": "1"},
        headers={"Accept": "application/json"},
    )
    assert r2.status_code == 200 and r2.json() == {"count": 3}
    assert r2.headers["X-Cart-Total"] == "75000"

    drawer_html = (await client.get("/cart/drawer")).text
    assert drawer_html.count('action="/cart/remove"') == 1
    assert "3 dona" in drawer_html and "75 000 so‘m" in drawer_html

    # 3) + Медовик (1 × 30 000) и Тирамису (3 × 35 000 = 105 000) -> 210 000
    await client.post(
        "/cart/add",
        data={"product_id": mid, "quantity": "1"},
        headers={"Accept": "application/json"},
    )
    r3 = await client.post(
        "/cart/add",
        data={"product_id": tid, "quantity": "3"},
        headers={"Accept": "application/json"},
    )
    assert r3.json() == {"count": 7} and r3.headers["X-Cart-Total"] == "210000"

    # 4) Уменьшаем Chizkeyk с 3 до 2 -> 50 000 + 30 000 + 105 000 = 185 000 (count=6)
    cart_html = (await client.get("/cart")).text
    numbers = re.findall(r'name="number" value="([0-9a-f]+)"', cart_html)
    # каждое блюдо в форме quantity и remove -> первые два вхождения относятся к Chizkeyk и Medovik
    ch_num = numbers[0]
    med_num = numbers[2]

    dec = await client.post(
        "/cart/quantity",
        data={"number": ch_num, "delta": "-1", "in_drawer": "0"},
        headers={"X-Cart-Partial": "1"},
    )
    assert dec.status_code == 200
    assert dec.headers["X-Cart-Count"] == "6" and dec.headers["X-Cart-Total"] == "185000"
    assert "2 dona" in dec.text and "50 000 so‘m" in dec.text and "185 000 so‘m" in dec.text

    # 5) Удаляем Medovik -> 50 000 + 105 000 = 155 000 (count=5)
    rem = await client.post(
        "/cart/remove",
        data={"number": med_num, "in_drawer": "0"},
        headers={"X-Cart-Partial": "1"},
    )
    assert rem.status_code == 200
    assert rem.headers["X-Cart-Count"] == "5" and rem.headers["X-Cart-Total"] == "155000"
    assert "Medovik" not in rem.text and "155 000 so‘m" in rem.text
