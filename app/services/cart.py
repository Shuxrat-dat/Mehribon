"""Корзина: общая для сайта и бота.

Строка корзины это словарь, чтобы он помещался и в cookie, и в состояние бота:
n — номер строки, id — товар, q — штуки или граммы, p — цена, которую видел клиент,
t — надпись, d — дизайн торта из 3D-конструктора (такой торт считается штуками),
v — вариант товара (размер или начинка со своей ценой).
"""

import secrets
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app import business
from app.db.models import Branch, CakeDesign, Product, ProductVariant, Unit
from app.services import cakes
from app.services.menu import get_product
from app.services.orders import InputError, check_in_stock, check_quantity, line_total, now

# описание каждого дизайна длинное, а всё уходит одним сообщением Telegram
MAX_CART_DESIGNS = 5


@dataclass
class Line:
    number: str
    product: Product
    quantity: int
    inscription: str | None
    design: CakeDesign | None = None
    design_price: int = 0
    variant: ProductVariant | None = None

    @property
    def name(self) -> str:
        if self.variant:
            return f"{self.product.name} ({self.variant.name})"
        return f"{self.product.name} (3D)" if self.design else self.product.name

    @property
    def unit(self) -> str:
        return Unit.PIECE if self.design else self.product.unit

    @property
    def price(self) -> int:
        if self.design:
            return self.design_price
        return self.variant.price if self.variant else self.product.price

    @property
    def total(self) -> int:
        return line_total(self.price, self.quantity, self.unit)


def add_design(
    items: list[dict], product: Product, design_id: uuid.UUID, price: int, text: str, replace: str
) -> list[dict]:
    """Новая строка с дизайном; replace — номер строки, которую клиент переделал."""
    check_in_stock(product, now())
    result = [item for item in items if not (item["n"] == replace and "d" in item)]
    if len(result) >= business.MAX_CART_LINES:
        raise InputError(f"Savatda ko‘pi bilan {business.MAX_CART_LINES} xil mahsulot bo‘ladi")
    if sum("d" in item for item in result) >= MAX_CART_DESIGNS:
        raise InputError(f"Savatda ko‘pi bilan {MAX_CART_DESIGNS} ta dizayn torti bo‘ladi")
    line = {"n": secrets.token_hex(3), "id": product.id, "q": 1, "p": price, "d": str(design_id)}
    if text:
        line["t"] = text
    return [*result, line]


def find_variant(product: Product, variant_id: int | None) -> ProductVariant | None:
    return next((variant for variant in product.variants if variant.id == variant_id), None)


def add(
    items: list[dict],
    product: Product,
    quantity: int,
    inscription: str | None,
    variant_id: int | None = None,
) -> list[dict]:
    """Возвращает новую корзину. Одинаковый товар с той же надписью складывается."""
    check_in_stock(product, now())
    variant = find_variant(product, variant_id)
    if product.variants and variant is None:
        raise InputError("Variantni tanlang")
    price = variant.price if variant else product.price
    inscription = inscription if product.allows_inscription else None
    result = [dict(item) for item in items]
    for item in result:
        same = item["id"] == product.id and item.get("v") == (variant and variant.id)
        if same and item.get("t") == inscription and "d" not in item:
            item["q"] = check_quantity(item["q"] + quantity, product.unit)
            item["p"] = price
            return result
    if len(result) >= business.MAX_CART_LINES:
        raise InputError(f"Savatda ko‘pi bilan {business.MAX_CART_LINES} xil mahsulot bo‘ladi")
    line = {
        "n": secrets.token_hex(3),
        "id": product.id,
        "q": check_quantity(quantity, product.unit),
        "p": price,
    }
    if variant:
        line["v"] = variant.id
    if inscription:
        line["t"] = inscription
    return [*result, line]


def count(items: list[dict]) -> int:
    """Число на значке корзины: порции, а торт на вес считается за один."""
    # q это штуки (не больше MAX_PIECES) или граммы (не меньше MIN_GRAMS)
    return sum(1 if item["q"] >= business.MIN_GRAMS else item["q"] for item in items)


def change(items: list[dict], lines: list[Line], number: str, step: int) -> list[dict]:
    """Кнопки «+» и «−». За пределы разрешённого количества не выходит."""
    units = {line.number: line.unit for line in lines}
    result = [dict(item) for item in items]
    for item in result:
        if item["n"] != number or number not in units:
            continue
        size = business.STEP_GRAMS if units[number] == Unit.KG else 1
        try:
            item["q"] = check_quantity(item["q"] + step * size, units[number])
        except InputError:
            pass
    return result


def remove(items: list[dict], number: str) -> list[dict]:
    return [item for item in items if item["n"] != number]


async def load(session: AsyncSession, items: list[dict]) -> tuple[list[dict], list[Line]]:
    """Убирает исчезнувшие товары и берёт актуальные цены."""
    kept: list[dict] = []
    lines: list[Line] = []
    options = await cakes.load_options(session) if any("d" in item for item in items) else {}
    for item in items:
        product = await get_product(session, product_id=item["id"])
        if product is None:
            continue
        line = Line(item["n"], product, item["q"], item.get("t"))
        if "d" in item:
            line.design = await session.get(CakeDesign, uuid.UUID(item["d"]))
            if line.design is None:
                continue
            try:
                design = cakes.clean(line.design.data, options)
            except InputError:
                continue  # какой-то элемент больше не делают: такой торт из корзины уходит
            line.design_price = sum(amount for _, amount in cakes.quote(design, product, options))
        elif "v" in item or product.variants:
            line.variant = find_variant(product, item.get("v"))
            if line.variant is None:
                continue  # такого варианта больше нет: строка уходит, цену клиент увидит заново
        kept.append({**item, "p": line.price})
        lines.append(line)
    return kept, lines


async def active_branches(session: AsyncSession) -> list[Branch]:
    result = await session.scalars(
        select(Branch)
        .options(selectinload(Branch.stopped))
        .where(Branch.is_active)
        .order_by(Branch.sort_order, Branch.id)
        .execution_options(populate_existing=True)
    )
    return list(result)


def stopped_names(branch: Branch, lines: list[Line]) -> list[str]:
    stopped = {product.id for product in branch.stopped}
    return [line.name for line in lines if line.product.id in stopped]
