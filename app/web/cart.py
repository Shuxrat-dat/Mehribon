"""Корзина и оформление заказа на сайте. Без JavaScript: обычные формы."""

import json
import uuid
from datetime import date, timedelta

import anyio
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy.orm import selectinload
from starlette.datastructures import UploadFile

from app import business
from app.admin.images import MAX_BYTES, save_product_image
from app.config import get_settings
from app.db.models import CakeDesign, DeliveryType, Order, PaymentState
from app.services import cakes, cart, delivery, orders, payments
from app.services.menu import get_product
from app.web.cookie import read_cart, read_orders, write_cart, write_orders
from app.web.pay import start_payment
from app.web.routes import _number, load_nav, product_response, render

router = APIRouter(default_response_class=HTMLResponse, dependencies=[Depends(load_nav)])

FIELDS = (
    *("branch_id", "day", "time", "delivery_type", "address", "lat", "lon", "name", "phone"),
    *("comment", "payment"),
)


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


async def _form(request: Request) -> dict[str, str]:
    form = await request.form()
    return {key: value for key, value in form.items() if isinstance(value, str)}


async def _cart_page(request: Request, values: dict, error: str = "", status_code: int = 200):
    data = read_cart(request)
    async with request.app.state.session_maker() as session:
        items, lines = await cart.load(session, data["items"])
        branches = await cart.active_branches(session)
        free = await orders.open_dates(session, orders.now(), count=1)
        options = await payments.options(session, get_settings())
    today = orders.now().date()
    response = render(
        request,
        "cart.html",
        status_code=status_code,
        lines=lines,
        total=sum(line.total for line in lines),
        branches=branches,
        values=values,
        error=error,
        key=uuid.uuid4(),
        min_day=free[0] if free else today,
        max_day=today + timedelta(days=business.MAX_DAYS_AHEAD),
        count=cart.count(items),
        payment_options=options,
    )
    # новые цены и пропавшие товары запоминаются: клиент их уже увидел
    write_cart(response, {**data, "items": items})
    return response


@router.get("/cart")
async def cart_page(request: Request):
    return await _cart_page(request, values={})


@router.post("/cart/add")
async def add(request: Request):
    form = await _form(request)
    product_id = _number(form.get("product_id", ""))
    if product_id is None:
        raise HTTPException(status_code=404)
    async with request.app.state.session_maker() as session:
        product = await get_product(session, product_id=product_id)
    if product is None:
        raise HTTPException(status_code=404)

    data = read_cart(request)
    wants_json = request.headers.get("accept") == "application/json"
    try:
        quantity = orders.parse_quantity(form.get("quantity", ""), product.unit)
        text = form.get("inscription", "").strip()
        inscription = orders.clean_text(text, 1, business.MAX_INSCRIPTION) if text else None
        variant = _number(form.get("variant", ""))
        items = cart.add(data["items"], product, quantity, inscription, variant)
    except orders.InputError as error:
        if wants_json:
            return JSONResponse({"error": str(error)}, status_code=400)
        return product_response(request, product, str(error), status_code=400)
    # скрипту карточек нужно только новое число; без JavaScript открывается корзина
    if wants_json:
        async with request.app.state.session_maker() as session:
            items, lines = await cart.load(session, items)
        total = sum(line.total for line in lines)
        response = JSONResponse(
            {"count": cart.count(items)},
            headers={
                "X-Cart-Count": str(cart.count(items)),
                "X-Cart-Total": str(total),
            },
        )
    else:
        response = _redirect("/cart")
    write_cart(response, {"items": items})
    return response


async def _cake(session, form: dict):
    """Торт и проверенный дизайн из формы конструктора."""
    number = _number(form.get("product_id", ""))
    product = await get_product(session, product_id=number) if number else None
    if product is None or not product.allows_inscription:
        raise HTTPException(status_code=404)
    text = form.get("design", "")
    try:
        raw = json.loads(text) if len(text) <= 20_000 else None
    except (ValueError, RecursionError):
        raw = None
    options = await cakes.load_options(session)
    return product, cakes.clean(raw, options), options


@router.post("/cake/quote", response_class=JSONResponse)
async def cake_quote(request: Request):
    form = await _form(request)
    async with request.app.state.session_maker() as session:
        try:
            product, design, options = await _cake(session, form)
        except orders.InputError as error:
            return JSONResponse({"error": str(error)}, status_code=400)
    rows = cakes.quote(design, product, options)
    return {
        "rows": [[name, business.money(amount)] for name, amount in rows],
        "total": business.money(sum(amount for _, amount in rows)),
    }


