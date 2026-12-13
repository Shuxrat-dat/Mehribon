# Точка входа для Vercel: то же приложение, что запускает uvicorn в Docker.
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.web.main import create_app

# до функции доходит только прокси Vercel, поэтому его заголовки о схеме https и IP верны
app = ProxyHeadersMiddleware(create_app(), trusted_hosts="*")
