import re

import httpx
import pytest

from app import business
from app.config import get_settings
from app.db.models import Category, Product, Review, SiteSettings, Unit
from app.web.main import create_app


@pytest.fixture
async def client(session_maker):
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://testserver") as http:
        yield http
    await app.state.engine.dispose()


async def seed(session_maker) -> dict[str, Product]:
    shown = Category(name="DEMO ochiq")
    hidden = Category(name="DEMO yopiq", is_active=False)
    products = {
        "cake": Product(name="DEMO <b>tort</b>", price=120000, unit=Unit.KG, category=shown),
        "off": Product(name="DEMO off", price=1, category=shown, is_active=False),
        "in_hidden": Product(name="DEMO hidden", price=1, category=hidden),
    }
    async with session_maker() as session:
        session.add_all(products.values())
        await session.commit()
    return products


async def test_menu_shows_only_active_and_escapes_html(client, session_maker):
    await seed(session_maker)
    for path in ("/", "/menu"):
        page = (await client.get(path)).text
        assert "DEMO &lt;b&gt;tort&lt;/b&gt;" in page and "<b>tort" not in page
        assert "120 000 so‘m" in page
        assert "DEMO off" not in page and "DEMO hidden" not in page


async def test_menu_by_occasion(client, session_maker):
    products = await seed(session_maker)
    async with session_maker() as session:
        category_id = products["cake"].category_id
        session.add(Product(name="DEMO to‘y", price=1, category_id=category_id, occasions=["toy"]))
        await session.commit()
    page = (await client.get("/menu?occasion=toy")).text
    assert "DEMO to‘y" in page and "DEMO &lt;b&gt;tort" not in page
    # неизвестный повод показывает весь каталог
    assert "DEMO &lt;b&gt;tort" in (await client.get("/menu?occasion=x")).text
    assert 'href="/menu?occasion=toy"' in (await client.get("/")).text


async def set_theme(session_maker, theme: str) -> None:
    async with session_maker() as session:
        (await session.get(SiteSettings, 1)).theme = theme
        await session.commit()


async def test_season_theme_switch(client, session_maker):
    assert "season-fall" not in (await client.get("/")).text
    await set_theme(session_maker, "navruz")
    page = (await client.get("/")).text
    assert 'class="season-navruz"' in page and "season_navruz.css" in page and "season-fall" in page
    assert "new_year.css" not in page
    assert "season-fall" not in (await client.get("/cart")).text
    for name in ("navruz", "ramazon", "8mart"):
        assert (await client.get(f"/static/season_{name}.css")).status_code == 200
    # неизвестное имя темы ничего не ломает и ничего не включает
    await set_theme(session_maker, "../x")
    assert "season" not in (await client.get("/")).text.split("<body")[0]


async def test_reviews_only_active_from_admin(client, session_maker):
    assert "Mijozlarimiz fikri" not in (await client.get("/")).text
    async with session_maker() as session:
        session.add_all(
            [
                Review(author="DEMO Aziza", text="DEMO: juda mazali <b>tort</b>"),
                Review(author="DEMO yashirin", text="DEMO: ko‘rinmaydi", is_active=False),
            ]
        )
        await session.commit()
    page = (await client.get("/")).text
    assert "Mijozlarimiz fikri" in page and "DEMO Aziza" in page and "DEMO yashirin" not in page
    assert "&lt;b&gt;tort" in page


async def test_menu_change_is_visible_immediately(client, session_maker):
    products = await seed(session_maker)
    await client.get("/menu")
    async with session_maker() as session:
        cake = await session.get(Product, products["cake"].id)
        cake.price = 130000
        await session.commit()
    assert "130 000 so‘m" in (await client.get("/menu")).text


async def test_order_button_is_deep_link(client, session_maker, monkeypatch):
    cake = (await seed(session_maker))["cake"]
    monkeypatch.setattr(get_settings(), "bot_username", "mehribon_test_bot")
    page = (await client.get(f"/product/{cake.slug}")).text
    assert f'href="https://t.me/mehribon_test_bot?start=p_{cake.id}"' in page


async def test_without_bot_the_page_offers_phone(client, session_maker, monkeypatch):
    cake = (await seed(session_maker))["cake"]
    monkeypatch.setattr(get_settings(), "bot_username", "")
    page = (await client.get(f"/product/{cake.slug}")).text
    # ссылка на канал в шапке есть всегда, а ссылки на бота быть не должно
    assert "?start=p_" not in page and "tel:+998870878282" in page


@pytest.mark.parametrize("path", ["/", "/contacts"])
async def test_social_links_lead_to_the_cafe(client, path):
    page = (await client.get(path)).text
    assert f'href="{business.INSTAGRAM_URL}"' in page
    assert f'href="{business.TELEGRAM_CHANNEL_URL}"' in page


@pytest.mark.parametrize("key", ["off", "in_hidden", None])
async def test_hidden_or_unknown_product_is_404(client, session_maker, key):
    products = await seed(session_maker)
    slug = products[key].slug if key else "yoq"
    response = await client.get(f"/product/{slug}")
    assert response.status_code == 404 and "Sahifa topilmadi" in response.text


