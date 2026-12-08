"""Диалог клиента и кнопки админов.

Зависимости (session_maker, media_dir, admin_group_id, admin_ids) кладутся в Dispatcher.
"""

import logging
import re
import traceback
import uuid
from datetime import date, datetime
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    ErrorEvent,
    KeyboardButton,
    Message,
)
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import business
from app.bot import ui
from app.bot.cards import show_categories, show_category, show_product
from app.business import money
from app.db.models import DeliveryType, Order, OrderStatus, Unit
from app.services import orders
from app.services.menu import get_product

logger = logging.getLogger(__name__)


class Ordering(StatesGroup):
    quantity = State()
    inscription = State()
    date = State()
    time = State()
    delivery = State()
    address = State()
    phone = State()
    confirm = State()


def steps(data: dict) -> list[State]:
    result = [Ordering.quantity]
    if data.get("allows_inscription"):
        result.append(Ordering.inscription)
    result += [Ordering.date, Ordering.time, Ordering.delivery]
    if data.get("delivery_type") == DeliveryType.DELIVERY:
        result.append(Ordering.address)
    return result + [Ordering.phone, Ordering.confirm]


customer = Router(name="customer")
customer.message.filter(F.chat.type == "private")
admins = Router(name="admins")


# --- меню ---


@customer.message(CommandStart())
async def start(
    message: Message,
    command: CommandObject,
    state: FSMContext,
    session_maker: async_sessionmaker,
    media_dir: Path,
) -> None:
    await state.clear()
    await message.answer(ui.WELCOME, reply_markup=ui.reply_menu())
    deep_link = re.fullmatch(r"p_([0-9]{1,9})", command.args or "")
    if deep_link:
        await show_product(message, int(deep_link[1]), session_maker, media_dir)
    else:
        await show_categories(message, session_maker)


@customer.message(F.text == ui.CANCEL)
async def cancel(message: Message, state: FSMContext, session_maker: async_sessionmaker) -> None:
    await state.clear()
    await message.answer(ui.CANCELLED, reply_markup=ui.reply_menu())
    await show_categories(message, session_maker)


@customer.message(F.text == ui.MENU)
async def menu_button(
    message: Message, state: FSMContext, session_maker: async_sessionmaker
) -> None:
    await state.clear()
    await show_categories(message, session_maker)


@customer.callback_query(F.data == "m", F.message.chat.type == "private")
async def categories_button(callback: CallbackQuery, session_maker: async_sessionmaker) -> None:
    await callback.answer()
    await show_categories(callback.message, session_maker, replace=True)


@customer.callback_query(F.data.regexp(r"^c:[0-9]{1,9}$"), F.message.chat.type == "private")
async def category_button(
    callback: CallbackQuery, session_maker: async_sessionmaker, media_dir: Path
) -> None:
    await callback.answer()
    await show_category(callback.message, int(callback.data[2:]), session_maker, media_dir)


@customer.callback_query(F.data.regexp(r"^p:[0-9]{1,9}$"), F.message.chat.type == "private")
async def product_button(
    callback: CallbackQuery, session_maker: async_sessionmaker, media_dir: Path
) -> None:
    await callback.answer()
    product_id = int(callback.data[2:])
    await show_product(callback.message, product_id, session_maker, media_dir, replace=True)


@customer.callback_query(F.data == "noop")
async def counter_button(callback: CallbackQuery) -> None:
    await callback.answer()


@customer.callback_query(F.data.regexp(r"^b:[0-9]{1,9}$"), F.message.chat.type == "private")
async def order_button(
    callback: CallbackQuery, state: FSMContext, session_maker: async_sessionmaker
) -> None:
    await callback.answer()
    async with session_maker() as session:
        product = await get_product(session, product_id=int(callback.data[2:]))
    if product is None:
        await callback.message.answer(ui.GONE)
        return
    await state.clear()
    await state.update_data(
        product_id=product.id,
        product_name=product.name,
        unit=str(product.unit),
        unit_price=product.price,
        allows_inscription=product.allows_inscription,
    )
    await ask(callback.message, state, Ordering.quantity)


# --- шаги заказа ---


