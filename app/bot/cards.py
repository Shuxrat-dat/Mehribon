"""Список категорий и карточка товара. Листание редактирует то же сообщение."""

import contextlib
import logging
from pathlib import Path

from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import FSInputFile, InlineKeyboardMarkup, InputMediaPhoto, Message
from aiogram.utils.formatting import Bold, Italic, Text
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import business
from app.bot import ui
from app.business import money
from app.db.models import Product
from app.services.menu import get_menu
from app.services.orders import now

logger = logging.getLogger(__name__)


async def _delete(message: Message) -> None:
    # Telegram не даёт удалить старое сообщение: тогда оно просто остаётся в чате
    with contextlib.suppress(TelegramAPIError):
        await message.delete()


def _not_modified(error: TelegramAPIError) -> bool:
    return isinstance(error, TelegramBadRequest) and "message is not modified" in error.message


def _text(content: Text | str) -> dict:
    return content.as_kwargs() if isinstance(content, Text) else {"text": content}


def _caption(content: Text) -> dict:
    return content.as_kwargs(text_key="caption", entities_key="caption_entities")


async def _put_text(
    message: Message, text: Text | str, keyboard: InlineKeyboardMarkup | None, replace: bool
) -> None:
    if replace and isinstance(message, Message) and not message.photo:
        try:
            await message.edit_text(**_text(text), reply_markup=keyboard)
        except TelegramBadRequest as error:
            if not _not_modified(error):
                raise
        return
    await message.answer(**_text(text), reply_markup=keyboard)
    if replace:
        await _delete(message)


async def _put_photo(
    message: Message,
    photo: str | FSInputFile,
    caption: Text,
    keyboard: InlineKeyboardMarkup | None,
    replace: bool,
) -> Message | bool:
    # фото можно подменить только в сообщении с фото: текст в фото Telegram не превращает
    if replace and isinstance(message, Message) and message.photo:
        media = InputMediaPhoto(media=photo, **_caption(caption))
        return await message.edit_media(media, reply_markup=keyboard)
    sent = await message.answer_photo(photo, **_caption(caption), reply_markup=keyboard)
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
    buttons = [
        (f"{ui.category_icon(category.name)} {category.name} · {len(products)}", f"c:{category.id}")
        for category, products in menu
    ]
    # по две в ряд: на телефоне меню целиком видно без прокрутки
    rows = [buttons[start : start + 2] for start in range(0, len(buttons), 2)]
    await _put_text(message, ui.CHOOSE_CATEGORY, ui.inline(rows), replace)


async def send_welcome(
    message: Message, session_maker: async_sessionmaker, media_dir: Path
) -> None:
    """Приветствие с фото первого хита: картинку выбирает владелец в админке."""
    async with session_maker() as session:
        menu = await get_menu(session)
    hits = [p for _, products in menu for p in products if p.is_hit and p.image_path]
    path = media_dir / hits[0].image_path if hits else None
    if path and path.is_file():
        photo = hits[0].telegram_file_id or FSInputFile(path)
        with contextlib.suppress(TelegramAPIError):
            await message.answer_photo(photo, **_caption(ui.WELCOME), reply_markup=ui.reply_menu())
            return
    await message.answer(**ui.WELCOME.as_kwargs(), reply_markup=ui.reply_menu())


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
    product = products[index]
    if product.sold_out_on == now().date():
        rows.append([("⏳ Bugun tugadi · ertaga bo‘ladi", "noop")])
    elif product.variants:
        rows.append([(f"🛒 Tanlash ({len(product.variants)} xil)", f"b:{product.id}", ui.GREEN)])
    else:
        rows.append([("🛒 Savatga qo‘shish", f"b:{product.id}", ui.GREEN)])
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
    caption = card_text(product)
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


def card_text(product: Product) -> Text:
    unit = business.unit_label(product.unit)
    parts: list = [Bold(product.name)]
    if product.is_hit:
        parts.append("  🔥 Xit")
    if product.variants:
        for variant in product.variants:
            parts += ["\n• ", variant.name, ": ", Bold(money(variant.price)), f" / {unit}"]
    else:
        parts += ["\n\n💰 ", Bold(money(product.price)), f" / {unit}"]
    if product.description:
        parts += ["\n\n", product.description[:600]]
    if product.ingredients:
        parts += ["\n\n", Bold("Tarkibi: "), product.ingredients[:200]]
    if product.allergens:
        names = ", ".join(business.ALLERGENS.get(key, key) for key in product.allergens)
        parts += ["\n⚠️ Allergenlar: ", names]
    if product.allows_inscription:
        parts += ["\n\n", Italic("✍️ Tortga yozuv yozdirish mumkin")]
    return Text(*parts)


async def _remember(session_maker: async_sessionmaker, product: Product, file_id: str) -> None:
    async with session_maker() as session:
        # если фото успели заменить в админке, старый file_id не записываем
        await session.execute(
            update(Product)
            .where(Product.id == product.id, Product.image_path == product.image_path)
            .values(telegram_file_id=file_id)
        )
        await session.commit()
