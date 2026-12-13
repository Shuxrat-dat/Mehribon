# Точка входа для Vercel: то же приложение, что запускает uvicorn в Docker.
from urllib.parse import parse_qsl, urlencode

from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.web.main import create_app

PATH_PARAM = "__vpath"


def restore_path(app):
    """rewrite в vercel.json ведёт всё на /api/index, а настоящий путь кладёт в __vpath."""

    async def wrapper(scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            query = parse_qsl(scope.get("query_string", b"").decode(), keep_blank_values=True)
            path = next((value for key, value in query if key == PATH_PARAM), None)
            if path is not None:
                rest = [(key, value) for key, value in query if key != PATH_PARAM]
                path = "/" + path.lstrip("/")
                scope = dict(
                    scope, path=path, raw_path=path.encode(), query_string=urlencode(rest).encode()
                )
        await app(scope, receive, send)

    return wrapper


# до функции доходит только прокси Vercel, поэтому его заголовки о схеме https и IP верны
app = restore_path(ProxyHeadersMiddleware(create_app(), trusted_hosts="*"))
