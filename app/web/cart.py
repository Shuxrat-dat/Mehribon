"""Корзина и оформление заказа на сайте. Без JavaScript: обычные формы."""

import uuid
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from app import business
from app.db.models import DeliveryType
from app.services import cart, delivery, orders
from app.services.menu import get_product
from app.web.cookie import read_cart, read_orders, write_cart, write_orders
from app.web.routes import load_nav, product_response, render

router = APIRouter(default_response_class=HTMLResponse, dependencies=[Depends(load_nav)])

FIELDS = (
    *("branch_id", "day", "time", "delivery_type", "address", "lat", "lon", "name", "phone"),
    "comment",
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
        min_day=orders.available_dates(orders.now(), count=1)[0],
        max_day=today + timedelta(days=business.MAX_DAYS_AHEAD),
        count=cart.count(items),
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
    product_id = form.get("product_id", "")
    if not product_id.isascii() or not product_id.isdigit() or len(product_id) > 9:
        raise HTTPException(status_code=404)
    async with request.app.state.session_maker() as session:
        product = await get_product(session, product_id=int(product_id))
    if product is None:
        raise HTTPException(status_code=404)

    data = read_cart(request)
    try:
        quantity = orders.parse_quantity(form.get("quantity", ""), product.unit)
        text = form.get("inscription", "").strip()
        inscription = orders.clean_text(text, 1, business.MAX_INSCRIPTION) if text else None
        items = cart.add(data["items"], product, quantity, inscription)
    except orders.InputError as error:
        return product_response(request, product, str(error), status_code=400)
    # скрипту карточек нужно только новое число; без JavaScript открывается корзина
    if request.headers.get("accept") == "application/json":
        response = JSONResponse({"count": cart.count(items)})
    else:
        response = _redirect("/cart")
    write_cart(response, {"items": items})
    return response


@router.post("/cart/remove")
async def remove(request: Request):
    form = await _form(request)
    data = read_cart(request)
    response = _redirect("/cart")
    write_cart(response, {**data, "items": cart.remove(data["items"], form.get("number", ""))})
    return response


@router.get("/cart/drawer")
async def drawer(request: Request):
    data = read_cart(request)
    async with request.app.state.session_maker() as session:
        items, lines = await cart.load(session, data["items"])
    total = sum(line.total for line in lines)
    response = render(request, "_cart_lines.html", lines=lines, total=total, in_drawer=True)
    # число на значке берётся из этого же ответа
    response.headers["X-Cart-Count"] = str(cart.count(items))
    write_cart(response, {**data, "items": items})
    return response


@router.post("/cart/quantity")
async def quantity(request: Request):
    form = await _form(request)
    data = read_cart(request)
    step = {"1": 1, "-1": -1}.get(form.get("delta", ""), 0)
    async with request.app.state.session_maker() as session:
        _, lines = await cart.load(session, data["items"])
    items = cart.change(data["items"], lines, form.get("number", ""), step)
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
            order, _ = await orders.create_order(session, draft, current)
    except orders.InputError as error:
        return await _cart_page(request, values, str(error), 400)
    except orders.PriceChanged:
        return await _cart_page(request, values, "Narx o‘zgardi. Qaytadan tekshiring.", 409)
    except orders.ProductGone as gone:
        message = f"{gone.name or 'Mahsulot'} hozir mavjud emas. Savatni tekshiring."
        return await _cart_page(request, values, message, 409)

    response = _redirect("/order/done")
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
    return orders.Draft(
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


@router.get("/order/done")
async def done(request: Request):
    order_id = read_cart(request).get("done")
    if not order_id:
        return _redirect("/cart")
    return render(request, "done.html", order_id=order_id)
