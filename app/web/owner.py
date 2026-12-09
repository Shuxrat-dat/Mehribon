"""Кабинет владельца: сводка, заказы в работе, курьеры, последние заказы."""

import hmac
import logging
from datetime import datetime, timedelta

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app import business
from app.admin.views import UZ
from app.config import get_settings
from app.services import stats
from app.web.routes import render
from app.web.staff import end_session, password_ok, read_session, start_session

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/owner", default_response_class=HTMLResponse)

COOKIE = "mehribon_owner"
PATH = "/owner"
PERIODS = {1: "Bugun", 7: "7 kun", 30: "30 kun"}
RECENT = 15


def _go(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def _is_owner(request: Request) -> bool:
    return read_session(request, COOKIE) == get_settings().admin_username


def _login_page(request: Request, error: str = "", status_code: int = 200):
    return render(
        request,
        "cabinet_login.html",
        status_code=status_code,
        title="Rahbar kabineti",
        action="/owner/login",
        error=error,
    )


@router.get("/login")
async def login_page(request: Request):
    return _go(PATH) if _is_owner(request) else _login_page(request)


@router.post("/login")
async def login(request: Request):
    settings = get_settings()
    ip = request.client.host if request.client else "unknown"
    if not request.app.state.cabinet_limiter.try_acquire(f"owner:{ip}"):
        logger.warning("Вход владельца временно заблокирован: слишком много попыток")
        message = "Juda ko‘p urinish. 15 daqiqadan keyin qayta urinib ko‘ring."
        return _login_page(request, message, 429)
    form = await request.form()
    name = str(form.get("login", "")).strip()[:100]
    same_name = hmac.compare_digest(name.encode(), settings.admin_username.encode())
    password = str(form.get("password", ""))
    # пароль проверяется всегда: по времени ответа не видно, верен ли логин
    verified = await password_ok(settings.admin_password_hash.get_secret_value(), password)
    if not (same_name and verified):
        logger.warning("Неудачный вход владельца")
        return _login_page(request, "Login yoki parol noto‘g‘ri.", 400)
    request.app.state.cabinet_limiter.reset(f"owner:{ip}")
    response = _go(PATH)
    start_session(response, COOKIE, settings.admin_username, PATH)
    return response


@router.post("/logout")
async def logout():
    response = _go("/owner/login")
    end_session(response, COOKIE, PATH)
    return response


def _chart(summary: dict, filters: stats.Filters) -> list[dict]:
    """Столбик на каждый день периода, в том числе на день без продаж."""
    totals = {day: (count, total) for day, count, total in summary["days"]}
    days = [
        filters.date_from + timedelta(days=offset)
        for offset in range((filters.date_to - filters.date_from).days + 1)
    ]
    biggest = max((totals.get(day, (0, 0))[1] for day in days), default=0) or 1
    return [
        {
            "label": f"{day:%d.%m}",
            "count": totals.get(day, (0, 0))[0],
            "total": totals.get(day, (0, 0))[1],
            "percent": round(totals.get(day, (0, 0))[1] * 100 / biggest),
        }
        for day in days
    ]


@router.get("")
async def cabinet(request: Request, days: int = 7):
    if not _is_owner(request):
        return _go("/owner/login")
    days = days if days in PERIODS else 7
    today = datetime.now(business.TASHKENT).date()
    filters = stats.parse_filters(
        {"date_from": str(today - timedelta(days=days - 1)), "date_to": str(today)}, today
    )
    async with request.app.state.session_maker() as session:
        summary = await stats.summary(session, filters)
        live = await stats.live_orders(session)
        couriers = await stats.couriers_overview(session, filters)
        recent, total = await stats.history(session, filters, 1)
    return render(
        request,
        "owner.html",
        days=days,
        periods=PERIODS,
        summary=summary,
        chart=_chart(summary, filters),
        live=live,
        couriers=couriers,
        recent=recent[:RECENT],
        total=total,
        labels=UZ,
        tz=business.TASHKENT,
    )
