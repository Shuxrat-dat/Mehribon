"""Корзина: общая для сайта и бота.

Строка корзины это словарь, чтобы он помещался и в cookie, и в состояние бота:
n — номер строки, id — товар, q — штуки или граммы, p — цена, которую видел клиент,
t — надпись.
"""

import secrets
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app import business
from app.db.models import Branch, Product, Unit
from app.services.menu import get_product
from app.services.orders import InputError, check_quantity, line_total


@dataclass
class Line:
    number: str
    product: Product
    quantity: int
    inscription: str | None

    @property
    def total(self) -> int:
        return line_total(self.product.price, self.quantity, self.product.unit)


def add(items: list[dict], product: Product, quantity: int, inscription: str | None) -> list[dict]:
    """Возвращает новую корзину. Одинаковый товар с той же надписью складывается."""
    inscription = inscription if product.allows_inscription else None
    result = [dict(item) for item in items]
    for item in result:
        if item["id"] == product.id and item.get("t") == inscription:
            item["q"] = check_quantity(item["q"] + quantity, product.unit)
            item["p"] = product.price
            return result
    if len(result) >= business.MAX_CART_LINES:
        raise InputError(f"Savatda ko‘pi bilan {business.MAX_CART_LINES} xil mahsulot bo‘ladi")
    line = {
        "n": secrets.token_hex(3),
        "id": product.id,
        "q": check_quantity(quantity, product.unit),
        "p": product.price,
    }
    if inscription:
        line["t"] = inscription
    return [*result, line]


def count(items: list[dict]) -> int:
    """Число на значке корзины: порции, а торт на вес считается за один."""
    # q это штуки (не больше MAX_PIECES) или граммы (не меньше MIN_GRAMS)
    return sum(1 if item["q"] >= business.MIN_GRAMS else item["q"] for item in items)


def change(items: list[dict], lines: list[Line], number: str, step: int) -> list[dict]:
    """Кнопки «+» и «−». За пределы разрешённого количества не выходит."""
    units = {line.number: line.product.unit for line in lines}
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
    for item in items:
        product = await get_product(session, product_id=item["id"])
        if product is None:
            continue
        kept.append({**item, "p": product.price})
        lines.append(Line(item["n"], product, item["q"], item.get("t")))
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
    return [line.product.name for line in lines if line.product.id in stopped]
