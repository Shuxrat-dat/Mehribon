from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app import business
from app.admin.images import webp_path
from app.config import get_settings
from app.services.cart import active_branches
from app.services.cart import count as cart_count
from app.services.menu import get_menu, get_product
from app.services.orders import amount_text
from app.web.cookie import read_cart

router = APIRouter(default_response_class=HTMLResponse)
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.globals["cafe"] = business
templates.env.globals["unit_label"] = business.unit_label
templates.env.filters["money"] = business.money
templates.env.filters["webp"] = webp_path
templates.env.filters["local"] = lambda value, fmt="%d.%m %H:%M": (
    value.astimezone(business.TASHKENT).strftime(fmt) if value else ""
)


def order_url(product) -> str | None:
    username = get_settings().bot_username
    return f"https://t.me/{username}?start=p_{product.id}" if username else None


templates.env.globals["order_url"] = order_url


templates.env.globals["amount"] = amount_text


def render(request: Request, name: str, status_code: int = 200, **context):
    context.setdefault("count", cart_count(read_cart(request)["items"]))
    return templates.TemplateResponse(request, name, context, status_code=status_code)


def product_response(request: Request, product, error: str = "", status_code: int = 200):
    return render(request, "product.html", status_code, product=product, error=error)


async def _menu(request: Request):
    async with request.app.state.session_maker() as session:
        return await get_menu(session)


@router.api_route("/", methods=["GET", "HEAD"])
async def index(request: Request):
    menu = await _menu(request)
    products = [product for _, items in menu for product in items]
    hits = [product for product in products if product.is_hit]
    covers = [
        (category, next((item for item in items if item.image_path), None))
        for category, items in menu
    ]
    newest = sorted(products, key=lambda product: product.id, reverse=True)[:6]
    return render(request, "index.html", hits=hits, featured=newest, covers=covers)


@router.get("/menu")
async def menu_page(request: Request, q: str = ""):
    menu = await _menu(request)
    q = q.strip()[:50]
    if q:
        needle = q.casefold()
        found = (
            (category, [item for item in items if needle in item.name.casefold()])
            for category, items in menu
        )
        menu = [(category, items) for category, items in found if items]
    return render(request, "menu.html", menu=menu, q=q)


@router.get("/product/{slug}")
async def product_page(request: Request, slug: str):
    async with request.app.state.session_maker() as session:
        product = await get_product(session, slug=slug)
    if product is None:
        raise HTTPException(status_code=404)
    return product_response(request, product)


@router.get("/contacts")
async def contacts(request: Request):
    async with request.app.state.session_maker() as session:
        branches = await active_branches(session)
    return render(request, "contacts.html", branches=branches)
