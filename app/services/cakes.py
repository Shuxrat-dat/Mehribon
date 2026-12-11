"""Торт из 3D-конструктора: что можно выбрать, сколько стоит и как это описать кондитеру.

Дизайн приходит из браузера, поэтому проверяется целиком, а цена считается только здесь.
"""

import math
import re
from collections import Counter

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import CakeOption, Product
from app.services.orders import InputError, clean_text

KINDS = {
    "shape": "Shakl",
    "size": "Diametr",
    "tiers": "Qavatlar",
    "color": "Rang",
    "coating": "Qoplama",
    "candle": "Sham",
    "item": "Bezak",
    "position": "Yozuv joyi",
    "font": "Shrift",
}
# только для этих ключей в static/customize.js есть 3D-модель
MODELS = {
    "shape": ("round", "square", "heart"),
    "tiers": ("1", "2", "3"),
    "coating": ("smooth", "buttercream", "glaze", "drip", "ruffled", "textured"),
    "candle": ("plain", "gold", "silver", "color", "digit", "star", "heart"),
    "item": (
        *("strawberry", "raspberry", "blueberry", "cherry", "kiwi", "banana"),
        *("ball", "curl", "choco_heart", "shard"),
        *("flower", "pearls", "sprinkles", "macaron", "rosette", "leaf", "topper"),
    ),
    "position": ("center", "edge", "side", "diagonal", "curved", "plaque"),
}
HEX = r"#[0-9a-f]{6}"
MAX_CANDLES = 30
MAX_ITEMS = 60
MAX_TEXT = 40
MAX_SUMMARY = 320

Options = dict[tuple[str, str], CakeOption]


def valid_key(kind: str, key: str) -> bool:
    if kind in MODELS:
        return key in MODELS[kind]
    if kind == "color":
        return key == "custom" or bool(re.fullmatch(HEX, key))
    if kind == "size":
        return bool(re.fullmatch(r"[0-9]{2}", key)) and 10 <= int(key) <= 40
    # имя семейства из Google Fonts
    return kind == "font" and bool(re.fullmatch(r"[A-Za-z0-9 ]{1,40}", key))


async def load_options(session: AsyncSession) -> Options:
    """Только то, что кондитеры сейчас могут изготовить."""
    result = await session.scalars(
        select(CakeOption)
        .where(CakeOption.is_active)
        .order_by(CakeOption.sort_order, CakeOption.id)
    )
    return {(option.kind, option.key): option for option in result}


def _need(options: Options, kind: str, key: object) -> str:
    if (kind, str(key)) not in options:
        raise InputError(f"{KINDS[kind]}: bu tanlov hozir mavjud emas. Boshqasini tanlang.")
    return str(key)


