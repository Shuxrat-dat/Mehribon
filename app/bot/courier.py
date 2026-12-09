"""Курьер в личном чате с ботом и общие уведомления о смене статуса."""

import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import selectinload

from app.bot import ui
from app.db.models import Courier, Order, OrderStatus
from app.services import push, status

logger = logging.getLogger(__name__)

router = Router(name="courier")


# --- уведомления ---


async def tell_client(bot: Bot, order: Order) -> str:
    """Возвращает приписку для группы, если клиенту нужно позвонить."""
    if order.tg_user_id is None:
        return f"\n📞 Заказ с сайта, сообщите клиенту по телефону: {order.phone}"
    try:
        await bot.send_message(order.tg_user_id, ui.client_status(order))
    except TelegramAPIError as error:
        logger.error("Клиент заказа %s не уведомлён: %s", order.id, type(error).__name__)
        return f"\n⚠️ Клиенту не доставлено, позвоните: {order.phone}"
    return ""


async def refresh_group(bot: Bot, group_id: int, order: Order, note: str = "") -> None:
    """Переписывает сообщение о заказе в группе: текущий статус и следующие кнопки."""
    if order.admin_message_id is None:
        return
    try:
        await bot.edit_message_text(
            ui.group_text(order) + note,
            chat_id=group_id,
            message_id=order.admin_message_id,
            reply_markup=ui.admin_keyboard(order),
        )
    except TelegramAPIError as error:
        logger.error("Сообщение о заказе %s не обновлено: %s", order.id, type(error).__name__)


async def offer(bot: Bot, session_maker: async_sessionmaker, order: Order) -> None:
    """Сообщает о готовом заказе курьерам филиала."""
    async with session_maker() as session:
        couriers = (
            await session.scalars(
                select(Courier).where(
                    Courier.is_active,
                    or_(Courier.branch_id.is_(None), Courier.branch_id == order.branch_id),
                )
            )
        ).all()
        # у курьера, который работает только через сайт, Telegram может не быть
        chats = [courier.tg_user_id for courier in couriers if courier.tg_user_id]
    # push на телефон тем, кто включил его в кабинете (без адреса и телефона клиента)
    await push.notify_couriers(
        session_maker,
        [courier.id for courier in couriers],
        f"Yangi buyurtma №{order.id}",
        "Tayyor buyurtma yetkazishni kutmoqda",
    )
    for chat_id in chats:
        try:
            await bot.send_message(chat_id, ui.offer_text(order), reply_markup=_offer_keys(order))
        except TelegramAPIError as error:
            # курьер ещё не нажал /start у бота или заблокировал его
            logger.error("Курьеру не отправлен заказ %s: %s", order.id, type(error).__name__)


async def sync_web_events(bot: Bot, session_maker: async_sessionmaker, admin_group_id: int) -> None:
    """Действия курьеров на сайте: то же, что после кнопок в боте."""
    async with session_maker() as session:
        orders = (
            await session.scalars(
                select(Order)
                .options(selectinload(Order.items))
                .where(Order.web_event.is_not(None))
                .order_by(Order.id)
                .limit(20)
            )
        ).all()
    for order in orders:
        event = order.web_event
        # метка снимается до отправки: при сбое сообщение не повторится бесконечно
        async with session_maker() as session:
            cleared = await session.scalar(
                update(Order)
                .where(Order.id == order.id, Order.web_event == event)
                .values(web_event=None)
                .returning(Order.id)
            )
            await session.commit()
        if cleared is None:
            continue
        note = await tell_client(bot, order) if event in ("go", "delivered") else ""
        await refresh_group(bot, admin_group_id, order, note)
        if event == "release":
            await offer(bot, session_maker, order)


def _offer_keys(order: Order) -> InlineKeyboardMarkup:
    return ui.inline([[("🚚 Olaman", f"k:t:{order.id}")]])


def _my_keys(order: Order) -> InlineKeyboardMarkup | None:
    if order.status == OrderStatus.READY:
        return ui.inline(
            [[("🚀 Yo‘lga chiqdim", f"k:g:{order.id}")], [("↩️ Voz kechish", f"k:x:{order.id}")]]
        )
    if order.status == OrderStatus.DELIVERING:
        return ui.inline([[("✅ Yetkazdim", f"k:d:{order.id}")]])
    return None


# --- курьер ---


@router.message(Command("kuryer"), F.chat.type == "private")
async def my_orders(message: Message, session_maker: async_sessionmaker) -> None:
    async with session_maker() as session:
        courier = await status.get_courier(session, message.from_user.id)
        if courier is None:
            await message.answer(ui.not_courier(message.from_user.id))
            return
        mine, free = await status.courier_orders(session, courier)
    if not mine and not free:
        await message.answer("Hozircha buyurtma yo‘q.")
    for order in mine:
        await message.answer(ui.courier_text(order), reply_markup=_my_keys(order))
    for order in free:
        await message.answer(ui.offer_text(order), reply_markup=_offer_keys(order))


ACTIONS = {"t": status.take, "x": status.release, "g": status.go, "d": status.delivered}


@router.callback_query(F.data.regexp(r"^k:[txgd]:[0-9]{1,9}$"), F.message.chat.type == "private")
async def courier_button(
    callback: CallbackQuery,
    bot: Bot,
    session_maker: async_sessionmaker,
    admin_group_id: int,
) -> None:
    _, action, order_id = callback.data.split(":")
    async with session_maker() as session:
        courier = await status.get_courier(session, callback.from_user.id)
        if courier is None:
            logger.warning("Отклонена попытка курьерского действия без прав")
            await callback.answer("Ruxsat yo‘q", show_alert=True)
            return
        order = await ACTIONS[action](session, int(order_id), courier)
    if order is None:
        await callback.answer("Bu buyurtma holati o‘zgargan. /kuryer", show_alert=True)
        return
    await callback.answer("Bajarildi")

    released = action == "x"
    text = f"№{order.id}: siz voz kechdingiz." if released else ui.courier_text(order)
    try:
        await callback.message.edit_text(text, reply_markup=None if released else _my_keys(order))
    except TelegramAPIError as error:
        logger.error("Сообщение курьеру о %s не обновлено: %s", order.id, type(error).__name__)
    note = await tell_client(bot, order) if action in ("g", "d") else ""
    await refresh_group(bot, admin_group_id, order, note)
    if released:
        await offer(bot, session_maker, order)
