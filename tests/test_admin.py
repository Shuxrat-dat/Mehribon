import io
from datetime import timedelta

import httpx
import pytest
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.admin.images import MAX_BYTES, webp_path
from app.config import get_settings
from app.db.models import Banner, Branch, Category, Product, PromoCode, SiteSettings
from app.seed import add_demo_photos
from app.services import orders
from app.web.main import create_app
from tests.conftest import TEST_PASSWORD

BASE = "https://testserver"
ORIGIN = {"Origin": BASE}


@pytest.fixture
async def client(session_maker):
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url=BASE) as http:
        yield http
    await app.state.engine.dispose()


async def login(client, password=TEST_PASSWORD, headers=ORIGIN):
    return await client.post(
        "/admin/login", data={"username": "admin", "password": password}, headers=headers
    )


async def add_category(session_maker) -> int:
    async with session_maker() as session:
        category = Category(name="DEMO")
        session.add(category)
        await session.commit()
        return category.id


def product_form(category_id: int, **changes) -> dict:
    form = {
        "category": str(category_id),
        "name": "DEMO Tort",
        "price": "100000",
        "unit": "kg",
        "sort_order": "0",
        "is_active": "y",
        "save": "Save",
    }
    return form | changes


async def test_admin_saves_branch_stop_list(client, session_maker):
    category_id = await add_category(session_maker)
    async with session_maker() as session:
        product = Product(name="DEMO", price=1000, category_id=category_id)
        session.add(product)
        await session.commit()
        product_id = product.id
    await login(client)
    form = {
        "name": "DEMO filial",
        "address": "DEMO manzil",
        "phone": "+998000000000",
        "open_hour": "9",
        "close_hour": "20",
        "stopped": [str(product_id)],
        "sort_order": "0",
        "is_active": "y",
        "save": "Save",
    }
    response = await client.post("/admin/branch/edit/1", data=form, headers=ORIGIN)
    assert response.status_code == 302
    async with session_maker() as session:
        branch = await session.get(Branch, 1, options=[selectinload(Branch.stopped)])
        assert [item.id for item in branch.stopped] == [product_id] and branch.close_hour == 20


def png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (2000, 1000), "brown").save(buffer, "PNG")
    return buffer.getvalue()


async def only_product(session_maker) -> Product | None:
    async with session_maker() as session:
        return await session.scalar(select(Product))


@pytest.mark.parametrize(
    "path", ["/admin/", "/admin/product/list", "/admin/order/list", "/admin/order/details/1"]
)
async def test_admin_requires_login(client, path):
    response = await client.get(path)
    assert response.status_code == 302
    assert response.headers["location"].endswith("/admin/login")


async def test_login_sets_protected_cookie(client):
    response = await login(client)
    assert response.status_code == 302
    cookie = response.headers["set-cookie"].lower()
    for flag in ("httponly", "secure", "samesite=strict", "path=/admin"):
        assert flag in cookie
    assert (await client.get("/admin/product/list")).status_code == 200


async def test_wrong_password_rejected(client):
    assert (await login(client, "wrong")).status_code == 400
    assert (await client.get("/admin/product/list")).status_code == 302


@pytest.mark.parametrize("headers", [{}, {"Origin": "https://evil.example"}, {"Origin": "null"}])
async def test_csrf_blocks_foreign_post(client, headers):
    assert (await login(client, headers=headers)).status_code == 403


async def test_csrf_blocks_foreign_delete(client, session_maker):
    category_id = await add_category(session_maker)
    await login(client)
    response = await client.delete(
        f"/admin/category/delete?pks={category_id}", headers={"Origin": "https://evil.example"}
    )
    assert response.status_code == 403
    async with session_maker() as session:
        assert await session.get(Category, category_id)


async def test_password_bruteforce_is_blocked(client):
    for _ in range(5):
        assert (await login(client, "wrong")).status_code == 400
    # даже верный пароль не проходит, пока действует блокировка
    assert (await login(client)).status_code == 429


async def test_orders_are_read_only(client):
    await login(client)
    assert (await client.get("/admin/order/create")).status_code == 403
    assert (await client.get("/admin/order/edit/1")).status_code == 403
    response = await client.delete("/admin/order/delete?pks=1", headers=ORIGIN)
    assert response.status_code == 403


