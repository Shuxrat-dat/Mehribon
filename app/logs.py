"""Логи без токенов и телефонов. Адреса и тексты клиентов в логи не пишутся вовсе."""

import logging
import re

_PATTERNS = [
    (re.compile(r"[0-9]{6,}:[A-Za-z0-9_-]{30,}"), "<token>"),
    (re.compile(r"\+?998(?:[\s()-]*[0-9]){9}"), "<phone>"),
]


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def setup_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