@router.post("/cart/cake", response_class=JSONResponse)
async def add_cake(request: Request):
    form = await request.form()
    values = {key: value for key, value in form.items() if isinstance(value, str)}
    client = request.client.host if request.client else "?"
    try:
        # каждый дизайн это запись в базе и картинка на диске
        if not request.app.state.design_limiter.try_acquire(client):
            raise orders.InputError(f"Juda ko‘p urinish. Qo‘ng‘iroq qiling: {business.PHONE_TEXT}")
        async with request.app.state.session_maker() as session:
            product, design, options = await _cake(session, values)
            price = sum(amount for _, amount in cakes.quote(design, product, options))
            text = design["text"]["value"]
            stored = CakeDesign(id=uuid.uuid4(), product_id=product.id, data=design)
            data = read_cart(request)
            items = cart.add_design(
                data["items"], product, stored.id, price, text, values.get("line", "")
            )
            preview = form.get("preview")
            if isinstance(preview, UploadFile):
                content = await preview.read(MAX_BYTES + 1)
                try:
                    stored.preview_path = await anyio.to_thread.run_sync(
                        save_product_image, content, get_settings().media_dir
                    )
                except ValueError as error:
                    raise orders.InputError(str(error)) from error
            session.add(stored)
            await session.commit()
    except orders.InputError as error:
        return JSONResponse({"error": str(error)}, status_code=400)
    response = JSONResponse({"count": cart.count(items)})
    write_cart(response, {"items": items})
    return response


async def _partial_lines(request: Request, data: dict, items: list[dict], in_drawer: bool):
    async with request.app.state.session_maker() as session:
        items, lines = await cart.load(session, items)
    total = sum(line.total for line in lines)
    response = render(request, "_cart_lines.html", lines=lines, total=total, in_drawer=in_drawer)
    response.headers["X-Cart-Count"] = str(cart.count(items))
    response.headers["X-Cart-Total"] = str(total)
    write_cart(response, {**data, "items": items})
    return response


@router.post("/cart/remove")
async def remove(request: Request):
    form = await _form(request)
    data = read_cart(request)
    items = cart.remove(data["items"], form.get("number", ""))
    if request.headers.get("x-cart-partial") == "1":
        return await _partial_lines(request, data, items, form.get("in_drawer") == "1")
    response = _redirect("/cart")
    write_cart(response, {**data, "items": items})
    return response


@router.get("/cart/drawer")
async def drawer(request: Request):
    data = read_cart(request)
    return await _partial_lines(request, data, data["items"], True)


@router.post("/cart/quantity")
async def quantity(request: Request):
    form = await _form(request)
    data = read_cart(request)
    step = {"1": 1, "-1": -1}.get(form.get("delta", ""), 0)
    async with request.app.state.session_maker() as session:
        _, lines = await cart.load(session, data["items"])
    items = cart.change(data["items"], lines, form.get("number", ""), step)
    if request.headers.get("x-cart-partial") == "1":
        return await _partial_lines(request, data, items, form.get("in_drawer") == "1")
    response = _redirect("/cart")
    write_cart(response, {**data, "items": items})
    return response


@router.post("/checkout")
async def checkout(request: Request):
    form = await _form(request)
    values = {name: form.get(name, "") for name in FIELDS}
    data = read_cart(request)
    current = orders.now()
    try:
        draft = await _draft(request, form, data["items"], current)
        client = request.client.host if request.client else "?"
        if not request.app.state.order_limiter.try_acquire(client):
            raise orders.InputError(f"Juda ko‘p urinish. Qo‘ng‘iroq qiling: {business.PHONE_TEXT}")
        async with request.app.state.session_maker() as session:
            order, created = await orders.create_order(session, draft, current)
    except orders.InputError as error:
        return await _cart_page(request, values, str(error), 400)
    except orders.PriceChanged:
        return await _cart_page(request, values, "Narx o‘zgardi. Qaytadan tekshiring.", 409)
    except orders.ProductGone as gone:
        message = f"{gone.name or 'Mahsulot'} hozir mavjud emas. Savatni tekshiring."
        return await _cart_page(request, values, message, 409)

    target = "/order/done"
    if order.payment_state == PaymentState.PENDING:
        target = f"/pay/{order.id}"
        if created:
            try:
                target = await start_payment(request, order.id, order.payment_method)
            except payments.PaymentError:
                pass  # страница оплаты покажет ошибку и даст выбрать способ ещё раз
    response = _redirect(target)
    write_cart(response, {"items": [], "done": order.id})
    # номера своих заказов для «Shaxsiy kabinet»: без регистрации, в подписанной cookie
    mine = [number for number in read_orders(request) if number != order.id]
    write_orders(response, [order.id, *mine][:20])
    return response