async def test_product_photo_upload_keep_and_clear(client, session_maker):
    category_id = await add_category(session_maker)
    await login(client)

    response = await client.post(
        "/admin/product/create",
        data=product_form(category_id),
        files={"image_path": ("cake.png", png(), "image/png")},
        headers=ORIGIN,
    )
    assert response.status_code == 302, response.text
    product = await only_product(session_maker)
    assert product.price == 100000 and product.slug.startswith("demo-tort-")
    with Image.open(get_settings().media_dir / product.image_path) as image:
        assert image.format == "JPEG" and max(image.size) == 1280
    assert (await client.get(f"/media/{product.image_path}")).status_code == 200

    empty = {"image_path": ("", b"", "application/octet-stream")}
    url = f"/admin/product/edit/{product.id}"
    response = await client.post(
        url, data=product_form(category_id, price="200000"), files=empty, headers=ORIGIN
    )
    assert response.status_code == 302, response.text
    edited = await only_product(session_maker)
    assert (edited.price, edited.image_path) == (200000, product.image_path)

    response = await client.post(
        url,
        data=product_form(category_id, image_path_checkbox="y"),
        files=empty,
        headers=ORIGIN,
    )
    assert response.status_code == 302, response.text
    assert (await only_product(session_maker)).image_path is None


@pytest.mark.parametrize(
    "changes, content",
    [({"price": "0"}, b""), ({"unit": "ton"}, b""), ({}, b"<script>alert(1)</script>")],
)
async def test_invalid_product_is_rejected(client, session_maker, changes, content):
    category_id = await add_category(session_maker)
    await login(client)
    response = await client.post(
        "/admin/product/create",
        data=product_form(category_id, **changes),
        files={"image_path": ("x.jpg", content, "image/jpeg")},
        headers=ORIGIN,
    )
    assert response.status_code == 400
    async with session_maker() as session:
        assert await session.scalar(select(func.count()).select_from(Product)) == 0


async def test_admin_shows_uzbek_values(client, session_maker):
    async with session_maker() as session:
        session.add(Product(name="DEMO", price=100, category=Category(name="DEMO")))
        await session.commit()
    await login(client)
    for path in ("/admin/product/list", "/admin/product/details/1"):
        response = await client.get(path)
        assert response.status_code == 200
        assert "dona" in response.text


def picture(file_format: str, size=(10, 10), **options) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, "brown").save(buffer, file_format, **options)
    return buffer.getvalue()


async def upload(client, url, category_id, content, name="x.jpg"):
    return await client.post(
        url,
        data=product_form(category_id),
        files={"image_path": (name, content, "image/jpeg")},
        headers=ORIGIN,
    )


@pytest.mark.parametrize(
    "content, message",
    [
        (picture("GIF"), "Faqat JPG, PNG yoki WEBP"),
        (picture("PNG") + bytes(MAX_BYTES), "5 MB dan oshmasin"),
        (picture("PNG", (6000, 5000)), "juda katta"),
    ],
    ids=["wrong-format", "too-many-bytes", "too-many-pixels"],
)
async def test_bad_photo_is_rejected_with_a_message(client, session_maker, content, message):
    category_id = await add_category(session_maker)
    await login(client)
    response = await upload(client, "/admin/product/create", category_id, content)
    assert response.status_code == 400 and message in response.text
    assert await only_product(session_maker) is None


async def test_photo_loses_exif_and_replacement_resets_file_id(client, session_maker):
    category_id = await add_category(session_maker)
    await login(client)
    exif = Image.Exif()
    exif[0x010F] = "SecretCamera"
    photo = picture("JPEG", exif=exif)
    # расширение в имени не играет роли: проверяется содержимое
    response = await upload(client, "/admin/product/create", category_id, photo, "../../a.exe")
    assert response.status_code == 302, response.text
    product = await only_product(session_maker)
    assert product.image_path.startswith("products/") and "a.exe" not in product.image_path
    for path in (product.image_path, webp_path(product.image_path)):
        saved = (get_settings().media_dir / path).read_bytes()
        assert b"SecretCamera" not in saved

    async with session_maker() as session:
        (await session.get(Product, product.id)).telegram_file_id = "cached"
        await session.commit()
    url = f"/admin/product/edit/{product.id}"
    empty = {"image_path": ("", b"", "application/octet-stream")}
    await client.post(url, data=product_form(category_id), files=empty, headers=ORIGIN)
    assert (await only_product(session_maker)).telegram_file_id == "cached"

    response = await upload(client, url, category_id, picture("WEBP"))
    assert response.status_code == 302, response.text
    replaced = await only_product(session_maker)
    assert replaced.image_path != product.image_path and replaced.telegram_file_id is None


