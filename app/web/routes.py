import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import or_, select
from sqlalchemy.orm import selectinload

from app import business
from app.admin.images import webp_path
from app.config import get_settings
from app.db.models import Banner, CakeDesign, Order, OrderStatus, Review
from app.services import cakes
from app.services.cart import active_branches
from app.services.cart import count as cart_count
from app.services.menu import get_categories, get_menu, get_product, sales
from app.services.orders import amount_text, now, site_settings
from app.web.cookie import read_cart, read_orders

PER_PAGE = 12

# что видит клиент в «Shaxsiy kabinet»
STATUS_TEXT = {
    OrderStatus.NEW: "Yuborildi",
    OrderStatus.ACCEPTED: "Qabul qilindi",
    OrderStatus.REJECTED: "Rad etildi",
    OrderStatus.PREPARING: "Tayyorlanmoqda",
    OrderStatus.READY: "Tayyor",
    OrderStatus.DELIVERING: "Yo‘lda",
    OrderStatus.DONE: "Yetkazildi",
}


async def load_nav(request: Request) -> None:
    """Категории для шапки и мобильного меню на каждой странице магазина."""
    async with request.app.state.session_maker() as session:
        request.state.nav = await get_categories(session)
        # оформление сайта выбирает владелец в админке (Sayt sozlamalari)
        request.state.theme = (await site_settings(session)).theme


router = APIRouter(default_response_class=HTMLResponse, dependencies=[Depends(load_nav)])
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.globals["cafe"] = business
STATIC = Path(__file__).parent / "static"
# после обновления сайта браузер не должен брать старые стили и скрипты из кеша
templates.env.globals["asset"] = lambda name: (
    f"/static/{name}?v={int((STATIC / name).stat().st_mtime)}"
)
templates.env.globals["unit_label"] = business.unit_label
# «Bugun tugadi»: отметка действует только в свой день по Ташкенту
templates.env.globals["sold_out"] = lambda product: (
    product.sold_out_on is not None and product.sold_out_on == now().date()
)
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
    context.setdefault("nav", getattr(request.state, "nav", []))
    context.setdefault("theme", getattr(request.state, "theme", ""))
    return templates.TemplateResponse(request, name, context, status_code=status_code)


def product_response(request: Request, product, error: str = "", status_code: int = 200):
    return render(request, "product.html", status_code, product=product, error=error)


async def _menu(request: Request):
    async with request.app.state.session_maker() as session:
        return await get_menu(session)


def _products(menu) -> list:
    return [product for _, items in menu for product in items]


def _number(text: str) -> int | None:
    return int(text) if text.isascii() and text.isdigit() and len(text) <= 9 else None


@router.api_route("/", methods=["GET", "HEAD"])
async def index(request: Request):
    products = _products(await _menu(request))
    hits = [product for product in products if product.is_hit]
    newest = sorted(products, key=lambda product: product.id, reverse=True)[:8]
    async with request.app.state.session_maker() as session:
        reviews = await session.scalars(
            select(Review).where(Review.is_active).order_by(Review.sort_order, Review.id).limit(9)
        )
        reviews = list(reviews)
        today = now().date()
        banners = await session.scalars(
            select(Banner)
            .where(
                Banner.is_active,
                or_(Banner.starts_on.is_(None), Banner.starts_on <= today),
                or_(Banner.ends_on.is_(None), Banner.ends_on >= today),
            )
            .order_by(Banner.sort_order, Banner.id)
            .limit(6)
        )
        banners = list(banners)
    return render(
        request, "index.html", hits=hits, featured=newest, reviews=reviews, banners=banners
    )


@router.get("/menu")
async def menu_page(request: Request, q: str = "", occasion: str = ""):
    menu = await _menu(request)
    q = q.strip()[:50]
    occasion = occasion if occasion in business.OCCASIONS else ""
    if q or occasion:
        needle = q.casefold()
        found = (
            (
                category,
                [
                    item
                    for item in items
                    if needle in item.name.casefold()
                    and (not occasion or occasion in item.occasions)
                ],
            )
            for category, items in menu
        )
        menu = [(category, items) for category, items in found if items]
    return render(request, "menu.html", menu=menu, q=q, occasion=occasion)


