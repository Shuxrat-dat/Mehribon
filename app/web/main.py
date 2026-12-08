from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from sqladmin import Admin

from app.admin.auth import AdminAuth
from app.admin.security import AdminGuardMiddleware
from app.admin.views import CategoryAdmin, OrderAdmin, ProductAdmin
from app.config import get_settings
from app.db.base import make_engine, make_session_maker
from app.web.routes import render, router


def create_app() -> FastAPI:
    settings = get_settings()
    engine = make_engine()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        await engine.dispose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(AdminGuardMiddleware)
    app.state.engine = engine
    app.state.session_maker = make_session_maker(engine)
    app.include_router(router)

    @app.exception_handler(404)
    async def not_found(request: Request, _: Exception):
        return render(request, "404.html", status_code=404)

    settings.media_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/media", StaticFiles(directory=settings.media_dir), name="media")
    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")

    admin = Admin(
        app,
        # отдельная фабрика: SQLAdmin меняет настройки переданной фабрики сессий
        session_maker=make_session_maker(engine),
        title="Mehribon",
        authentication_backend=AdminAuth(settings),
    )
    for view in (CategoryAdmin, ProductAdmin, OrderAdmin):
        admin.add_view(view)

    return app