async def ask(message: Message, state: FSMContext, step: State) -> None:
    await state.set_state(step)
    data = await state.get_data()
    if step == Ordering.quantity:
        if data["unit"] == Unit.KG:
            text, rows = "Og‘irligi necha kg?", [["1", "1,5", "2"], ["2,5", "3", "4"]]
        else:
            text, rows = "Nechta?", [["1", "2", "3"], ["4", "5", "10"]]
        keyboard = ui.reply(*rows)
    elif step == Ordering.inscription:
        text = f"Tortga qanday yozuv yozamiz? (ko‘pi bilan {business.MAX_INSCRIPTION} belgi)"
        keyboard = ui.reply([ui.SKIP])
    elif step == Ordering.date:
        text = "Qaysi kunga? (kun.oy)"
        days = [f"{day:%d.%m}" for day in orders.available_dates(orders.now())]
        keyboard = ui.reply(days[:4], days[4:])
    elif step == Ordering.time:
        text = f"Soat nechada? ({business.HOURS_TEXT})"
        keyboard = ui.reply(["11:00", "13:00", "15:00"], ["17:00", "19:00", "21:00"])
    elif step == Ordering.delivery:
        text = "Olib ketasizmi yoki yetkazib beraylikmi?"
        keyboard = ui.reply([ui.PICKUP, ui.DELIVERY])
    elif step == Ordering.address:
        text = "Manzilni yozing. Yetkazib berish narxini operator aniqlaydi."
        keyboard = ui.reply()
    elif step == Ordering.phone:
        text = "Telefon raqamingizni yuboring yoki yozing."
        keyboard = ui.reply([KeyboardButton(text=ui.SEND_PHONE, request_contact=True)])
    else:
        text = summary(data)
        keyboard = ui.reply([ui.CONFIRM])
        await state.update_data(key=str(uuid.uuid4()))
    await message.answer(text, reply_markup=keyboard)


def summary(data: dict) -> str:
    total = orders.line_total(data["unit_price"], data["quantity"], data["unit"])
    due = datetime.fromisoformat(data["due_at"])
    lines = [
        "Buyurtmani tekshiring:",
        f"{data['product_name']}: {orders.amount_text(data['quantity'], data['unit'])}",
    ]
    if data.get("inscription"):
        lines.append(f"Yozuv: {data['inscription']}")
    lines.append(f"Vaqti: {due:%d.%m.%Y %H:%M}")
    if data["delivery_type"] == DeliveryType.DELIVERY:
        lines.append(f"Manzil: {data['address']}")
        lines.append("Yetkazib berish narxini operator aniqlaydi.")
    else:
        lines.append("Olib ketish")
    lines += [f"Telefon: {data['phone']}", f"Jami: {money(total)}"]
    return "\n".join(lines)


async def advance(message: Message, state: FSMContext) -> None:
    order_of_steps = steps(await state.get_data())
    current = await state.get_state()
    index = [step.state for step in order_of_steps].index(current)
    await ask(message, state, order_of_steps[index + 1])


@customer.message(F.text == ui.BACK)
async def back(
    message: Message,
    state: FSMContext,
    session_maker: async_sessionmaker,
    media_dir: Path,
) -> None:
    data = await state.get_data()
    current = await state.get_state()
    names = [step.state for step in steps(data)]
    if current not in names:
        await show_categories(message, session_maker)
    elif names.index(current) == 0:
        await state.clear()
        await message.answer(ui.CANCELLED, reply_markup=ui.reply_menu())
        await show_product(message, data["product_id"], session_maker, media_dir)
    else:
        await ask(message, state, steps(data)[names.index(current) - 1])


