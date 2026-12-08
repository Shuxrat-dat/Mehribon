import hmac
import logging

import anyio
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqladmin.authentication import AuthenticationBackend
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

from app.admin.security import LoginLimiter
from app.config import Settings

logger = logging.getLogger(__name__)

SESSION_SECONDS = 8 * 60 * 60


class AdminAuth(AuthenticationBackend):
    def __init__(self, settings: Settings) -> None:
        super().__init__(
            secret_key=settings.secret_key.get_secret_value(),
            session_cookie="mehribon_admin",
            max_age=SESSION_SECONDS,
            path="/admin",
            same_site="strict",
            https_only=settings.cookie_secure,
        )
        self.username = settings.admin_username
        self.password_hash = settings.admin_password_hash.get_secret_value()
        self.limiter = LoginLimiter()

    async def login(self, request: Request) -> Response | bool:
        ip = request.client.host if request.client else "unknown"
        if not self.limiter.try_acquire(ip):
            logger.warning("Вход в админку временно заблокирован: слишком много попыток")
            return PlainTextResponse(
                "Juda ko‘p urinish. 15 daqiqadan keyin qayta urinib ko‘ring.", status_code=429
            )

        form = await request.form()
        username = str(form.get("username", ""))
        password = str(form.get("password", ""))[:200]
        password_ok = await anyio.to_thread.run_sync(self._verify, password)
        if not (hmac.compare_digest(username.encode(), self.username.encode()) and password_ok):
            logger.warning("Неудачный вход в админку")
            return False

        self.limiter.reset(ip)
        request.session.clear()
        request.session["user_id"] = self.username
        return True

    def _verify(self, password: str) -> bool:
        try:
            return PasswordHasher().verify(self.password_hash, password)
        except (VerificationError, InvalidHashError):
            return False

    async def logout(self, request: Request) -> bool:
        request.session.clear()
        return False

    async def authenticate(self, request: Request) -> bool:
        return request.session.get("user_id") == self.username
