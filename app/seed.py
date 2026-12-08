"""Тестовое меню и демо-фото: python -m app.seed

Меню добавляется только в пустую базу. Фото получают только DEMO-товары без фото.
Существующие названия, цены и фото не меняются.
"""

import asyncio
from pathlib import Path

from sqlalchemy import func, select

from app.admin.images import save_product_image
from app.config import get_settings
from app.db.base import make_engine, make_session_maker
from app.db.models import Branch, Category, Product, Unit

MENU = {
    "DEMO Tortlar": [("DEMO Tort 1", 120_000, Unit.KG), ("DEMO Tort 2", 150_000, Unit.KG)],
    "DEMO Pirojniylar": [
        ("DEMO Pirojniy 1", 18_000, Unit.PIECE),
        ("DEMO Pirojniy 2", 22_000, Unit.PIECE),
    ],
    "DEMO Ichimliklar": [("DEMO Ichimlik 1", 15_000, Unit.PIECE)],
}

PHOTOS_DIR = Path(__file__).resolve().parent.parent / "assets" / "photos"
PHOTOS = {
    "DEMO Tort 1": "tort-1.jpg",
    "DEMO Tort 2": "tort-2.jpg",
    "DEMO Pirojniy 1": "pirojniy-1.jpg",
    "DEMO Pirojniy 2": "pirojniy-2.jpg",
    "DEMO Ichimlik 1": "ichimlik-1.jpg",
}
HITS = {"DEMO Tort 1", "DEMO Tort 2", "DEMO Pirojniy 1", "DEMO Ichimlik 1"}


async def add_demo_photos(session, media_dir: Path) -> int:
    products = list(await session.scalars(select(Product).where(Product.name.in_(PHOTOS))))
    # хиты отмечаются один раз: выбор, сделанный в админке, не трогаем
    mark_hits = not await session.scalar(select(Product.id).where(Product.is_hit).limit(1))
    added = 0
    for product in products:
        if mark_hits and product.name in HITS:
            product.is_hit = True
        if product.image_path is None:
            data = (PHOTOS_DIR / PHOTOS[product.name]).read_bytes()
            product.image_path = save_product_image(data, media_dir)
            added += 1
    await session.commit()
    return added


async def add_demo_branch(session) -> bool:
    """Второй филиал для показа выбора. Только пока в базе один настоящий."""
    if await session.scalar(select(func.count()).select_from(Branch)) != 1:
        return False
    session.add(
        Branch(name="DEMO filial", address="DEMO manzil", phone="+998000000000", sort_order=1)
    )
    await session.commit()
    return True


async def main() -> None:
    engine = make_engine()
    async with make_session_maker(engine)() as session:
        if await session.scalar(select(Category.id).limit(1)):
            print("Меню не пустое, ничего не меняю")
        else:
            for order, (category_name, products) in enumerate(MENU.items()):
                session.add(
                    Category(
                        name=category_name,
                        sort_order=order,
                        products=[
                            Product(
                                name=name,
                                price=price,
                                unit=unit,
                                description="DEMO tavsif.",
                                allows_inscription=unit == Unit.KG,
                            )
                            for name, price, unit in products
                        ],
                    )
                )
            await session.commit()
            print("DEMO меню добавлено")
        added = await add_demo_photos(session, get_settings().media_dir)
        print(f"Добавлено демо-фото: {added}")
        if await add_demo_branch(session):
            print("Добавлен DEMO-филиал")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
