"""Тексты (узбекский, латиница) и клавиатуры. Сообщения отправляются без разметки."""

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from app import business
from app.business import TASHKENT, money
from app.db.models import DeliveryType, Order, OrderStatus
from app.services.orders import amount_text

BACK = "⬅️ Orqaga"
CANCEL = "❌ Bekor qilish"
CONFIRM = "✅ Tasdiqlash"
SKIP = "Yozuvsiz"
PICKUP = "🏃 Olib ketaman"
DELIVERY = "🚗 Yetkazib berish"
SEND_PHONE = "📱 Raqamimni yuborish"
MENU = "📋 Menyu"
CART = "🛒 Savat"
SEND_LOCATION = "📍 Joylashuvni yuborish"
NO_LOCATION = "Joylashuvsiz davom etish"
EMPTY_CART = "Savat bo‘sh."

WELCOME = (
    "Mehribon Boutique Cafe botiga xush kelibsiz!\n"
    f"{business.ADDRESS}. Har kuni {business.HOURS_TEXT}.\n"
    f"Telefon: {business.PHONE_TEXT}"
)
CHOOSE_CATEGORY = "Kategoriyani tanlang:"
EMPTY_MENU = "Menyu hozircha bo‘sh. Telefon: " + business.PHONE_TEXT
GONE = "Bu mahsulot hozir mavjud emas."
CANCELLED = "Buyurtma bekor qilindi."
USE_BUTTONS = "Tugmalardan foydalaning yoki matn yozing."
UNKNOWN = "Menyuni ochish uchun /start buyrug‘ini yuboring."
ERROR = "Xatolik yuz berdi. Birozdan keyin qayta urinib ko‘ring."


def reply(*rows: list, back: bool = True) -> ReplyKeyboardMarkup:
    keyboard = [
        [KeyboardButton(text=item) if isinstance(item, str) else item for item in row]
        for row in rows
    ]
    keyboard.append([KeyboardButton(text=BACK)] if back else [])
    keyboard[-1].append(KeyboardButton(text=CANCEL))
    return ReplyKeyboardMarkup(keyboard=keyboard, resize_keyboard=True)


def reply_menu() -> ReplyKeyboardMarkup:
    keyboard = [[KeyboardButton(text=MENU), KeyboardButton(text=CART)]]
    return ReplyKeyboardMarkup(keyboard=keyboard, resize_keyboard=True)


def inline(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=text, callback_data=data) for text, data in row]
            for row in rows
        ]
    )


def order_lines(order: Order) -> str:
    lines = []
    for item in order.items:
        lines.append(
            f"{item.product_name}: {amount_text(item.quantity, item.unit)} × "
            f"{money(item.unit_price)} = {money(item.line_total)}"
        )
        if item.inscription:
            lines.append(f"Yozuv: {item.inscription}")
    if order.branch_name:
        lines.append(f"Filial: {order.branch_name}")
    lines.append(f"Vaqti: {order.due_at.astimezone(TASHKENT):%d.%m.%Y %H:%M}")
    if order.delivery_type == DeliveryType.DELIVERY:
        lines.append(f"Yetkazib berish: {order.address}")
        if order.delivery_fee is None:
            lines.append("Yetkazib berish narxini operator aniqlaydi.")
        else:
            distance = f"{order.distance_m / 1000:.1f} km"
            lines.append(f"Yetkazish narxi: {money(order.delivery_fee)} ({distance})")
        if order.lat is not None:
            lines.append(f"Xarita: https://maps.google.com/?q={order.lat},{order.lon}")
    else:
        lines.append("Olib ketish")
    return "\n".join(lines)


def admin_text(order: Order) -> str:
    source = " 🌐 сайт" if order.tg_user_id is None else ""
    return (
        f"🆕 Buyurtma №{order.id}{source}\n{order_lines(order)}\n"
        f"Mijoz: {order.customer_name}\nTelefon: {order.phone}\n"
        f"Jami: {money(order.total_price)}"
    )


def admin_keyboard(order_id: int) -> InlineKeyboardMarkup:
    return inline([[("✅ Принять", f"o:a:{order_id}"), ("❌ Отклонить", f"o:r:{order_id}")]])


def client_status(order: Order) -> str:
    if order.status == OrderStatus.ACCEPTED:
        return f"✅ №{order.id} buyurtmangiz qabul qilindi."
    return f"❌ №{order.id} buyurtmangiz rad etildi. Savollar uchun: {business.PHONE_TEXT}"
