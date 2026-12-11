"""3D-конструктор: цена на сервере, корзина, заказ и админка."""

import io
import json

import pytest
from PIL import Image
from sqlalchemy import select, update

from app.bot import ui
from app.db.models import CakeDesign, CakeOption, Category, Product, Unit
from tests.conftest import TEST_PASSWORD
from tests.test_cart import all_orders, checkout_form, client  # noqa: F401 (фикстура)

DESIGN = {
    "shape": "heart",
    "size": 24,
    "tiers": 2,
    "height": 10,
    "color": "#123456",
    "coating": "drip",
    "glaze": "#5a3321",
    "candles": [{"type": "digit", "color": "#f4b6c2", "height": 6, "digit": "5", "x": 0, "z": 0}],
    "items": [{"type": "strawberry", "rot": 0, "scale": 1, "x": 0.2, "z": 0.2}] * 2,
    "text": {
        "value": "Tabriklaymiz",
        "pos": "side",
        "font": "Caveat",
        "color": "#b3122f",
        "size": 80,
        "bold": False,
        "slant": 0,
        "align": "center",
        "spacing": 0,
        "outline": "",
        "plaque": "#e5cfa8",
    },
}
# DEMO: торт 100 000 + сердце 30 000 + 24 см 60 000 + 2 яруса 80 000 + свой цвет 10 000
# + drip 30 000 + цифра 8 000 + две клубники 10 000 + надпись сбоку 20 000
PRICE = 348_000


@pytest.fixture
async def cake(session_maker) -> int:
    product = Product(
        name="DEMO tort",
        price=100_000,
        unit=Unit.KG,
        allows_inscription=True,
        category=Category(name="DEMO"),
    )
    async with session_maker() as session:
        session.add(product)
        # элементы конструктора ставит миграция, между тестами они не очищаются
        await session.execute(update(CakeOption).values(is_active=True))
        await session.commit()
        return product.id


def form(cake_id: int, design=DESIGN, **extra) -> dict:
    return {"product_id": str(cake_id), "design": json.dumps(design), **extra}


def picture() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (40, 40), "#f7eee2").save(buffer, "JPEG")
    return buffer.getvalue()


async def add(http, cake_id: int, **extra):
    return await http.post(
        "/cart/cake",
        data=form(cake_id, **extra),
        files={"preview": ("tort.jpg", picture(), "image/jpeg")},
    )


async def switch_off(session_maker, kind: str, key: str) -> None:
    async with session_maker() as session:
        await session.execute(
            update(CakeOption)
            .where(CakeOption.kind == kind, CakeOption.key == key)
            .values(is_active=False)
        )
        await session.commit()


async def test_server_counts_the_price(client, cake):  # noqa: F811
    response = await client.post("/cake/quote", data=form(cake, price="1"))
    assert response.status_code == 200
    assert response.json()["total"] == "348 000 so‘m"
    assert ["Bezaklar", "10 000 so‘m"] in response.json()["rows"]


@pytest.mark.parametrize(
    "changes",
    [
        {"shape": "star"},
        {"size": 99},
        {"candles": DESIGN["candles"] * 31},
        {"items": [DESIGN["items"][0] | {"x": 1e9}]},
        {"text": DESIGN["text"] | {"value": "a" * 41}},
        {"color": "red"},
    ],
)
async def test_bad_design_is_rejected(client, cake, changes):  # noqa: F811
    response = await client.post("/cake/quote", data=form(cake, DESIGN | changes))
    assert response.status_code == 400 and response.json()["error"]
    broken = form(cake) | {"design": "[["}
    assert (await client.post("/cake/quote", data=broken)).status_code == 400


async def test_switched_off_element_cannot_be_ordered(client, cake, session_maker):  # noqa: F811
    assert (await add(client, cake)).status_code == 200
    await switch_off(session_maker, "item", "strawberry")
    assert (await add(client, cake)).status_code == 400
    # то, что уже лежало в корзине, из неё уходит
    assert "Savat bo‘sh" in (await client.get("/cart")).text
    # а в конструкторе элемента больше нет
    page = (await client.get(f"/catalog/cakes/{cake}/customize")).text
    assert '"key": "strawberry"' not in page and '"key": "kiwi"' in page


async def test_designed_cake_goes_through_cart_to_order(client, cake, session_maker):  # noqa: F811
    assert (await add(client, cake)).json() == {"count": 1}
    page = (await client.get("/cart")).text
    assert "348 000 so‘m" in page and "(3D)" in page and "/media/products/" in page

    async with session_maker() as session:
        design = await session.scalar(select(CakeDesign))
    link = f"/catalog/cakes/{cake}/customize?design={design.id}"
    assert link in page
    assert '"value": "Tabriklaymiz"' in (await client.get(link)).text

    response = await client.post("/checkout", data=checkout_form(page, delivery_type="pickup"))
    assert response.status_code == 303
    [order] = await all_orders(session_maker)
    [item] = order.items
    assert (order.total_price, item.unit, item.design_id) == (PRICE, Unit.PIECE, design.id)
    for part in ("Yurak, 24 sm, 2 qavat", "Raqamlar: 5", "«Tabriklaymiz»", "Qulupnay × 2"):
        assert part in item.design_summary
        assert part in ui.order_lines(order)
    assert link in (await client.get("/account")).text


async def test_edited_design_replaces_the_cart_line(client, cake):  # noqa: F811
    await add(client, cake)
    page = (await client.get("/cart")).text
    number = page.split('name="number" value="')[1].split('"')[0]
    assert (await add(client, cake, line=number)).json() == {"count": 1}


async def test_cart_holds_few_designs(client, cake):  # noqa: F811
    for _ in range(5):
        assert (await add(client, cake)).status_code == 200
    assert (await add(client, cake)).status_code == 400


async def test_bad_preview_is_rejected(client, cake):  # noqa: F811
    response = await client.post(
        "/cart/cake", data=form(cake), files={"preview": ("x.jpg", b"<script>", "image/jpeg")}
    )
    assert response.status_code == 400


async def test_new_price_is_shown_before_the_order(client, cake, session_maker):  # noqa: F811
    await add(client, cake)
    page = (await client.get("/cart")).text
    async with session_maker() as session:
        (await session.get(Product, cake)).price = 110_000
        await session.commit()
    response = await client.post("/checkout", data=checkout_form(page, delivery_type="pickup"))
    assert response.status_code == 409 and "358 000 so‘m" in response.text
    assert await all_orders(session_maker) == []


async def test_admin_manages_the_constructor(client, cake, session_maker):  # noqa: F811
    await add(client, cake)
    await client.post("/admin/login", data={"username": "admin", "password": TEST_PASSWORD})
    async with session_maker() as session:
        design = await session.scalar(select(CakeDesign))
        option = await session.scalar(select(CakeOption).where(CakeOption.key == "kiwi"))

    listing = await client.get("/admin/cake-option/list")
    assert listing.status_code == 200 and "Qulupnay" in listing.text
    assert str(design.id) in (await client.get("/admin/cake-design/list")).text

    # название превращает дизайн в образец для всех
    edit = await client.post(f"/admin/cake-design/edit/{design.id}", data={"name": "DEMO namuna"})
    assert edit.status_code == 302
    assert "DEMO namuna" in (await client.get(f"/catalog/cakes/{cake}/customize")).text

    fields = {"kind": "item", "key": "dragon", "name": "Ajdar", "price": "1", "sort_order": "0"}
    response = await client.post(f"/admin/cake-option/edit/{option.id}", data=fields)
    assert response.status_code == 400  # такой модели нет