@router.get("/category/{slug}")
async def category_page(
    request: Request,
    slug: str,
    sort: str = "",
    low: str = "",
    high: str = "",
    page: str = "1",
):
    async with request.app.state.session_maker() as session:
        categories = await get_categories(session)
        menu = await get_menu(session)
        sold = await sales(session) if sort == "popular" else {}
    category = next((item for item, _ in categories if item.slug == slug), None)
    if category is None:
        raise HTTPException(status_code=404)
    # shortcut: фильтры и страницы считаются в Python; в SQL, когда товаров станут сотни
    products = next((items for item, items in menu if item.id == category.id), [])
    low_price, high_price = _number(low), _number(high)
    if low_price is not None:
        products = [item for item in products if item.price >= low_price]
    if high_price is not None:
        products = [item for item in products if item.price <= high_price]
    order = {
        "cheap": lambda item: item.price,
        "expensive": lambda item: -item.price,
        "popular": lambda item: (-sold.get(item.id, 0), not item.is_hit),
    }.get(sort)
    if order:
        products = sorted(products, key=order)
    pages = max(1, -(-len(products) // PER_PAGE))
    current = min(max(_number(page) or 1, 1), pages)
    return render(
        request,
        "category.html",
        category=category,
        products=products[(current - 1) * PER_PAGE : current * PER_PAGE],
        popular=[item for item in _products(menu) if item.is_hit][:4],
        sort=sort if order else "",
        low=low_price,
        high=high_price,
        page=current,
        pages=pages,
    )


@router.get("/product/{slug}")
async def product_page(request: Request, slug: str):
    async with request.app.state.session_maker() as session:
        product = await get_product(session, slug=slug)
    if product is None:
        raise HTTPException(status_code=404)
    return product_response(request, product)


@router.get("/catalog/cakes/{product_id}/customize")
async def customize(request: Request, product_id: str, design: str = "", line: str = ""):
    number = _number(product_id)
    async with request.app.state.session_maker() as session:
        product = await get_product(session, product_id=number) if number else None
        # торт от прочих товаров отличает возможность сделать на нём надпись
        if product is None or not product.allows_inscription:
            raise HTTPException(status_code=404)
        options = await cakes.load_options(session)
        saved = None
        try:
            saved = await session.get(CakeDesign, uuid.UUID(design)) if design else None
        except ValueError:
            pass
        templates_found = await session.scalars(
            select(CakeDesign)
            .where(CakeDesign.product_id == product.id, CakeDesign.name.is_not(None))
            .order_by(CakeDesign.name)
        )
        catalog = {
            "options": [
                {"kind": option.kind, "key": option.key, "name": option.name}
                for option in options.values()
            ],
            "design": saved.data if saved and saved.product_id == product.id else None,
            "templates": [{"name": item.name, "data": item.data} for item in templates_found],
            "line": line[:12],
        }
    fonts = [key for kind, key in options if kind == "font"]
    return render(request, "customize.html", product=product, catalog=catalog, fonts=fonts)


@router.get("/favorites")
async def favorites(request: Request):
    # отмеченное хранится в браузере: сервер отдаёт все карточки, скрипт прячет лишние
    return render(request, "favorites.html", products=_products(await _menu(request)))


@router.get("/account")
async def account(request: Request):
    numbers = read_orders(request)
    orders = []
    if numbers:
        async with request.app.state.session_maker() as session:
            result = await session.scalars(
                select(Order)
                .options(selectinload(Order.items))
                .where(Order.id.in_(numbers))
                .order_by(Order.id.desc())
            )
            orders = list(result)
    return render(request, "account.html", orders=orders, labels=STATUS_TEXT)


@router.get("/about")
async def about(request: Request):
    return render(request, "about.html")


@router.get("/delivery")
async def delivery_page(request: Request):
    return render(request, "delivery.html")


@router.get("/payments")
async def payments(request: Request):
    return render(request, "payments.html")


@router.get("/aksiya")
async def promo(request: Request):
    return render(request, "aksiya.html")


@router.get("/aksiya/yangi-yil")
async def new_year(request: Request):
    return render(request, "aksiya_yangi_yil.html")


@router.get("/contacts")
async def contacts(request: Request):
    async with request.app.state.session_maker() as session:
        branches = await active_branches(session)
    return render(request, "contacts.html", branches=branches)
