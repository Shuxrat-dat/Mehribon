"""Данные кафе и правила заказа. Общие для сайта и бота."""

from zoneinfo import ZoneInfo

TASHKENT = ZoneInfo("Asia/Tashkent")

PHONE = "+998870878282"
PHONE_TEXT = "+998 87 087 82 82"
ADDRESS = "Pastdarg‘om tumani, Juma shahri"
# точной точки кафе пока нет: ссылка открывает поиск по городу
MAP_URL = "https://www.google.com/maps/search/?api=1&query=Juma+shahri+Pastdargom+tumani"

INSTAGRAM_URL = "https://www.instagram.com/mehribon_boutique_cafe/"
TELEGRAM_CHANNEL_URL = "https://t.me/MehribonShirinliklari"
# последние ролики для карусели «Biz haqimizda», новые первыми (код из ссылки /reel/<код>/)
INSTAGRAM_REELS = (
    "DgxsSE0N6g8", "DgxKIatNqwC", "Dgw9-KIPatk", "Dguc_vCNlMi", "DgrFhTMqCy8",
    "Dgp8g1bRX5Q", "Dgfi3xqt495", "DgcDLhhNCBA", "DgZ5KSYtq5S", "DgYAGpRtIPs",
)

OPEN_HOUR = 8
CLOSE_HOUR = 23
HOURS_TEXT = f"{OPEN_HOUR}:00–{CLOSE_HOUR}:00"

# DEMO-правила, заказчик может их изменить
MIN_LEAD_HOURS = 24
MAX_DAYS_AHEAD = 30
MIN_GRAMS = 1000
STEP_GRAMS = 500
MAX_GRAMS = 20_000
MAX_PIECES = 100
MAX_INSCRIPTION = 100
DELIVERY_BASE_FEE = 10_000  # до DELIVERY_BASE_M метров
DELIVERY_BASE_M = 2_000
DELIVERY_KM_FEE = 3_000  # за каждый начатый километр сверх
DELIVERY_MAX_M = 10_000
MAX_CART_LINES = 10  # больше не поместится в одно сообщение Telegram

# новогодняя акция: критерии участия напишет владелец, по строке на пункт
# рисунки для категорий, в которых ещё нет товаров с фото (app/web/static/img/cat/)
CATEGORY_PICTURES = {
    "Makaronlar": "makaron",
    "Chizkeyklar": "chizkeyk",
    "Piroglar": "pirog",
    "Keklar": "kek",
    "Pechenyelar": "pechenye",
    "Shirinliklar": "shirinlik",
}

# новогоднее оформление сайта: False убирает его целиком
NEW_YEAR_THEME = True
# другое праздничное оформление: "navruz", "ramazon", "8mart" или "" (выключено)
SEASON_THEME = ""

# поводы: ключ в адресе каталога → название; у товара отмечаются в админке
OCCASIONS = {
    "tugilgan-kun": "Tug‘ilgan kun",
    "toy": "To‘y",
    "bolalar": "Bolalar uchun",
    "sovga": "Sovg‘a",
}

# отзывы на главной: только настоящие, присланные владельцем; пока тестовые
REVIEWS = (
    ("DEMO mijoz", "DEMO: bu yerda haqiqiy mijozning fikri bo‘ladi."),
    ("DEMO mijoz", "DEMO: egasi yuborgan sharhlar shu kartalarda ko‘rinadi."),
    ("DEMO mijoz", "DEMO: sharh matni tez orada qo‘shiladi."),
)

PROMO_RULES =("DEMO: shartlar tez orada e‘lon qilinadi",)


def money(value: int) -> str:
    return f"{value:,}".replace(",", " ") + " so‘m"


def unit_label(unit: str) -> str:
    return "kg" if unit == "kg" else "dona"
