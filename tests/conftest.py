import asyncio
import os
import sys
import tempfile

import pytest
from argon2 import PasswordHasher
from dotenv import dotenv_values
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import create_async_engine

TEST_PASSWORD = "test-only-password"
TEST_DB = "mehribon_test"

# Тесты всегда работают в отдельной базе: основную они не трогают
_source = os.environ.get("DATABASE_URL") or dotenv_values(".env")["DATABASE_URL"]
_main_url = make_url(_source)
_test_url = _main_url.set(database=TEST_DB)

os.environ.update(
    DATABASE_URL=_test_url.render_as_string(hide_password=False),
    SECRET_KEY="test-secret-key-test-secret-key-test",
    ADMIN_USERNAME="admin",
    ADMIN_PASSWORD_HASH=PasswordHasher().hash(TEST_PASSWORD),
    COOKIE_SECURE="true",
    MEDIA_DIR=tempfile.mkdtemp(prefix="mehribon-media-"),
)


@pytest.fixture(scope="session")
async def database():
    admin_engine = create_async_engine(
        _main_url.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    async with admin_engine.connect() as connection:
        await connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
        await connection.execute(text(f"CREATE DATABASE {TEST_DB}"))
    await admin_engine.dispose()

    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "alembic", "upgrade", "head"
    )
    assert await process.wait() == 0, "миграция не применилась"


@pytest.fixture(scope="session")
def dispatcher():
    # один на весь прогон: роутеры aiogram нельзя подключить дважды
    from app.bot.main import build_dispatcher

    return build_dispatcher()


@pytest.fixture
async def session_maker(database):
    from app.db.base import make_engine, make_session_maker

    engine = make_engine()
    async with engine.begin() as connection:
        await connection.execute(
            text(
                "TRUNCATE order_items, orders, couriers, branches, products, categories, "
                "reviews, closed_days, banners, promo_codes, payments, refunds, "
                "payment_webhook_logs, payment_audit_logs RESTART IDENTITY CASCADE"
            )
        )
        # настройки сайта — как после миграции
        await connection.execute(
            text("UPDATE site_settings SET theme = 'new_year', day_limit = NULL")
        )
        # филиал с id=1 нужен любому заказу
        await connection.execute(
            text(
                "INSERT INTO branches (name, address, phone, open_hour, close_hour, "
                "sort_order, is_active) VALUES ('DEMO filial', 'DEMO manzil', "
                "'+998000000000', 11, 23, 0, true)"
            )
        )
    yield make_session_maker(engine)
    await engine.dispose()
