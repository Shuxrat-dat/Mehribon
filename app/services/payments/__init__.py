"""Онлайн-оплата. Новый провайдер: адаптер-подкласс core.Adapter и одна строка в ADAPTERS."""

from app.services.payments import core
from app.services.payments.click import ClickAdapter
from app.services.payments.core import (
    ADAPTERS,
    METHODS,
    NotSupported,
    PaymentError,
    claim_manual,
    decide_manual,
    is_live,
    options,
    refund,
    start,
)
from app.services.payments.payme import PaymeAdapter
from app.services.payments.paynet import PaynetAdapter
from app.services.payments.uzum import UzumAdapter

ADAPTERS.update(
    click=ClickAdapter(),
    payme=PaymeAdapter(),
    paynet=PaynetAdapter(),
    uzum=UzumAdapter("uzum", "Uzum Bank"),
    card=UzumAdapter("card", "Visa / Mastercard"),
)

__all__ = [
    "ADAPTERS",
    "METHODS",
    "NotSupported",
    "PaymentError",
    "claim_manual",
    "core",
    "decide_manual",
    "is_live",
    "options",
    "refund",
    "start",
]
