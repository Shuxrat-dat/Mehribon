"""Диалог клиента и кнопки админов.

Зависимости (session_maker, media_dir, admin_group_id, admin_ids) кладутся в Dispatcher.
Корзина лежит в состоянии клиента под ключом cart и переживает отмену и /start.
"""

import logging
import re
import traceback
import uuid
from datetime import date, datetime
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    ErrorEvent,
    KeyboardButton,
    Message,
)
from aiogram.utils.formatting import Bold, Text
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import business
from app.bot import courier, ui
from app.bot.cards import send_welcome, show_categories, show_category, show_product
from app.business import money
from app.db.models import Branch, DeliveryType, Order, OrderStatus, Unit
from app.services import cart, delivery, orders, status
from app.services.menu import get_product

logger = logging.getLogger(__name__)


class Ordering(StatesGroup):
    variant = State()
    quantity = State()
    inscription = State()
    branch = State()
    date = State()
    time = State()
    delivery = State()
    location = State()
    address = State()
    phone = State()
    promo = State()
    confirm = State()


def steps(data: dict) -> list[State]:
    """Два коротких диалога: добавить товар в корзину или оформить заказ."""
    if data.get("flow") == "item":
        result = [Ordering.variant] if data.get("variants") else []
        result.append(Ordering.quantity)
        if data.get("allows_inscription"):
            result.append(Ordering.inscription)
        return result
    result = [Ordering.branch] if data.get("choose_branch") else []
    result += [Ordering.date, Ordering.time, Ordering.delivery]
    if data.get("delivery_type") == DeliveryType.DELIVERY:
        result += [Ordering.location, Ordering.address]
    return result + [Ordering.phone, Ordering.promo, Ordering.confirm]


async def reset(state: FSMContext) -> None:
    items = (await state.get_data()).get("cart", [])
    await state.clear()
    await state.update_data(cart=items)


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
    await reset(state)
    deep_link = re.fullmatch(r"p_([0-9]{1,9})", command.args or "")
    if deep_link:
        # по ссылке на товар — сразу карточка, без большого фото приветствия
        await message.answer(**ui.WELCOME.as_kwargs(), reply_markup=ui.reply_menu())
        await show_product(message, int(deep_link[1]), session_maker, media_dir)
    else:
        await send_welcome(message, session_maker, media_dir)
        await show_categories(message, session_maker)


@customer.message(F.text == ui.CANCEL)
async def cancel(message: Message, state: FSMContext, session_maker: async_sessionmaker) -> None:
    await reset(state)
    await message.answer(ui.CANCELLED, reply_markup=ui.reply_menu())
    await show_categories(message, session_maker)


@customer.message(F.text == ui.CONTACT)
@customer.message(Command("aloqa"))
async def contact_button(message: Message) -> None:
    await message.answer(**ui.CONTACTS.as_kwargs(), reply_markup=ui.links())


@customer.message(F.text == ui.MENU)
@customer.message(Command("menu"))
async def menu_button(
    message: Message, state: FSMContext, session_maker: async_sessionmaker
) -> None:
    await reset(state)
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
async def add_button(
    callback: CallbackQuery, state: FSMContext, session_maker: async_sessionmaker
) -> None:
    await callback.answer()
    async with session_maker() as session:
        product = await get_product(session, product_id=int(callback.data[2:]))
    if product is None:
        await callback.message.answer(ui.GONE)
        return
    await reset(state)
    await state.update_data(
        flow="item",
        product_id=product.id,
        unit=str(product.unit),
        allows_inscription=product.allows_inscription,
        # кнопка «Kichik — 150 000 so‘m» → номер варианта
        variants={
            f"{variant.name} — {money(variant.price)}": variant.id for variant in product.variants
        },
    )
    await ask(callback.message, state, steps(await state.get_data())[0])


# --- корзина ---


def cart_text(lines: list[cart.Line]) -> list[str]:
    result = []
    for index, line in enumerate(lines, 1):
        amount = orders.amount_text(line.quantity, line.product.unit)
        result.append(f"{index}. {line.name}: {amount} = {money(line.total)}")
        if line.inscription:
            result.append(f"   Yozuv: {line.inscription}")
    result.append(f"Jami: {money(sum(line.total for line in lines))}")
    return result


