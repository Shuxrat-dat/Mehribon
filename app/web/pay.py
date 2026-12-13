"""Онлайн-оплата на сайте: адреса для провайдеров (callback) и страница оплаты заказа.

Статус «оплачен» ставят только проверенные запросы провайдеров или серверная проверка
статуса у провайдера. Возврат клиента на наш адрес ничего не подтверждает сам.
"""

import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy import select

from app.config import get_settings
from app.db.models import Order, Payment, PaymentState, PaymentStatus
from app.services import payments
from app.services.payments import click, core, payme, paynet, uzum
from app.web.cookie import read_orders
from app.web.routes import load_nav, render

api = APIRouter(prefix="/api/payments")
pages = APIRouter(default_response_class=HTMLResponse, dependencies=[Depends(load_nav)])


def base_url(request: Request) -> str:
    return get_settings().site_url or str(request.base_url).rstrip("/")


async def _json(request: Request) -> object:
    try:
        return json.loads(await request.body())
    except ValueError:
        return None


def _limited(request: Request) -> bool:
    client = request.client.host if request.client else "?"
    return not request.app.state.callback_limiter.try_acquire(client)


@api.post("/click/prepare")
@api.post("/click/complete")
async def click_callback(request: Request):
    form = {key: value for key, value in (await request.form()).items() if isinstance(value, str)}
    complete = request.url.path.endswith("/complete")
    async with request.app.state.session_maker() as session:
        answer = await click.handle(session, form, get_settings(), complete)
    return JSONResponse(answer)


@api.post("/payme")
async def payme_callback(request: Request):
    body = await _json(request)
    if body is None:
        message = {"uz": "JSON xato", "ru": "Ошибка JSON", "en": "Parse error"}
        return JSONResponse({"id": None, "error": {"code": -32700, "message": message}})
    async with request.app.state.session_maker() as session:
        answer = await payme.handle(
            session, body, request.headers.get("authorization", ""), get_settings()
        )
    return JSONResponse(answer)


@api.post("/paynet")
async def paynet_callback(request: Request):
    settings = get_settings()
    # по спецификации UWS неверный логин — HTTP 401 без тела
    if not paynet.authorized(request.headers.get("authorization", ""), settings):
        return Response(status_code=401)
    body = await _json(request)
    if body is None:
        error = {"code": -32700, "message": "Parse error"}
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": error})
    async with request.app.state.session_maker() as session:
        return JSONResponse(await paynet.handle(session, body, settings))


@api.post("/uzum")
@api.post("/card")
async def uzum_callback(request: Request):
    if _limited(request):
        return Response(status_code=429)
    body = await _json(request)
    if not isinstance(body, dict):
        return Response(status_code=400)
    async with request.app.state.session_maker() as session:
        payment = await uzum.find(session, str(body.get("orderId", ""))[:64])
        if payment is not None:
            try:
                # тело callback не подписано: статус берём только из getOrderStatus
                await payments.ADAPTERS[payment.provider].check(session, payment, get_settings())
            except payments.PaymentError:
                await session.rollback()
                return Response(status_code=503)  # Uzum повторит callback
        core.log_webhook(session, "uzum", "callback", body, payment)
        await session.commit()
    return JSONResponse({"ok": True})


async def _page(request: Request, order_id: int, error: str = "", status_code: int = 200):
    if order_id not in read_orders(request):  # только заказы из этого браузера
        raise HTTPException(404)
    async with request.app.state.session_maker() as session:
        order = await session.get(Order, order_id)
        if order is None:
            raise HTTPException(404)
        payment = await session.scalar(
            select(Payment).where(Payment.order_id == order.id).order_by(Payment.id.desc())
        )
        options = await payments.options(session, get_settings())
    if not error and payment and payment.status == PaymentStatus.FAILED:
        error = payment.error or "To‘lov amalga oshmadi"
    return render(
        request,
        "pay.html",
        status_code=status_code,
        order=order,
        payment=payment,
        options=[option for option in options if option.mode != "off"],
        methods=payments.METHODS,
        error=error,
        states=PaymentState,
        statuses=PaymentStatus,
    )


@pages.get("/pay/{order_id}")
async def pay_page(request: Request, order_id: int):
    return await _page(request, order_id)


async def start_payment(request: Request, order_id: int, method: str) -> str:
    """Адрес, куда отправить клиента: страница провайдера или наша страница оплаты."""
    async with request.app.state.session_maker() as session:
        payment = await payments.start(session, order_id, method, get_settings(), base_url(request))
    return payment.pay_url or f"/pay/{order_id}"


@pages.post("/pay/{order_id}")
async def pay_start(request: Request, order_id: int):
    if order_id not in read_orders(request):
        raise HTTPException(404)
    if _limited(request):
        return await _page(request, order_id, "Juda ko‘p urinish. Birozdan keyin.", 429)
    method = str((await request.form()).get("payment", ""))
    try:
        target = await start_payment(request, order_id, method)
    except payments.PaymentError as error:
        return await _page(request, order_id, str(error), 400)
    return RedirectResponse(target, status_code=303)


@pages.post("/pay/{order_id}/manual")
async def pay_manual(request: Request, order_id: int):
    if order_id not in read_orders(request):
        raise HTTPException(404)
    async with request.app.state.session_maker() as session:
        try:
            await payments.claim_manual(session, order_id)
        except payments.PaymentError as error:
            return await _page(request, order_id, str(error), 400)
    return RedirectResponse(f"/pay/{order_id}", status_code=303)


@pages.get("/pay/{order_id}/return")
async def pay_return(request: Request, order_id: int):
    """Клиент вернулся от провайдера. Для Uzum статус спрашиваем у самого Uzum."""
    if order_id not in read_orders(request):
        raise HTTPException(404)
    async with request.app.state.session_maker() as session:
        payment = await session.scalar(
            select(Payment)
            .where(Payment.order_id == order_id, Payment.provider.in_(("uzum", "card")))
            .order_by(Payment.id.desc())
            .with_for_update()
        )
        waiting = (PaymentStatus.CREATED, PaymentStatus.PENDING)
        if payment and payment.provider_txn_id and payment.status in waiting:
            try:
                await payments.ADAPTERS[payment.provider].check(session, payment, get_settings())
                await session.commit()
            except payments.PaymentError:
                await session.rollback()
    return RedirectResponse(f"/pay/{order_id}", status_code=303)
