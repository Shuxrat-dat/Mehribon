"""Список категорий и карточка товара. Листание редактирует то же сообщение."""

import contextlib
import logging
from pathlib import Path

from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import FSInputFile, InlineKeyboardMarkup, InputMediaPhoto, Message
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import business
from app.bot import ui
from app.business import money
from app.db.models import Product
from app.services.menu import get_menu

logger = logging.getLogger(__name__)


async def _delete(message: Message) -> None:
    # Telegram не даёт удалить старое сообщение: тогда оно просто остаётся в чате
    with contextlib.suppress(TelegramAPIError):
        await message.delete()


def _not_modified(error: TelegramAPIError) -> bool:
    return isinstance(error, TelegramBadRequest) and "message is not modified" in error.message


async def _put_text(
    message: Message, text: str, keyboard: InlineKeyboardMarkup | None, replace: bool
) -> None:
    if replace and isinstance(message, Message) and not message.photo:
        try:
            await message.edit_text(text, reply_markup=keyboard)
        except TelegramBadRequest as error:
            if not _not_modified(error):
                raise
        return
    await message.answer(text, reply_markup=keyboard)
    if replace:
        await _delete(message)


async def _put_photo(
    message: Message,
    photo: str | FSInputFile,
    caption: str,
    keyboard: InlineKeyboardMarkup,
    replace: bool,
) -> Message | bool:
    # фото можно подменить только в сообщении с фото: текст в фото Telegram не превращает
    if replace and isinstance(message, Message) and message.photo:
        media = InputMediaPhoto(media=photo, caption=caption)
        return await message.edit_media(media, reply_markup=keyboard)
    sent = await message.answer_photo(photo, caption=caption, reply_markup=keyboard)
    if replace:
        await _delete(message)
    return sent


async def show_categories(
    message: Message, session_maker: async_sessionmaker, replace: bool = False
) -> None:
    async with session_maker() as session:
        menu = await get_menu(session)
    if not menu:
        await _put_text(message, ui.EMPTY_MENU, None, replace)
        return
    rows = [[(category.name, f"c:{category.id}")] for category, _ in menu]
    await _put_text(message, ui.CHOOSE_CATEGORY, ui.inline(rows), replace)


async def show_category(
    message: Message, category_id: int, session_maker: async_sessionmaker, media_dir: Path
) -> None:
    async with session_maker() as session:
        menu = await get_menu(session)
    for category, products in menu:
        if category.id == category_id and products:
            await _show_card(message, products, 0, session_maker, media_dir, replace=True)
            return
    await show_categories(message, session_maker, replace=True)


async def show_product(
    message: Message,
    product_id: int,
    session_maker: async_sessionmaker,
    media_dir: Path,
    replace: bool = False,
) -> None:
    async with session_maker() as session:
        menu = await get_menu(session)
    for _, products in menu:
        for index, product in enumerate(products):
            if product.id == product_id:
                await _show_card(message, products, index, session_maker, media_dir, replace)
                return
    await message.answer(ui.GONE)
    await show_categories(message, session_maker)


def _keyboard(products: list[Product], index: int) -> InlineKeyboardMarkup:
    total = len(products)
    rows = []
    if total > 1:
        rows.append(
            [
                ("◀️", f"p:{products[(index - 1) % total].id}"),
                (f"{index + 1}/{total}", "noop"),
                ("▶️", f"p:{products[(index + 1) % total].id}"),
            ]
        )
    rows.append([("🛒 Savatga qo‘shish", f"b:{products[index].id}")])
    rows.append([(ui.BACK, "m")])
    return ui.inline(rows)


async def _show_card(
    message: Message,
    products: list[Product],
    index: int,
    session_maker: async_sessionmaker,
    media_dir: Path,
    replace: bool,
) -> None:
    product = products[index]
    caption = f"{product.name}\n{money(product.price)} / {business.unit_label(product.unit)}"
    if product.variants:
        unit = business.unit_label(product.unit)
        caption = f"{product.name}\n" + "\n".join(
            f"• {variant.name}: {money(variant.price)} / {unit}" for variant in product.variants
        )
    if product.description:
        caption += f"\n\n{product.description[:700]}"
    if product.ingredients:
        caption += f"\n\nTarkibi: {product.ingredients[:200]}"
    if product.allergens:
        names = ", ".join(business.ALLERGENS.get(key, key) for key in product.allergens)
        caption += f"\n⚠️ Allergenlar: {names}"
    keyboard = _keyboard(products, index)

    sources: list[str | FSInputFile] = []
    if product.image_path:
        if product.telegram_file_id:
            sources.append(product.telegram_file_id)
        path = media_dir / product.image_path
        if path.is_file():
            sources.append(FSInputFile(path))
    if not sources:
        logger.warning("Товар %s: фото нет, показана текстовая карточка", product.id)

    for source in sources:
        try:
            sent = await _put_photo(message, source, caption, keyboard, replace)
        except TelegramAPIError as error:
            if _not_modified(error):
                return
            logger.warning("Товар %s: фото не отправлено: %s", product.id, type(error).__name__)
            continue
        if isinstance(source, FSInputFile) and isinstance(sent, Message) and sent.photo:
            await _remember(session_maker, product, sent.photo[-1].file_id)
        return
    await _put_text(message, caption, keyboard, replace)


async def _remember(session_maker: async_sessionmaker, product: Product, file_id: str) -> None:
    async with session_maker() as session:
        # если фото успели заменить в админке, старый file_id не записываем
        await session.execute(
            update(Product)
            .where(Product.id == product.id, Product.image_path == product.image_path)
            .values(telegram_file_id=file_id)
        )
        await session.commit()