async def test_demo_photos_do_not_overwrite(session_maker, tmp_path):
    category = Category(name="DEMO")
    async with session_maker() as session:
        session.add_all(
            [
                Product(name="DEMO Tort 1", price=5, category=category),
                Product(name="DEMO Tort 2", price=7, image_path="own.jpg", category=category),
            ]
        )
        await session.commit()
        assert await add_demo_photos(session, tmp_path) == 1
        assert await add_demo_photos(session, tmp_path) == 0
    async with session_maker() as session:
        rows = (await session.scalars(select(Product).order_by(Product.id))).all()
    assert rows[0].image_path and (tmp_path / webp_path(rows[0].image_path)).is_file()
    assert (rows[1].image_path, rows[1].price) == ("own.jpg", 7)


async def board_products(session_maker) -> tuple[int, list[int]]:
    async with session_maker() as session:
        cakes, buns = Category(name="DEMO tortlar"), Category(name="DEMO bulochkalar")
        items = [Product(name=f"DEMO {n}", price=1000, category=cakes) for n in range(3)]
        items.append(Product(name="DEMO bulochka", price=500, category=buns))
        session.add_all(items)
        await session.commit()
        return cakes.id, [item.id for item in items]


async def test_board_shows_one_category_as_numbered_cards(client, session_maker):
    cakes_id, ids = await board_products(session_maker)
    await login(client)
    page = (await client.get(f"/admin/product/list?category={cakes_id}")).text
    assert "DEMO tortlar" in page and "DEMO bulochkalar" in page  # вкладки
    assert page.count('<li class="pcard') == 3 and "DEMO bulochka<" not in page
    assert f"/admin/product/create?category={cakes_id}" in page


async def test_board_order_toggle_and_price(client, session_maker):
    cakes_id, ids = await board_products(session_maker)
    await login(client)
    new_order = ",".join(map(str, [ids[2], ids[0], ids[1]]))
    response = await client.post(
        "/admin/product/board/order", data={"ids": new_order}, headers=ORIGIN
    )
    assert response.status_code == 204
    async with session_maker() as session:
        places = dict((await session.execute(select(Product.id, Product.sort_order))).all())
    assert [places[ids[2]], places[ids[0]], places[ids[1]]] == [1, 2, 3]

    # товары разных категорий или повторы — не перестановка
    for bad in (f"{ids[0]},{ids[3]}", f"{ids[0]},{ids[0]}", "1;drop", ""):
        response = await client.post(
            "/admin/product/board/order", data={"ids": bad}, headers=ORIGIN
        )
        assert response.status_code == 400

    toggle = {"product_id": ids[0], "field": "is_active", "value": "0"}
    response = await client.post("/admin/product/board/toggle", data=toggle, headers=ORIGIN)
    assert response.json() == {"value": False}
    bad_field = toggle | {"field": "price"}
    response = await client.post("/admin/product/board/toggle", data=bad_field, headers=ORIGIN)
    assert response.status_code == 400

    price = {"product_id": ids[0], "price": "125 000"}
    response = await client.post("/admin/product/board/price", data=price, headers=ORIGIN)
    assert response.json()["price"] == 125000
    for bad in ("0", "abc", "999999999"):
        response = await client.post(
            "/admin/product/board/price", data=price | {"price": bad}, headers=ORIGIN
        )
        assert response.status_code == 400
    async with session_maker() as session:
        product = await session.get(Product, ids[0])
        assert (product.is_active, product.price) == (False, 125000)


async def test_board_actions_need_login_and_same_site(client, session_maker):
    _, ids = await board_products(session_maker)
    data = {"product_id": ids[0], "field": "is_active", "value": "0"}
    response = await client.post("/admin/product/board/toggle", data=data, headers=ORIGIN)
    assert response.status_code == 302  # без входа — на страницу входа
    await login(client)
    foreign = {"Origin": "https://evil.example"}
    response = await client.post("/admin/product/board/toggle", data=data, headers=foreign)
    assert response.status_code == 403


async def test_new_product_goes_last_in_its_category(client, session_maker):
    cakes_id, ids = await board_products(session_maker)
    await login(client)
    await client.post(
        "/admin/product/board/order", data={"ids": ",".join(map(str, ids[:3]))}, headers=ORIGIN
    )
    form = product_form(cakes_id, name="DEMO yangi", occasions=["toy", "sovga"])
    response = await client.post("/admin/product/create", data=form, headers=ORIGIN)
    assert response.status_code == 302, response.text
    async with session_maker() as session:
        new = await session.scalar(select(Product).where(Product.name == "DEMO yangi"))
        assert new.sort_order == 4 and new.occasions == ["toy", "sovga"]


