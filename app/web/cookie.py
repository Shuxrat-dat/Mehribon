"""Корзина в подписанной cookie: на сервере ничего не хранится, подделать нельзя."""

from fastapi import Request, Response
from itsdangerous import BadData, URLSafeSerializer

from app.config import get_settings

NAME = "cart"
MAX_AGE = 7 * 24 * 3600


def _serializer(salt: str = "cart") -> URLSafeSerializer:
    return URLSafeSerializer(get_settings().secret_key.get_secret_value(), salt=salt)


def read_cart(request: Request) -> dict:
    try:
        return _serializer().loads(request.cookies.get(NAME, ""))
    except BadData:
        return {"items": []}


def read_orders(request: Request) -> list[int]:
    """Номера заказов, оформленных из этого браузера."""
    try:
        return _serializer("orders").loads(request.cookies.get("orders", ""))
    except BadData:
        return []


def write_orders(response: Response, numbers: list[int]) -> None:
    response.set_cookie(
        "orders",
        _serializer("orders").dumps(numbers),
        max_age=90 * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=get_settings().cookie_secure,
    )


def write_cart(response: Response, data: dict) -> None:
    response.set_cookie(
        NAME,
        _serializer().dumps(data),
        max_age=MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=get_settings().cookie_secure,
    )
