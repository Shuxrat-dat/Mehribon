"""Вход в кабинеты курьера и владельца: подписанная cookie, пароль проверяется по хешу."""

import anyio
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Request, Response
from itsdangerous import BadData, URLSafeTimedSerializer

from app.config import get_settings

SESSION_SECONDS = 12 * 60 * 60

# хеш ненастоящего пароля: при неверном логине проверка занимает столько же времени,
# и по скорости ответа нельзя узнать, существует ли такой логин
_DUMMY_HASH = PasswordHasher().hash("not-a-real-password")


def _serializer(name: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().secret_key.get_secret_value(), salt=name)


def read_session(request: Request, name: str) -> int | str | None:
    try:
        data = _serializer(name).loads(request.cookies.get(name, ""), max_age=SESSION_SECONDS)
    except BadData:
        return None
    return data.get("v") if isinstance(data, dict) else None


def start_session(response: Response, name: str, value: int | str, path: str) -> None:
    response.set_cookie(
        name,
        _serializer(name).dumps({"v": value}),
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="strict",
        secure=get_settings().cookie_secure,
        path=path,
    )


def end_session(response: Response, name: str, path: str) -> None:
    response.delete_cookie(name, path=path)


async def password_ok(stored_hash: str | None, password: str) -> bool:
    """Без сохранённого хеша вход невозможен, но время проверки то же."""

    def check() -> bool:
        try:
            verified = PasswordHasher().verify(stored_hash or _DUMMY_HASH, password[:200])
        except (VerificationError, InvalidHashError):
            return False
        return verified and stored_hash is not None

    return await anyio.to_thread.run_sync(check)
