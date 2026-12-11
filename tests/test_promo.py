"""Новогодняя акция на сайте."""

from app import business
from tests.test_admin import client  # noqa: F401


async def test_promo_is_on_the_site_but_not_in_the_cart(client):  # noqa: F811
    home = (await client.get("/")).text
    assert "Yangi Yil aksiyasi" in home and business.PROMO_RULES[0] in home
    assert 'id="gift"' not in (await client.get("/cart")).text
    for path in ("/static/img/aksiya.webp", "/static/promo.js"):
        assert (await client.get(path)).status_code == 200