async def show_cart(message: Message, state: FSMContext, session_maker: async_sessionmaker) -> None:
    async with session_maker() as session:
        items, lines = await cart.load(session, (await state.get_data()).get("cart", []))
    await state.update_data(cart=items)
    if not lines:
        text = f"🛒 {ui.EMPTY_CART} Menyudan biror shirinlik tanlang 🍰"
        await message.answer(text, reply_markup=ui.inline([[(ui.MENU, "m", ui.BLUE)]]))
        return
    rows = [
        [(f"✖️ {index}. {line.name}", f"x:{line.number}")] for index, line in enumerate(lines, 1)
    ]
    rows += [
        [("✅ Buyurtmani rasmiylashtirish", "co", ui.GREEN)],
        [("➕ Yana qo‘shish", "m")],
    ]
    *items, total = cart_text(lines)
    text = Text(Bold("🛒 Savatingiz"), "\n\n", "\n".join(items), "\n\n", Bold(total))
    await message.answer(**text.as_kwargs(), reply_markup=ui.inline(rows))


@customer.message(F.text == ui.CART)
@customer.message(Command("savat"))
async def cart_button(
    message: Message, state: FSMContext, session_maker: async_sessionmaker
) -> None:
    await reset(state)
    await show_cart(message, state, session_maker)


@customer.callback_query(F.data.regexp(r"^x:[0-9a-f]{6}$"), F.message.chat.type == "private")
async def remove_button(
    callback: CallbackQuery, state: FSMContext, session_maker: async_sessionmaker
) -> None:
    await callback.answer()
    # по номеру строки: повторное нажатие старой кнопки не удалит соседний товар
    items = cart.remove((await state.get_data()).get("cart", []), callback.data[2:])
    await reset(state)
    await state.update_data(cart=items)
    await show_cart(callback.message, state, session_maker)


@customer.callback_query(F.data == "co", F.message.chat.type == "private")
async def checkout_button(
    callback: CallbackQuery, state: FSMContext, session_maker: async_sessionmaker
) -> None:
    await callback.answer()
    await reset(state)
    async with session_maker() as session:
        items, lines = await cart.load(session, (await state.get_data()).get("cart", []))
        branches = await cart.active_branches(session)
    if not lines or not branches:
        await show_cart(callback.message, state, session_maker)
        return
    await state.update_data(
        flow="checkout",
        cart=items,
        summary=cart_text(lines),
        goods_total=sum(line.total for line in lines),
        choose_branch=len(branches) > 1,
        branches=[branch.name for branch in branches],
    )
    if len(branches) > 1:
        await ask(callback.message, state, Ordering.branch)
        return
    stopped = cart.stopped_names(branches[0], lines)
    if stopped:
        await callback.message.answer(stopped_text(stopped))
        await reset(state)
        await show_cart(callback.message, state, session_maker)
        return
    await state.update_data(**await branch_data(branches[0], session_maker))
    await ask(callback.message, state, Ordering.date)


async def branch_data(branch: Branch, session_maker: async_sessionmaker) -> dict:
    async with session_maker() as session:
        # на кнопках дат нет выходных и дней, заполненных по лимиту
        dates = await orders.open_dates(session, orders.now(), close_hour=branch.close_hour)
    return {
        "branch_id": branch.id,
        "branch_name": branch.name,
        "open_hour": branch.open_hour,
        "close_hour": branch.close_hour,
        "dates": [day.isoformat() for day in dates],
    }


def stopped_text(names: list[str]) -> str:
    return f"Bu filialda hozir yo‘q: {', '.join(names)}"


# --- шаги ---


