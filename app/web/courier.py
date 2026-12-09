"""Кабинет курьера: заказы на доставку, смена статуса, история и итоги."""

import logging
import re
from datetime import datetime, time, timedelta
from pathlib import Path as FilePath
from typing import Literal

from fastapi import APIRouter, Path, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import selectinload

from app.admin.views import LOGIN_PATTERN, UZ
from app.business import TASHKENT
from app.config import get_settings
from app.db.models import Courier, PushSubscription
from app.services import status
from app.web.routes import render
from app.web.staff import end_session, password_ok, read_session, start_session

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/courier", default_response_class=HTMLResponse)

COOKIE = "mehribon_courier"
PATH = "/courier"
HISTORY_DAYS = 30
MESSAGES = {"changed": "Buyurtma holati o‘zgargan, ro‘yxat yangilandi."}
ACTIONS = {
    "take": status.take,
    "release": status.release,
    "go": status.go,
    "delivered": status.delivered,
}


def _go(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def _day_start(now: datetime) -> datetime:
    return datetime.combine(now.date(), time.min, TASHKENT)


async def _current(request: Request) -> Courier | None:
    """Курьер из cookie; отключённый в админке теряет доступ сразу."""
    courier_id = read_session(request, COOKIE)
    if not isinstance(courier_id, int):
        return None
    async with request.app.state.session_maker() as session:
        courier = await session.scalar(
            select(Courier).options(selectinload(Courier.branch)).where(Courier.id == courier_id)
        )
    return courier if courier and courier.is_active and courier.login else None


def _login_page(request: Request, error: str = "", status_code: int = 200):
    return render(
        request,
        "cabinet_login.html",
        status_code=status_code,
        title="Kuryer kabineti",
        action="/courier/login",
        error=error,
    )


@router.get("/login")
async def login_page(request: Request):
    return _go(PATH) if await _current(request) else _login_page(request)


@router.post("/login")
async def login(request: Request):
    ip = request.client.host if request.client else "unknown"
    if not request.app.state.cabinet_limiter.try_acquire(f"courier:{ip}"):
        logger.warning("Вход курьера временно заблокирован: слишком много попыток")
        message = "Juda ko‘p urinish. 15 daqiqadan keyin qayta urinib ko‘ring."
        return _login_page(request, message, 429)
    form = await request.form()
    name = str(form.get("login", "")).strip().lower()[:30]
    password = str(form.get("password", ""))
    courier = None
    if re.fullmatch(LOGIN_PATTERN, name):
        async with request.app.state.session_maker() as session:
            courier = await session.scalar(select(Courier).where(Courier.login == name))
    usable = courier is not None and courier.is_active
    if not await password_ok(courier.password_hash if usable else None, password):
        logger.warning("Неудачный вход курьера")
        return _login_page(request, "Login yoki parol noto‘g‘ri.", 400)
    request.app.state.cabinet_limiter.reset(f"courier:{ip}")
    response = _go(PATH)
    start_session(response, COOKIE, courier.id, PATH)
    return response


@router.post("/logout")
async def logout():
    response = _go("/courier/login")
    end_session(response, COOKIE, PATH)
    return response


@router.get("")
async def cabinet(request: Request, m: str = ""):
    courier = await _current(request)
    if courier is None:
        return _go("/courier/login")
    today = _day_start(datetime.now(TASHKENT))
    async with request.app.state.session_maker() as session:
        mine, free = await status.courier_orders(session, courier)
        totals = await status.courier_totals(
            session, courier, today, today - timedelta(days=HISTORY_DAYS)
        )
    return render(
        request,
        "courier.html",
        courier=courier,
        mine=mine,
        free=free,
        totals=totals,
        labels=UZ,
        push_key=get_settings().vapid_public_key if get_settings().push_enabled else "",
        message=MESSAGES.get(m, ""),
    )


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=20, max_length=200)
    auth: str = Field(min_length=8, max_length=100)


class PushSubscribe(BaseModel):
    endpoint: str = Field(pattern=r"^https://[^\s]{10,590}$")
    keys: PushKeys


class PushUnsubscribe(BaseModel):
    endpoint: str = Field(max_length=600)


@router.get("/sw.js")
async def service_worker():
    """Скрипт, который показывает уведомление, даже когда сайт закрыт."""
    return FileResponse(
        FilePath(__file__).parent / "static" / "push-sw.js",
        media_type="text/javascript",
        headers={"Cache-Control": "no-cache"},
    )


@router.post("/push")
async def push_subscribe(request: Request, data: PushSubscribe):
    courier = await _current(request)
    if courier is None:
        return JSONResponse({"auth": False}, status_code=401)
    async with request.app.state.session_maker() as session:
        known = await session.scalar(
            select(PushSubscription).where(PushSubscription.endpoint == data.endpoint)
        )
        if known is None:
            session.add(
                PushSubscription(
                    courier_id=courier.id,
                    endpoint=data.endpoint,
                    p256dh=data.keys.p256dh,
                    auth=data.keys.auth,
                )
            )
        else:  # тот же браузер, возможно, вошёл под другим курьером
            known.courier_id = courier.id
            known.p256dh, known.auth = data.keys.p256dh, data.keys.auth
        await session.commit()
    return JSONResponse({"ok": True})


@router.post("/push/off")
async def push_unsubscribe(request: Request, data: PushUnsubscribe):
    courier = await _current(request)
    if courier is None:
        return JSONResponse({"auth": False}, status_code=401)
    async with request.app.state.session_maker() as session:
        await session.execute(
            delete(PushSubscription).where(
                PushSubscription.endpoint == data.endpoint,
                PushSubscription.courier_id == courier.id,
            )
        )
        await session.commit()
    return JSONResponse({"ok": True})


@router.get("/poll")
async def poll(request: Request):
    """Номера свободных и своих заказов: страница курьера сверяет их раз в 10 секунд."""
    courier = await _current(request)
    if courier is None:
        return JSONResponse({"auth": False}, status_code=401)
    async with request.app.state.session_maker() as session:
        mine, free = await status.courier_orders(session, courier)
    return JSONResponse({"auth": True, "mine": [o.id for o in mine], "free": [o.id for o in free]})


@router.get("/history")
async def history(request: Request):
    courier = await _current(request)
    if courier is None:
        return _go("/courier/login")
    today = _day_start(datetime.now(TASHKENT))
    since = today - timedelta(days=HISTORY_DAYS)
    async with request.app.state.session_maker() as session:
        orders = await status.courier_history(session, courier, since)
        totals = await status.courier_totals(session, courier, today, since)
    return render(
        request,
        "courier_history.html",
        courier=courier,
        orders=orders,
        totals=totals,
        days=HISTORY_DAYS,
    )


@router.post("/order/{order_id}/{action}")
async def change(
    request: Request,
    action: Literal["take", "release", "go", "delivered"],
    order_id: int = Path(ge=1, le=999_999_999),
):
    courier = await _current(request)
    if courier is None:
        return _go("/courier/login")
    async with request.app.state.session_maker() as session:
        order = await ACTIONS[action](session, order_id, courier, via_web=True)
    return _go(PATH if order else f"{PATH}?m=changed")