def _hex(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(HEX, value):
        raise ValueError
    return value


def _num(value: object, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError
    if not (math.isfinite(value) and low <= value <= high):
        raise ValueError
    return value


def _color(options: Options, value: object) -> str:
    """Цвет из палитры или свой, если «свой цвет» разрешён."""
    value = _hex(value)
    if ("color", value) not in options:
        _need(options, "color", "custom")
    return value


def clean(raw: object, options: Options) -> dict:
    """Проверенный дизайн: только известные поля и доступные сейчас элементы."""
    try:
        candles, items, text = raw["candles"], raw["items"], raw["text"]
        if len(candles) > MAX_CANDLES or len(items) > MAX_ITEMS:
            raise InputError("Sham yoki bezaklar juda ko‘p")
        design = {
            "shape": _need(options, "shape", raw["shape"]),
            "size": int(_need(options, "size", raw["size"])),
            "tiers": int(_need(options, "tiers", raw["tiers"])),
            "height": _num(raw["height"], 7, 15),
            "color": _color(options, raw["color"]),
            "coating": _need(options, "coating", raw["coating"]),
            "glaze": _hex(raw["glaze"]),
            "candles": [
                {
                    "type": _need(options, "candle", item["type"]),
                    "color": _hex(item["color"]),
                    "height": _num(item["height"], 3, 9),
                    "digit": str(int(_num(int(item["digit"]), 0, 9))),
                    "x": _num(item["x"], -1.5, 1.5),
                    "z": _num(item["z"], -1.5, 1.5),
                }
                for item in candles
            ],
            "items": [
                {
                    "type": _need(options, "item", item["type"]),
                    "rot": _num(item["rot"], -1000, 1000),
                    "scale": _num(item["scale"], 0.5, 2),
                    "x": _num(item["x"], -1.5, 1.5),
                    "z": _num(item["z"], -1.5, 1.5),
                }
                for item in items
            ],
        }
        if design["coating"] in ("glaze", "drip"):
            _color(options, design["glaze"])
        value = text["value"].strip()
        value = clean_text(value, 1, MAX_TEXT) if value else ""
        if text["align"] not in ("left", "center", "right"):
            raise ValueError
        design["text"] = {
            "value": value,
            "pos": _need(options, "position", text["pos"]) if value else "center",
            "font": _need(options, "font", text["font"]) if value else "Great Vibes",
            "color": _hex(text["color"]),
            "size": _num(text["size"], 40, 160),
            "bold": text["bold"] is True,
            "slant": _num(text["slant"], -20, 20),
            "align": text["align"],
            "spacing": _num(text["spacing"], 0, 20),
            "outline": _hex(text["outline"]) if text["outline"] else "",
            "plaque": _hex(text["plaque"]),
        }
    except InputError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise InputError("Dizayn ma’lumoti buzilgan. Sahifani yangilang.") from error
    return design


def quote(design: dict, product: Product, options: Options) -> list[tuple[str, int]]:
    """Строки расчёта; цена торта это их сумма. Дизайн должен быть уже проверен clean()."""

    def price(kind: str, key: object) -> int:
        return options[kind, str(key)].price

    color = design["color"] if ("color", design["color"]) in options else "custom"
    text = design["text"]
    rows = [
        ("Asosiy tort", product.price),
        ("Shakl", price("shape", design["shape"])),
        ("Diametr", price("size", design["size"])),
        ("Qavatlar", price("tiers", design["tiers"])),
        ("Rang", price("color", color)),
        ("Qoplama", price("coating", design["coating"])),
        ("Shamlar", sum(price("candle", item["type"]) for item in design["candles"])),
        ("Bezaklar", sum(price("item", item["type"]) for item in design["items"])),
        (
            "Yozuv",
            price("position", text["pos"]) + price("font", text["font"]) if text["value"] else 0,
        ),
    ]
    return [(name, amount) for name, amount in rows if amount]


def summary(design: dict, options: Options) -> str:
    """Описание для кондитера: попадает в заказ и в сообщение группе."""

    def name(kind: str, key: object) -> str:
        option = options.get((kind, str(key)))
        return option.name if option else str(key)

    def counted(kind: str, entries: list[dict]) -> str:
        return ", ".join(
            f"{name(kind, key)} × {count}"
            for key, count in Counter(entry["type"] for entry in entries).items()
        )

    parts = [
        f"{name('shape', design['shape'])}, {name('size', design['size'])}, "
        f"{name('tiers', design['tiers'])}, balandligi {design['height']:g} sm",
        f"Rang: {name('color', design['color'])}",
        f"Qoplama: {name('coating', design['coating'])}",
    ]
    digits = " ".join(item["digit"] for item in design["candles"] if item["type"] == "digit")
    if design["candles"]:
        parts.append(f"Shamlar: {counted('candle', design['candles'])}")
    if digits:
        parts.append(f"Raqamlar: {digits}")
    text = design["text"]
    if text["value"]:
        parts.append(f"Yozuv: «{text['value']}» ({name('position', text['pos'])})")
    # украшения в конце: если описание длинное, обрежется только их список
    if design["items"]:
        parts.append(f"Bezaklar: {counted('item', design['items'])}")
    result = "; ".join(parts)
    return result if len(result) <= MAX_SUMMARY else f"{result[: MAX_SUMMARY - 1]}…"
