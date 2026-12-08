"""Стоимость доставки по расстоянию от филиала по прямой."""

import math

from app import business
from app.db.models import Branch
from app.services.orders import InputError

BAD_POINT = "Xaritadagi nuqta noto‘g‘ri"


def parse_point(lat: str | float | None, lon: str | float | None) -> tuple[float, float] | None:
    """None, если точку не указали."""
    if lat in (None, "") and lon in (None, ""):
        return None
    try:
        point = float(lat), float(lon)
    except (TypeError, ValueError) as error:
        raise InputError(BAD_POINT) from error
    # сравнения отсекают и nan, и inf
    if not (-90 <= point[0] <= 90 and -180 <= point[1] <= 180):
        raise InputError(BAD_POINT)
    return round(point[0], 6), round(point[1], 6)


def distance_m(a: tuple[float, float], b: tuple[float, float]) -> int:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    half = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return round(2 * 6_371_000 * math.asin(math.sqrt(half)))


def fee(meters: int) -> int:
    extra_km = math.ceil(max(0, meters - business.DELIVERY_BASE_M) / 1000)
    return business.DELIVERY_BASE_FEE + extra_km * business.DELIVERY_KM_FEE


def quote(branch: Branch, point: tuple[float, float] | None) -> tuple[int, int] | None:
    """(метры, сумма) или None, если посчитать нечем: тогда цену называет оператор."""
    if point is None or branch.lat is None or branch.lon is None:
        return None
    meters = distance_m((branch.lat, branch.lon), point)
    if meters > business.DELIVERY_MAX_M:
        raise InputError(
            f"Bu manzil yetkazib berish hududidan tashqarida: {meters / 1000:.1f} km, "
            f"ko‘pi bilan {business.DELIVERY_MAX_M // 1000} km"
        )
    return meters, fee(meters)
