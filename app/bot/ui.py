"""Тексты (узбекский, латиница) и клавиатуры.

Без parse_mode: жирный текст собирается через aiogram.utils.formatting (entities),
поэтому имя товара или надпись клиента не может сломать сообщение.
"""

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)
from aiogram.utils.formatting import Bold, Text

from app import business
from app.business import TASHKENT, money
from app.db.models import DeliveryType, Order, OrderStatus, PaymentState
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
CONTACT = "📞 Aloqa"
SEND_LOCATION = "📍 Joylashuvni yuborish"
NO_LOCATION = "Joylashuvsiz davom etish"
EMPTY_CART = "Savat bo‘sh."

WELCOME = Text(
    Bold("🎂 Mehribon Boutique Cafe"),
    "\nShirinliklar olamiga xush kelibsiz!\n\n",
    "Tort, pirojniy va sovg‘alarni shu yerdan buyurtma qiling — ",
    "biz tayyorlab, vaqtida yetkazamiz.\n\n",
    f"🕗 Har kuni {business.HOURS_TEXT}\n📞 {business.PHONE_TEXT}",
)
CONTACTS = Text(
    Bold("📞 Biz bilan bog‘laning"),
    f"\n\n📍 {business.ADDRESS}\n🕗 Har kuni {business.HOURS_TEXT}\n",
    f"☎️ {business.PHONE_TEXT}\n\nSavollar bo‘lsa, qo‘ng‘iroq qiling yoki shu yerga yozing.",
)
CHOOSE_CATEGORY = "🍰 Bugun nima tanlaymiz? Kategoriyani tanlang:"

# цвет кнопки (Bot API 9.4): зелёная — главное действие, красная — отказ
GREEN, RED, BLUE = "success", "danger", "primary"

# эмодзи категории по началу её названия; незнакомая категория получает торт
CATEGORY_ICONS = {
    "tort": "🎂",
    "qulupnay": "🍓",
    "shokolad": "🍫",
    "pirojn": "🧁",
    "chizkeyk": "🍰",
    "kek": "🧁",
    "pechen": "🍪",
    "makaron": "🍬",
    "pirog": "🥧",
    "ichimlik": "🥤",
    "shirinlik": "🍭",
    "sovg": "🎁",
}


def category_icon(name: str) -> str:
    lower = name.lower()
    return next((icon for key, icon in CATEGORY_ICONS.items() if key in lower), "🍰")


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
    keyboard = [
        [KeyboardButton(text=MENU, style=BLUE), KeyboardButton(text=CART, style=GREEN)],
        [KeyboardButton(text=CONTACT)],
    ]
    return ReplyKeyboardMarkup(
        keyboard=keyboard, resize_keyboard=True, input_field_placeholder="Menyudan tanlang 👇"
    )


def inline(rows: list[list[tuple]]) -> InlineKeyboardMarkup:
    """Кнопка: (текст, callback_data) или (текст, callback_data, цвет)."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=item[0], callback_data=item[1], style=item[2])
                if len(item) > 2
                else InlineKeyboardButton(text=item[0], callback_data=item[1])
                for item in row
            ]
            for row in rows
        ]
    )


def links() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📍 Xaritada ochish", url=business.MAP_URL, style=BLUE)],
            [
                InlineKeyboardButton(text="📸 Instagram", url=business.INSTAGRAM_URL),
                InlineKeyboardButton(text="📣 Kanal", url=business.TELEGRAM_CHANNEL_URL),
            ],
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
        + f"Jami: {money(order.total_price)}\n"
        + payment_line(order)
    )


PAYMENT_LABELS = {
    PaymentState.CASH: "naqd, olganda",
    PaymentState.PENDING: "onlayn, kutilmoqda",
    PaymentState.AWAITING_MANUAL: "⏳ QR, pul tushganini admin tekshirsin",
    PaymentState.PAID: "✅ to‘langan",
    PaymentState.REFUNDED: "↩️ qaytarilgan",
}


def payment_line(order: Order) -> str:
    method = "" if order.payment_method == "cash" else f"{order.payment_method.title()}, "
    return f"To‘lov: {method}{PAYMENT_LABELS[order.payment_state]}"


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
        return inline(
            [[("✅ Принять", f"o:a:{order.id}", GREEN), ("❌ Отклонить", f"o:r:{order.id}", RED)]]
        )
    if order.status == OrderStatus.ACCEPTED:
        return inline([[("👨‍🍳 Готовится", f"o:p:{order.id}", BLUE)]])
    if order.status == OrderStatus.PREPARING:
        return inline([[("📦 Готов", f"o:g:{order.id}", BLUE)]])
    if order.status in (OrderStatus.READY, OrderStatus.DELIVERING):
        pickup = order.delivery_type == DeliveryType.PICKUP
        return inline([[("🏁 Выдан" if pickup else "🏁 Доставлен", f"o:d:{order.id}", GREEN)]])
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
    if order.payment_state == PaymentState.PAID:
        return "To‘langan onlayn: pul olinmaydi"
    if order.payment_state == PaymentState.AWAITING_MANUAL:
        return "To‘lov tekshirilmoqda: pul olishdan oldin admin bilan aniqlang"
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
        lines += [
            f"• {item.product_name}: {amount_text(item.quantity, item.unit)}"
            for item in order.items
        ]
        lines.append(_cash(order))
    return "\n".join(lines)


def not_courier(tg_user_id: int) -> str:
    return f"Siz kuryer sifatida qo‘shilmagansiz. Rahbarga ushbu ID raqamni bering: {tg_user_id}"