async def ask(message: Message, state: FSMContext, step: State) -> None:
    await state.set_state(step)
    data = await state.get_data()
    if step == Ordering.variant:
        text = "Qaysi biri?"
        keyboard = ui.reply(*[[label] for label in data["variants"]])
    elif step == Ordering.quantity:
        if data["unit"] == Unit.KG:
            text, rows = "Og‘irligi necha kg?", [["1", "1,5", "2"], ["2,5", "3", "4"]]
        else:
            text, rows = "Nechta?", [["1", "2", "3"], ["4", "5", "10"]]
        keyboard = ui.reply(*rows)
    elif step == Ordering.inscription:
        text = f"Tortga qanday yozuv yozamiz? (ko‘pi bilan {business.MAX_INSCRIPTION} belgi)"
        keyboard = ui.reply([ui.SKIP])
    elif step == Ordering.branch:
        text = "Qaysi filialdan?"
        keyboard = ui.reply(*[[name] for name in data["branches"]])
    elif step == Ordering.date:
        text = "Qaysi kunga? (kun.oy)"
        days = [f"{date.fromisoformat(day):%d.%m}" for day in data.get("dates", [])]
        keyboard = ui.reply(days[:4], days[4:])
    elif step == Ordering.time:
        opens, closes = data["open_hour"], data["close_hour"]
        text = f"Soat nechada? ({opens}:00–{closes}:00)"
        hours = [f"{hour}:00" for hour in (9, 11, 13, 15, 17, 19, 21) if opens <= hour <= closes]
        keyboard = ui.reply(hours[:3], hours[3:])
    elif step == Ordering.delivery:
        text = "Olib ketasizmi yoki yetkazib beraylikmi?"
        keyboard = ui.reply([ui.PICKUP, ui.DELIVERY])
    elif step == Ordering.location:
        text = "Joylashuvingizni yuboring: yetkazib berish narxini hisoblaymiz."
        keyboard = ui.reply(
            [KeyboardButton(text=ui.SEND_LOCATION, request_location=True)], [ui.NO_LOCATION]
        )
    elif step == Ordering.address:
        text = "Manzilni yozing (ko‘cha, uy, mo‘ljal)."
        keyboard = ui.reply()
    elif step == Ordering.phone:
        text = "Telefon raqamingizni yuboring yoki yozing."
        keyboard = ui.reply([KeyboardButton(text=ui.SEND_PHONE, request_contact=True)])
    elif step == Ordering.promo:
        text = "Promokodingiz bormi? Yozing yoki «Promokodsiz» tugmasini bosing."
        keyboard = ui.reply([ui.NO_PROMO])
    else:
        text = summary(data)
        keyboard = ui.reply([KeyboardButton(text=ui.CONFIRM, style=ui.GREEN)])
        await state.update_data(key=str(uuid.uuid4()))
    await message.answer(text, reply_markup=keyboard)


def summary(data: dict) -> str:
    due = datetime.fromisoformat(data["due_at"])
    lines = ["Buyurtmani tekshiring:", *data["summary"]]
    lines += [f"Filial: {data['branch_name']}", f"Vaqti: {due:%d.%m.%Y %H:%M}"]
    if data["delivery_type"] == DeliveryType.DELIVERY:
        lines.append(f"Manzil: {data['address']}")
        if data.get("quote"):
            meters, price = data["quote"]
            lines.append(f"Yetkazib berish: {money(price)} ({meters / 1000:.1f} km)")
        else:
            lines.append("Yetkazib berish narxini operator aniqlaydi.")
    else:
        lines.append("Olib ketish")
    discount = data.get("discount") or 0
    if discount:
        lines.append(f"Promokod {data['promo']}: −{money(discount)}")
    if discount or data.get("quote"):
        fee = data["quote"][1] if data.get("quote") else 0
        lines.append(f"To‘lanadi: {money(data['goods_total'] - discount + fee)}")
    lines += [f"Telefon: {data['phone']}", "To‘lov buyurtmani olganda."]
    return "\n".join(lines)


async def advance(message: Message, state: FSMContext) -> None:
    order_of_steps = steps(await state.get_data())
    current = await state.get_state()
    index = [step.state for step in order_of_steps].index(current)
    await ask(message, state, order_of_steps[index + 1])