async def test_owner_sections_open_and_sold_out_toggle(client, session_maker):
    _, ids = await board_products(session_maker)
    await login(client)
    for path in ("/admin/review/list", "/admin/closed-day/list", "/admin/site-settings/list"):
        assert (await client.get(path)).status_code == 200, path
    form = {"theme": "navruz", "day_limit": "", "save": "Save"}
    response = await client.post("/admin/site-settings/edit/1", data=form, headers=ORIGIN)
    assert response.status_code == 302, response.text
    form = {"theme": "../x", "day_limit": "", "save": "Save"}
    response = await client.post("/admin/site-settings/edit/1", data=form, headers=ORIGIN)
    assert response.status_code == 400  # только темы из списка

    data = {"product_id": ids[0], "field": "sold_out", "value": "1"}
    response = await client.post("/admin/product/board/toggle", data=data, headers=ORIGIN)
    assert response.json() == {"value": True}
    async with session_maker() as session:
        assert (await session.get(Product, ids[0])).sold_out_on == orders.now().date()
        assert (await session.get(SiteSettings, 1)).theme == "navruz"


async def test_copy_product_and_allergens(client, session_maker):
    _, ids = await board_products(session_maker)
    async with session_maker() as session:
        product = await session.get(Product, ids[0])
        product.allergens, product.ingredients = ["yongoq", "sut"], "DEMO un, sariyog‘"
        await session.commit()
        slug = product.slug
    await login(client)
    data = {"product_id": ids[0]}
    response = await client.post("/admin/product/board/copy", data=data, headers=ORIGIN)
    assert response.status_code == 303 and "/admin/product/edit/" in response.headers["location"]
    async with session_maker() as session:
        copy = await session.scalar(select(Product).where(Product.name == "DEMO 0 (nusxa)"))
        assert copy.allergens == ["yongoq", "sut"] and not copy.is_active and copy.slug != slug
    page = (await client.get(f"/product/{slug}")).text
    assert "Yong‘oq" in page and "Sut (laktoza)" in page and "DEMO un, sariyog‘" in page


async def test_banner_dates_and_safe_link(client, session_maker):
    today = orders.now().date()
    async with session_maker() as session:
        session.add_all(
            [
                Banner(title="DEMO hozir", link="/menu"),
                Banner(title="DEMO eski", ends_on=today - timedelta(days=1)),
                Banner(title="DEMO keyin", starts_on=today + timedelta(days=1)),
            ]
        )
        await session.commit()
    page = (await client.get("/")).text
    assert "DEMO hozir" in page and "DEMO eski" not in page and "DEMO keyin" not in page

    await login(client)
    form = {"title": "DEMO", "link": "javascript:alert(1)", "sort_order": "0", "save": "Save"}
    response = await client.post("/admin/banner/create", data=form, headers=ORIGIN)
    assert response.status_code == 400


async def test_promo_admin_needs_one_kind_and_uppercases(client, session_maker):
    await login(client)
    base = {"code": "demo5", "min_total": "0", "is_active": "y", "save": "Save"}
    both = base | {"percent": "5", "amount": "1000"}
    assert (
        await client.post("/admin/promo-code/create", data=both, headers=ORIGIN)
    ).status_code == 400
    response = await client.post(
        "/admin/promo-code/create", data=base | {"percent": "5"}, headers=ORIGIN
    )
    assert response.status_code == 302, response.text
    async with session_maker() as session:
        assert (await session.scalar(select(PromoCode))).code == "DEMO5"


async def test_variants_from_product_form(client, session_maker):
    cakes_id, _ = await board_products(session_maker)
    await login(client)
    text = "Kichik = 150 000\n\nKatta = 250000"
    form = product_form(cakes_id, name="DEMO variant") | {"variants_text": text}
    assert (
        await client.post("/admin/product/create", data=form, headers=ORIGIN)
    ).status_code == 302
    async with session_maker() as session:
        product = await session.scalar(select(Product).where(Product.name == "DEMO variant"))
        small = product.variants[0].id
        assert [(v.name, v.price) for v in product.variants] == [
            ("Kichik", 150_000),
            ("Katta", 250_000),
        ]
        assert product.price == 150_000  # в карточке «от»

    edit = f"/admin/product/edit/{product.id}"
    assert "Katta = 250000" in (await client.get(edit)).text
    bad = form | {"variants_text": "Kichik 150000"}
    response = await client.post(edit, data=bad, headers=ORIGIN)
    assert response.status_code == 400 and "1-qator" in response.text
    form["variants_text"] = "Kichik = 160000"
    assert (await client.post(edit, data=form, headers=ORIGIN)).status_code == 302
    async with session_maker() as session:
        product = await session.get(Product, product.id, populate_existing=True)
        assert [(v.id, v.price) for v in product.variants] == [(small, 160_000)]