async def _draft(request: Request, form: dict, items: list[dict], current) -> orders.Draft:
    async with request.app.state.session_maker() as session:
        branches = {str(branch.id): branch for branch in await cart.active_branches(session)}
    branch = branches.get(form.get("branch_id", ""))
    if branch is None:
        raise orders.InputError("Filialni tanlang")
    try:
        key = uuid.UUID(form.get("key", ""))
        day = date.fromisoformat(form.get("day", ""))
    except ValueError as error:
        raise orders.InputError("Sanani tanlang") from error
    try:
        delivery_type = DeliveryType(form.get("delivery_type", ""))
    except ValueError as error:
        raise orders.InputError("Olib ketish yoki yetkazib berishni tanlang") from error
    address, point = None, None
    if delivery_type == DeliveryType.DELIVERY:
        address = orders.clean_text(form.get("address", ""), 5, 300)
        point = delivery.parse_point(form.get("lat"), form.get("lon"))
    comment = form.get("comment", "").strip()
    promo = form.get("promo", "").strip()
    method = form.get("payment") or "cash"
    if method != "cash":
        async with request.app.state.session_maker() as session:
            usable = await payments.options(session, get_settings())
        if method not in {option.method.code for option in usable if option.mode != "off"}:
            raise orders.InputError("Bu to‘lov usuli hozir ishlamayapti. Boshqasini tanlang.")
    return orders.Draft(
        payment_method=method,
        promo=orders.clean_promo(promo) if promo else None,
        comment=orders.clean_text(comment, 1, 300) if comment else None,
        point=point,
        key=key,
        tg_user_id=None,
        customer_name=orders.clean_text(form.get("name", ""), 2, 150),
        items=items,
        branch_id=branch.id,
        due_at=orders.make_due(
            day, form.get("time", ""), current, branch.open_hour, branch.close_hour
        ),
        delivery_type=delivery_type,
        address=address,
        phone=orders.normalize_phone(form.get("phone", "")),
    )


@router.post("/delivery/quote", response_class=JSONResponse)
async def delivery_quote(request: Request):
    """Цена доставки до оформления. POST: координаты клиента не должны попадать в адрес."""
    form = await _form(request)
    async with request.app.state.session_maker() as session:
        _, lines = await cart.load(session, read_cart(request)["items"])
        branches = {str(branch.id): branch for branch in await cart.active_branches(session)}
    branch = branches.get(form.get("branch_id", ""))
    try:
        point = delivery.parse_point(form.get("lat"), form.get("lon"))
        quote = delivery.quote(branch, point) if branch else None
    except orders.InputError as error:
        return {"text": str(error), "ok": False}
    if quote is None:
        return {"text": "Yetkazib berish narxini operator aniqlaydi.", "ok": True}
    meters, price = quote
    total = sum(line.total for line in lines) + price
    text = (
        f"Yetkazib berish: {business.money(price)} ({meters / 1000:.1f} km). "
        f"Jami: {business.money(total)}"
    )
    return {"text": text, "ok": True}


@router.post("/cart/promo", response_class=JSONResponse)
async def promo_check(request: Request):
    """Проверка промокода до оформления: скидка и сумма товаров после неё."""
    form = await _form(request)
    async with request.app.state.session_maker() as session:
        _, lines = await cart.load(session, read_cart(request)["items"])
        goods = sum(line.total for line in lines)
        try:
            code = orders.clean_promo(form.get("promo", ""))
            _, discount = await orders.quote_promo(session, code, goods, orders.now())
        except orders.InputError as error:
            return {"text": str(error), "ok": False}
    text = (
        f"Chegirma: −{business.money(discount)}. "
        f"Mahsulotlar: {business.money(goods - discount)} (yetkazish alohida)"
    )
    return {"text": text, "ok": True}


@router.post("/account/repeat")
async def repeat(request: Request):
    """Кладёт в корзину то же, что было в своём прошлом заказе, по нынешним ценам."""
    form = await _form(request)
    order_id = _number(form.get("order_id", ""))
    # чужой заказ повторить нельзя: номера своих заказов лежат в подписанной cookie
    if order_id is None or order_id not in read_orders(request):
        raise HTTPException(status_code=404)
    data = read_cart(request)
    items = data["items"]
    async with request.app.state.session_maker() as session:
        order = await session.get(Order, order_id, options=[selectinload(Order.items)])
        for item in order.items if order else []:
            product = (
                await get_product(session, product_id=item.product_id) if item.product_id else None
            )
            if product is None:
                continue  # товара больше нет в меню
            try:
                if item.design_id:
                    # цену 3D-торта корзина пересчитает сама при загрузке
                    text = item.inscription or ""
                    items = cart.add_design(items, product, item.design_id, 0, text, "")
                else:
                    variant = item.variant_id
                    items = cart.add(items, product, item.quantity, item.inscription, variant)
            except orders.InputError:
                continue  # корзина полна: остальное клиент добавит сам
    response = _redirect("/cart")
    write_cart(response, {**data, "items": items})
    return response


@router.get("/order/done")
async def done(request: Request):
    order_id = read_cart(request).get("done")
    if not order_id:
        return _redirect("/cart")
    return render(request, "done.html", order_id=order_id)