async def test_static_pages(client):
    page = (await client.get("/contacts")).text
    assert "11:00–23:00" in page and "DEMO manzil" in page
    assert (await client.get("/menu")).status_code == 200
    assert (await client.get("/static/style.css")).status_code == 200


async def test_home_shows_hits_cards_with_webp(client, session_maker, monkeypatch):
    products = await seed(session_maker)
    monkeypatch.setattr(get_settings(), "bot_username", "mehribon_test_bot")
    async with session_maker() as session:
        cake = await session.get(Product, products["cake"].id)
        cake.is_hit, cake.image_path = True, "products/a.jpg"
        await session.commit()
    page = (await client.get("/")).text
    assert "Xitlar" in page and 'src="/media/products/a.webp"' in page
    assert f'href="/product/{products["cake"].slug}"' in page
    assert "demo-sayt" in page and "DEMO</span>" in page
    assert (await client.get("/static/img/hero.webp")).status_code == 200


async def test_new_year_theme_has_one_switch(client, session_maker):
    page = (await client.get("/")).text
    assert "new_year.css" in page and 'class="ny"' in page and "ny-snow" in page
    # где клиент занят заказом, снег не падает
    assert "ny-snow" not in (await client.get("/cart")).text
    for path in ("/static/new_year.css", "/static/img/ny/fir.svg"):
        assert (await client.get(path)).status_code == 200

    await set_theme(session_maker, "")
    page = (await client.get("/")).text
    assert "new_year.css" not in page and "ny-snow" not in page and 'class="ny' not in page


async def test_3d_constructor_opens_only_for_cakes(client, session_maker):
    cake = (await seed(session_maker))["cake"]
    url = f"/catalog/cakes/{cake.id}/customize"
    assert (await client.get(url)).status_code == 404
    async with session_maker() as session:
        (await session.get(Product, cake.id)).allows_inscription = True
        await session.commit()
    page = await client.get(url)
    assert page.status_code == 200 and "3D Tort konstruktori" in page.text
    assert url in (await client.get(f"/product/{cake.slug}")).text
    assert (await client.get("/static/customize.js")).status_code == 200
    assert (await client.get("/catalog/cakes/abc/customize")).status_code == 404


async def test_every_card_can_go_to_the_cart(client, session_maker):
    cake = (await seed(session_maker))["cake"]
    async with session_maker() as session:
        (await session.get(Product, cake.id)).unit = Unit.KG
        await session.commit()
    page = (await client.get("/menu")).text
    assert 'value="1" min="1"' in page and "Tanlash" not in page
    slug = re.search(r'href="/category/([^"]+)"', page)[1]
    cheap = await client.get(f"/category/{slug}", params={"high": "1", "sort": "cheap"})
    assert cheap.status_code == 200 and "Bu narxda mahsulot topilmadi" in cheap.text
    assert (await client.get(f"/category/{slug}", params={"page": "99"})).status_code == 200
    assert (await client.get("/category/yoq")).status_code == 404
    response = await client.post(
        "/cart/add",
        data={"product_id": cake.id, "quantity": "1"},
        headers={"Origin": str(client.base_url).rstrip("/"), "Accept": "application/json"},
    )
    assert response.json() == {"count": 1}


async def test_search_filters_catalog(client, session_maker):
    products = await seed(session_maker)
    link = f'href="/product/{products["cake"].slug}"'
    found = (await client.get("/menu", params={"q": products["cake"].name.upper()})).text
    assert link in found
    empty = (await client.get("/menu", params={"q": "<yo'q>"})).text
    assert "hech narsa topilmadi" in empty and "<yo'q>" not in empty and link not in empty


async def test_about_page_and_photos(client):
    resp = await client.get("/about")
    assert resp.status_code == 200
    page = resp.text
    for expected in (
        "Mehribon — shirinlikdan ham ortiq mehr",
        "Ergasheva O‘g‘iloy",
        "Mehribon Shirinliklari asoschisi",
        "Bizning mahsulotlarimiz",
        "Ochilish marosimi",
        "Mehribon — har bir shirinlikda mehr, har bir lahzada baxt!",
    ):
        assert expected in page

    srcs = set(re.findall(r'/static/img/mehribon/[^"\s]+', page))
    assert len(srcs) >= 12
    for src in srcs:
        assert (await client.get(src)).status_code == 200, src

    for other in ("/", "/menu", "/contacts", "/delivery", "/aksiya"):
        assert "/static/img/mehribon/" not in (await client.get(other)).text


async def test_instagram_video_carousel_on_home(client):
    page = (await client.get("/")).text
    assert "Instagram’dagi roliklarimiz" in page
    assert "Mehribon olamidan eng samimiy lahzalar va shirin taassurotlar." in page
    assert "Barchasi Instagram’da" in page
    assert f'href="{business.INSTAGRAM_URL}"' in page
    for code in business.INSTAGRAM_REELS:
        assert f"/static/media/reels/{code}.mp4" in page
        assert f"/static/media/reels/{code}.webp" in page
        assert (await client.get(f"/static/media/reels/{code}.webp")).status_code == 200
    first_mp4 = f"/static/media/reels/{business.INSTAGRAM_REELS[0]}.mp4"
    assert (await client.get(first_mp4)).status_code == 200
    assert (await client.get("/static/reels.js")).status_code == 200