@customer.message(Ordering.quantity, F.text)
async def set_quantity(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    await state.update_data(quantity=orders.parse_quantity(message.text, data["unit"]))
    await advance(message, state)


@customer.message(Ordering.inscription, F.text)
async def set_inscription(message: Message, state: FSMContext) -> None:
    text = None
    if message.text != ui.SKIP:
        text = orders.clean_text(message.text, 1, business.MAX_INSCRIPTION)
    await state.update_data(inscription=text)
    await advance(message, state)


@customer.message(Ordering.date, F.text)
async def set_date(message: Message, state: FSMContext) -> None:
    await state.update_data(day=orders.parse_date(message.text, orders.now()).isoformat())
    await advance(message, state)


@customer.message(Ordering.time, F.text)
async def set_time(message: Message, state: FSMContext) -> None:
    day = date.fromisoformat((await state.get_data())["day"])
    due = orders.make_due(day, message.text, orders.now())
    await state.update_data(due_at=due.isoformat())
    await advance(message, state)


@customer.message(Ordering.delivery, F.text.in_({ui.PICKUP, ui.DELIVERY}))
async def set_delivery(message: Message, state: FSMContext) -> None:
    kind = DeliveryType.DELIVERY if message.text == ui.DELIVERY else DeliveryType.PICKUP
    await state.update_data(delivery_type=str(kind))
    await advance(message, state)


@customer.message(Ordering.address, F.text)
async def set_address(message: Message, state: FSMContext) -> None:
    await state.update_data(address=orders.clean_text(message.text, 5, 300))
    await advance(message, state)


@customer.message(Ordering.phone, F.contact)
async def set_contact(message: Message, state: FSMContext) -> None:
    if message.contact.user_id != message.from_user.id:
        raise orders.InputError("O‘zingizning raqamingizni yuboring")
    await state.update_data(phone=orders.normalize_phone(message.contact.phone_number))
    await advance(message, state)


@customer.message(Ordering.phone, F.text)
async def set_phone(message: Message, state: FSMContext) -> None:
    await state.update_data(phone=orders.normalize_phone(message.text))
    await advance(message, state)


@customer.message(Ordering.confirm, F.text == ui.CONFIRM)
async def confirm(
    message: Message,
    state: FSMContext,
    bot: Bot,
    session_maker: async_sessionmaker,
    admin_group_id: int,
) -> None:
    data = await state.get_data()
    draft = orders.Draft(
        key=uuid.UUID(data["key"]),
        tg_user_id=message.from_user.id,
        customer_name=message.from_user.full_name,
        product_id=data["product_id"],
        unit_price=data["unit_price"],
        quantity=data["quantity"],
        inscription=data.get("inscription"),
        due_at=datetime.fromisoformat(data["due_at"]),
        delivery_type=DeliveryType(data["delivery_type"]),
        address=data.get("address"),
        phone=data["phone"],
    )
    try:
        async with session_maker() as session:
            order, created = await orders.create_order(session, draft, orders.now())
    except orders.ProductGone:
        await state.clear()
        await message.answer(ui.GONE, reply_markup=ui.reply_menu())
        return
    except orders.PriceChanged as change:
        await state.update_data(unit_price=change.price)
        await message.answer("Narx o‘zgardi. Qaytadan tekshiring.")
        await ask(message, state, Ordering.confirm)
        return
    except orders.InputError as error:
        await message.answer(str(error))
        await ask(message, state, Ordering.date)
        return

    await state.clear()
    if not created:
        return
    await message.answer(
        f"№{order.id} buyurtmangiz yuborildi. Javobni kuting.", reply_markup=ui.reply_menu()
    )
    await notify_admins(bot, session_maker, admin_group_id, order)


@customer.message(F.text == ui.CONFIRM)
async def confirm_again(message: Message) -> None:
    await message.answer("Buyurtma allaqachon yuborilgan.", reply_markup=ui.reply_menu())


@customer.message()
async def unknown(message: Message, state: FSMContext) -> None:
    await message.answer(ui.USE_BUTTONS if await state.get_state() else ui.UNKNOWN)


# --- админы ---


async def notify_admins(
    bot: Bot, session_maker: async_sessionmaker, admin_group_id: int, order: Order
) -> None:
    """Если отправить не вышло, admin_message_id остаётся пустым и бот повторит позже."""
    try:
        sent = await bot.send_message(
            admin_group_id, ui.admin_text(order), reply_markup=ui.admin_keyboard(order.id)
        )
    except TelegramAPIError as error:
        logger.error("Заказ %s не отправлен в группу админов: %s", order.id, type(error).__name__)
        return
    async with session_maker() as session:
        await session.execute(
            update(Order).where(Order.id == order.id).values(admin_message_id=sent.message_id)
        )
        await session.commit()


@admins.callback_query(F.data.regexp(r"^o:[ar]:[0-9]{1,9}$"))
async def decide(
    callback: CallbackQuery,
    bot: Bot,
    session_maker: async_sessionmaker,
    admin_group_id: int,
    admin_ids: frozenset[int],
) -> None:
    in_group = callback.message is not None and callback.message.chat.id == admin_group_id
    if not in_group or callback.from_user.id not in admin_ids:
        logger.warning("Отклонена попытка изменить статус заказа без прав")
        await callback.answer("Нет доступа", show_alert=True)
        return

    _, action, order_id = callback.data.split(":")
    status = OrderStatus.ACCEPTED if action == "a" else OrderStatus.REJECTED
    async with session_maker() as session:
        order = await orders.decide_order(session, int(order_id), status, callback.from_user.id)
    if order is None:
        await callback.answer("Решение по заказу уже принято", show_alert=True)
        return

    await callback.answer("Готово")
    verdict = "✅ Принят" if status == OrderStatus.ACCEPTED else "❌ Отклонён"
    verdict += f" ({callback.from_user.full_name})"
    try:
        await bot.send_message(order.tg_user_id, ui.client_status(order))
    except TelegramAPIError as error:
        logger.error("Клиент заказа %s не уведомлён: %s", order.id, type(error).__name__)
        verdict += f"\n⚠️ Клиенту не доставлено, позвоните: {order.phone}"
    try:
        await callback.message.edit_text(f"{ui.admin_text(order)}\n\n{verdict}")
    except TelegramAPIError as error:
        logger.error("Сообщение о заказе %s не обновлено: %s", order.id, type(error).__name__)


# --- ошибки ---


async def on_input_error(event: ErrorEvent) -> None:
    await event.update.message.answer(str(event.exception))


async def on_error(event: ErrorEvent) -> None:
    # только тип и место ошибки: в тексте исключения могут быть данные клиента
    frames = "".join(traceback.format_tb(event.exception.__traceback__))
    logger.error("Ошибка обработки: %s\n%s", type(event.exception).__name__, frames)
    update_ = event.update
    message = update_.message or (update_.callback_query and update_.callback_query.message)
    if message and message.chat.type == "private":
        await message.answer(ui.ERROR)