async def finish_item(
    message: Message, state: FSMContext, session_maker: async_sessionmaker
) -> None:
    data = await state.get_data()
    async with session_maker() as session:
        product = await get_product(session, product_id=data["product_id"])
    if product is None:
        await reset(state)
        await message.answer(ui.GONE, reply_markup=ui.reply_menu())
        return
    items = cart.add(
        data.get("cart", []),
        product,
        data["quantity"],
        data.get("inscription"),
        data.get("variant_id"),
    )
    await reset(state)
    await state.update_data(cart=items)
    await message.answer("✅ Savatga qo‘shildi.", reply_markup=ui.reply_menu())
    await show_cart(message, state, session_maker)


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
    elif names.index(current) > 0:
        await ask(message, state, steps(data)[names.index(current) - 1])
    else:
        await reset(state)
        await message.answer(ui.CANCELLED, reply_markup=ui.reply_menu())
        if data["flow"] == "item":
            await show_product(message, data["product_id"], session_maker, media_dir)
        else:
            await show_cart(message, state, session_maker)


@customer.message(Ordering.variant, F.text)
async def set_variant(message: Message, state: FSMContext) -> None:
    variants = (await state.get_data())["variants"]
    if message.text not in variants:
        raise orders.InputError("Tugmalardan birini tanlang")
    await state.update_data(variant_id=variants[message.text])
    await advance(message, state)


@customer.message(Ordering.quantity, F.text)
async def set_quantity(
    message: Message, state: FSMContext, session_maker: async_sessionmaker
) -> None:
    data = await state.get_data()
    await state.update_data(quantity=orders.parse_quantity(message.text, data["unit"]))
    if data.get("allows_inscription"):
        await advance(message, state)
    else:
        await finish_item(message, state, session_maker)


@customer.message(Ordering.inscription, F.text)
async def set_inscription(
    message: Message, state: FSMContext, session_maker: async_sessionmaker
) -> None:
    text = None
    if message.text != ui.SKIP:
        text = orders.clean_text(message.text, 1, business.MAX_INSCRIPTION)
    await state.update_data(inscription=text)
    await finish_item(message, state, session_maker)


@customer.message(Ordering.branch, F.text)
async def set_branch(
    message: Message, state: FSMContext, session_maker: async_sessionmaker
) -> None:
    data = await state.get_data()
    async with session_maker() as session:
        _, lines = await cart.load(session, data["cart"])
        branches = {branch.name: branch for branch in await cart.active_branches(session)}
    branch = branches.get(message.text)
    if branch is None:
        raise orders.InputError("Filialni tugmalardan tanlang")
    stopped = cart.stopped_names(branch, lines)
    if stopped:
        raise orders.InputError(stopped_text(stopped))
    await state.update_data(**await branch_data(branch, session_maker))
    await advance(message, state)


@customer.message(Ordering.date, F.text)
async def set_date(message: Message, state: FSMContext, session_maker: async_sessionmaker) -> None:
    day = orders.parse_date(message.text, orders.now())
    async with session_maker() as session:
        await orders.check_day(session, day)
    await state.update_data(day=day.isoformat())
    await advance(message, state)


