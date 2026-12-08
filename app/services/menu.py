"""Что видит клиент: только активные товары активных категорий."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager

from app.db.models import Category, Product


def _visible_products():
    return (
        select(Product)
        .join(Product.category)
        .options(contains_eager(Product.category))
        .where(Product.is_active, Category.is_active)
        .order_by(Category.sort_order, Category.id, Product.sort_order, Product.id)
    )


async def get_menu(session: AsyncSession) -> list[tuple[Category, list[Product]]]:
    """Категории с товарами по порядку. Пустые категории не показываются."""
    menu: dict[int, tuple[Category, list[Product]]] = {}
    for product in await session.scalars(_visible_products()):
        menu.setdefault(product.category_id, (product.category, []))[1].append(product)
    return list(menu.values())


async def get_product(
    session: AsyncSession, *, slug: str | None = None, product_id: int | None = None
) -> Product | None:
    condition = Product.slug == slug if slug is not None else Product.id == product_id
    return await session.scalar(_visible_products().where(condition))
