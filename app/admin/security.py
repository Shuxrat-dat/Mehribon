import time
from collections import defaultdict, deque
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class AdminGuardMiddleware:
    """CSRF по заголовку Origin/Referer и запрет встраивания: админка и формы сайта."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # провайдеры оплаты шлют callback без Origin; их запросы проверяются подписью или ключом
        callback = scope["path"].startswith("/api/payments/")
        if scope["method"] not in SAFE_METHODS and not callback:
            headers = Headers(scope=scope)
            source = headers.get("origin") or headers.get("referer") or ""
            if not source or urlsplit(source).netloc != headers.get("host"):
                response = PlainTextResponse("CSRF tekshiruvi o‘tmadi", status_code=403)
                await response(scope, receive, send)
                return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                response_headers = MutableHeaders(scope=message)
                response_headers["X-Frame-Options"] = "DENY"
                response_headers["X-Content-Type-Options"] = "nosniff"
                response_headers["Referrer-Policy"] = "same-origin"
            await send(message)

        await self.app(scope, receive, send_with_headers)


class LoginLimiter:
    """Не больше max_attempts попыток входа с одного IP за window секунд.

    Счётчик в памяти: процесс web один, после перезапуска он обнуляется.
    """

    def __init__(self, max_attempts: int = 5, window: int = 15 * 60) -> None:
        self.max_attempts = max_attempts
        self.window = window
        self._attempts: dict[str, deque[float]] = defaultdict(deque)

    def try_acquire(self, key: str) -> bool:
        now = time.monotonic()
        attempts = self._attempts[key]
        while attempts and now - attempts[0] > self.window:
            attempts.popleft()
        if len(attempts) >= self.max_attempts:
            return False
        attempts.append(now)
        return True

    def reset(self, key: str) -> None:
        self._attempts.pop(key, None)
