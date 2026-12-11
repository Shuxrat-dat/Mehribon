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
NO_PROMO = "Promokodsiz"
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
        # в описании торта из конструктора надпись уже есть
        if item.design_summary:
            lines.append(item.design_summary)
        elif item.inscription:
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
        + (f"Izoh: {order.comment}\n" if order.comment else "")
        + (f"Promokod {order.promo_code}: −{money(order.discount)}\n" if order.discount else "")
        + f"Jami: {money(order.total_price)}"
    )


STATUS_LABELS = {
    OrderStatus.ACCEPTED: "✅ Принят",
    OrderStatus.REJECTED: "❌ Отклонён",
    OrderStatus.PREPARING: "👨‍🍳 Готовится",
    OrderStatus.READY: "📦 Готов",
    OrderStatus.DELIVERING: "🚚 В пути",
    OrderStatus.DONE: "🏁 Выполнен",
}


def group_text(order: Order) -> str:
    text = f"{admin_text(order)}\n\n{STATUS_LABELS[order.status]}"
    if order.courier:
        text += f"\nКурьер: {order.courier.name}"
    return text


def admin_keyboard(order: Order) -> InlineKeyboardMarkup | None:
    """Только следующий возможный шаг."""
    if order.status == OrderStatus.NEW:
        return inline([[("✅ Принять", f"o:a:{order.id}"), ("❌ Отклонить", f"o:r:{order.id}")]])
    if order.status == OrderStatus.ACCEPTED:
        return inline([[("👨‍🍳 Готовится", f"o:p:{order.id}")]])
    if order.status == OrderStatus.PREPARING:
        return inline([[("📦 Готов", f"o:g:{order.id}")]])
    if order.status in (OrderStatus.READY, OrderStatus.DELIVERING):
        pickup = order.delivery_type == DeliveryType.PICKUP
        return inline([[("🏁 Выдан" if pickup else "🏁 Доставлен", f"o:d:{order.id}")]])
    return None


def client_status(order: Order) -> str:
    number = f"№{order.id} buyurtmangiz"
    if order.status == OrderStatus.REJECTED:
        return f"❌ {number} rad etildi. Savollar uchun: {business.PHONE_TEXT}"
    if order.status == OrderStatus.READY:
        pickup = order.delivery_type == DeliveryType.PICKUP
        tail = "olib ketishingiz mumkin" if pickup else "kuryerga beriladi"
        return f"📦 {number} tayyor, {tail}."
    texts = {
        OrderStatus.ACCEPTED: f"✅ {number} qabul qilindi.",
        OrderStatus.PREPARING: f"👨‍🍳 {number} tayyorlanmoqda.",
        OrderStatus.DELIVERING: f"🚚 {number} yo‘lda.",
        OrderStatus.DONE: f"🏁 {number} topshirildi. Rahmat!",
    }
    return texts[order.status]


def _where(order: Order) -> list[str]:
    lines = [
        f"Filial: {order.branch_name}",
        f"Vaqti: {order.due_at.astimezone(TASHKENT):%d.%m.%Y %H:%M}",
        f"Manzil: {order.address}",
    ]
    if order.lat is not None:
        lines.append(f"Xarita: https://maps.google.com/?q={order.lat},{order.lon}")
    return lines


def _cash(order: Order) -> str:
    extra = " + yetkazish narxi (operatordan so‘rang)" if order.delivery_fee is None else ""
    return f"Olinadigan pul: {money(order.total_price)}{extra}"


def offer_text(order: Order) -> str:
    """До того как курьер взял заказ: без имени и телефона клиента."""
    return "\n".join([f"📦 №{order.id} buyurtma tayyor", *_where(order), _cash(order)])


def courier_text(order: Order) -> str:
    head = {
        OrderStatus.READY: "Siz oldingiz",
        OrderStatus.DELIVERING: "Yo‘ldasiz",
        OrderStatus.DONE: "Yetkazildi",
    }[order.status]
    lines = [f"№{order.id}: {head}"]
    if order.status != OrderStatus.DONE:
        lines += _where(order)
        lines += [f"Mijoz: {order.customer_name}", f"Telefon: {order.phone}"]
        lines += [f"Izoh: {order.comment}"] if order.comment else []
        lines += [f"Izoh: {order.comment}"] if order.comment else []
        lines += [
            f"• {item.product_name}: {amount_text(item.quantity, item.unit)}"
            for item in order.items
        ]
        lines.append(_cash(order))
    return "\n".join(lines)


def not_courier(tg_user_id: int) -> str:
    return f"Siz kuryer sifatida qo‘shilmagansiz. Rahbarga ushbu ID raqamni bering: {tg_user_id}"
