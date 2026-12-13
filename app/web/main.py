from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from sqladmin import Admin

from app.admin.auth import AdminAuth
from app.admin.daywork import CustomersView, DayView
from app.admin.payments import PaymentsView
from app.admin.security import AdminGuardMiddleware, LoginLimiter
from app.admin.stats import StatsView
from app.admin.views import (
    BannerAdmin,
    BranchAdmin,
    CakeDesignAdmin,
    CakeOptionAdmin,
    CategoryAdmin,
    ClosedDayAdmin,
    CourierAdmin,
    OrderAdmin,
    ProductAdmin,
    PromoCodeAdmin,
    ReviewAdmin,
    SiteSettingsAdmin,
)
from app.config import get_settings
from app.db.base import make_engine, make_session_maker
from app.web.cart import router as cart_router
from app.web.courier import router as courier_router
from app.web.owner import router as owner_router
from app.web.pay import api as payments_api
from app.web.pay import pages as payment_pages
from app.web.routes import load_nav, render, router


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
    app.include_router(cart_router)
    app.include_router(courier_router)
    app.include_router(owner_router)
    app.include_router(payments_api)
    app.include_router(payment_pages)
    # перебор паролей в кабинетах курьера и владельца
    app.state.cabinet_limiter = LoginLimiter()
    # защита группы админов от потока ложных заказов с одного адреса
    app.state.order_limiter = LoginLimiter(max_attempts=10, window=60 * 60)

    app.state.design_limiter = LoginLimiter(max_attempts=30, window=60 * 60)
    # запуск оплаты и callback без подписи (Uzum): не больше 60 запросов в минуту с адреса
    app.state.callback_limiter = LoginLimiter(max_attempts=60, window=60)

    @app.exception_handler(404)
    async def not_found(request: Request, _: Exception):
        await load_nav(request)  # шапка и тема сайта как на остальных страницах
        return render(request, "404.html", status_code=404)

    settings.media_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/media", StaticFiles(directory=settings.media_dir), name="media")
    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")

    admin = Admin(
        app,
        # отдельная фабрика: SQLAdmin меняет настройки переданной фабрики сессий
        session_maker=make_session_maker(engine),
        title="Mehribon",
        logo_url="/static/img/logo.svg",
        authentication_backend=AdminAuth(settings),
        templates_dir=str(Path(__file__).parent.parent / "admin" / "templates"),
    )
    StatsView.sessions = app.state.session_maker
    DayView.sessions = CustomersView.sessions = app.state.session_maker
    PaymentsView.sessions = app.state.session_maker
    for view in (
        *(DayView, StatsView, CustomersView, PaymentsView),
        *(CategoryAdmin, ProductAdmin, BranchAdmin, CourierAdmin, OrderAdmin),
        *(CakeOptionAdmin, CakeDesignAdmin),
        *(PromoCodeAdmin, BannerAdmin, ReviewAdmin, ClosedDayAdmin, SiteSettingsAdmin),
    ):
        admin.add_view(view)

    return app
