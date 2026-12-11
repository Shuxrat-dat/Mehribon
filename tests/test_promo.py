"""Новогодняя акция на сайте."""

from app import business
from tests.test_admin import client  # noqa: F401


async def test_promo_is_on_the_site_but_not_in_the_cart(client):  # noqa: F811
    home = (await client.get("/")).text
    assert "Yangi Yil aksiyasi" in home and business.PROMO_RULES[0] in home
    assert 'id="gift"' not in (await client.get("/cart")).text
    for name in ("aksiya-art", "aksiya-art-mobile"):
        assert (await client.get(f"/static/img/{name}.webp")).status_code == 200
    assert (await client.get("/static/promo.js")).status_code == 200


async def test_header_sections_open(client):  # noqa: F811
    home = (await client.get("/")).text
    pages = ("/menu", "/aksiya", "/delivery", "/payments", "/about", "/contacts")
    for path in (*pages, "/favorites", "/account"):
        assert f'href="{path}"' in home
        assert (await client.get(path)).status_code == 200
    assert (await client.get("/aksiya/yangi-yil")).status_code == 200
    assert (await client.get("/static/img/logo.svg")).status_code == 200