@customer.message(Ordering.time, F.text)
async def set_time(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    day = date.fromisoformat(data["day"])
    due = orders.make_due(day, message.text, orders.now(), data["open_hour"], data["close_hour"])
    await state.update_data(due_at=due.isoformat())
    await advance(message, state)


@customer.message(Ordering.delivery, F.text.in_({ui.PICKUP, ui.DELIVERY}))
async def set_delivery(message: Message, state: FSMContext) -> None:
    kind = DeliveryType.DELIVERY if message.text == ui.DELIVERY else DeliveryType.PICKUP
    await state.update_data(delivery_type=str(kind))
    await advance(message, state)


@customer.message(Ordering.location, F.location)
async def set_location(
    message: Message, state: FSMContext, session_maker: async_sessionmaker
) -> None:
    branch_id = (await state.get_data())["branch_id"]
    point = delivery.parse_point(message.location.latitude, message.location.longitude)
    async with session_maker() as session:
        branch = await session.get(Branch, branch_id)
    # вне зоны доставки quote поднимет InputError, и клиент останется на этом шаге
    await state.update_data(point=point, quote=delivery.quote(branch, point))
    await advance(message, state)


@customer.message(Ordering.location, F.text == ui.NO_LOCATION)
async def skip_location(message: Message, state: FSMContext) -> None:
    await state.update_data(point=None, quote=None)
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


@customer.message(Ordering.promo, F.text == ui.NO_PROMO)
async def skip_promo(message: Message, state: FSMContext) -> None:
    await state.update_data(promo=None, discount=None)
    await advance(message, state)


@customer.message(Ordering.promo, F.text)
async def set_promo(message: Message, state: FSMContext, session_maker: async_sessionmaker) -> None:
    data = await state.get_data()
    code = orders.clean_promo(message.text)
    async with session_maker() as session:
        _, discount = await orders.quote_promo(session, code, data["goods_total"], orders.now())
    await state.update_data(promo=code, discount=discount)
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
        items=data["cart"],
        branch_id=data["branch_id"],
        due_at=datetime.fromisoformat(data["due_at"]),
        delivery_type=DeliveryType(data["delivery_type"]),
        address=data.get("address"),
        phone=data["phone"],
        point=data.get("point"),
        promo=data.get("promo"),
    )
    try:
        async with session_maker() as session:
            order, created = await orders.create_order(session, draft, orders.now())
    except orders.ProductGone as gone:
        await reset(state)
        text = stopped_text([gone.name]) if gone.name else ui.GONE
        await message.answer(text, reply_markup=ui.reply_menu())
        await show_cart(message, state, session_maker)
        return
    except orders.PriceChanged:
        async with session_maker() as session:
            items, lines = await cart.load(session, data["cart"])
        await state.update_data(
            cart=items,
            summary=cart_text(lines),
            goods_total=sum(line.total for line in lines),
        )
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
            admin_group_id, ui.admin_text(order), reply_markup=ui.admin_keyboard(order)
        )
    except TelegramAPIError as error:
        logger.error("Заказ %s не отправлен в группу админов: %s", order.id, type(error).__name__)
        return
    async with session_maker() as session:
        await session.execute(
            update(Order).where(Order.id == order.id).values(admin_message_id=sent.message_id)
        )
        await session.commit()


DECISIONS = {"a": OrderStatus.ACCEPTED, "r": OrderStatus.REJECTED}
STEPS = {"p": OrderStatus.PREPARING, "g": OrderStatus.READY, "d": OrderStatus.DONE}


@admins.callback_query(F.data.regexp(r"^o:[arpgd]:[0-9]{1,9}$"))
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
    async with session_maker() as session:
        if action in DECISIONS:
            order = await orders.decide_order(
                session, int(order_id), DECISIONS[action], callback.from_user.id
            )
        else:
            order = await status.set_status(session, int(order_id), STEPS[action])
    if order is None:
        await callback.answer("Статус заказа уже изменён", show_alert=True)
        return

    await callback.answer("Готово")
    note = f" ({callback.from_user.full_name})"
    note += await courier.tell_client(bot, order)
    try:
        await callback.message.edit_text(
            ui.group_text(order) + note, reply_markup=ui.admin_keyboard(order)
        )
    except TelegramAPIError as error:
        logger.error("Сообщение о заказе %s не обновлено: %s", order.id, type(error).__name__)
    ready_to_deliver = order.status == OrderStatus.READY and (
        order.delivery_type == DeliveryType.DELIVERY
    )
    if ready_to_deliver:
        await courier.offer(bot, session_maker, order)


# --- ошибки ---


async def on_input_error(event: ErrorEvent) -> None:
    update_ = event.update
    message = update_.message or update_.callback_query.message
    await message.answer(str(event.exception))


async def on_error(event: ErrorEvent) -> None:
    # только тип и место ошибки: в тексте исключения могут быть данные клиента
    frames = "".join(traceback.format_tb(event.exception.__traceback__))
    logger.error("Ошибка обработки: %s\n%s", type(event.exception).__name__, frames)
    update_ = event.update
    message = update_.message or (update_.callback_query and update_.callback_query.message)
    if message and message.chat.type == "private":
        await message.answer(ui.ERROR)
