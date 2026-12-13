"""Запуск бота: python -m app.bot.main"""

import asyncio
import logging
from datetime import timedelta

from aiogram import Bot, Dispatcher
from aiogram.filters import ExceptionTypeFilter
from aiogram.fsm.storage.memory import MemoryStorage, SimpleEventIsolation
from aiogram.types import BotCommand
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import selectinload

from app.bot import courier, handlers
from app.config import get_settings
from app.db.base import make_engine, make_session_maker
from app.db.models import Order, OrderStatus, PaymentState
from app.logs import setup_logging
from app.services.orders import InputError

logger = logging.getLogger(__name__)

RETRY_SECONDS = 10


def build_dispatcher() -> Dispatcher:
    """Вызывается один раз за процесс: роутеры нельзя подключить дважды."""
    # SimpleEventIsolation: сообщения одного клиента обрабатываются по очереди
    dispatcher = Dispatcher(storage=MemoryStorage(), events_isolation=SimpleEventIsolation())
    dispatcher.errors.register(handlers.on_input_error, ExceptionTypeFilter(InputError))
    dispatcher.errors.register(handlers.on_error)
    # курьер раньше клиента: у клиента есть обработчик «всё остальное»
    dispatcher.include_routers(handlers.admins, courier.router, handlers.customer)
    return dispatcher


async def resend_pending(bot: Bot, session_maker: async_sessionmaker, admin_group_id: int) -> None:
    """Отправляет заказы с сайта и досылает те, о которых группа админов не узнала."""
    async with session_maker() as session:
        pending = await session.scalars(
            select(Order)
            .options(selectinload(Order.items))
            .where(
                Order.status == OrderStatus.NEW,
                Order.admin_message_id.is_(None),
                # заказ с онлайн-оплатой уходит в группу только после оплаты
                Order.payment_state != PaymentState.PENDING,
                # свежие заказы из бота ещё отправляет обычный обработчик,
                # заказы с сайта кроме этого цикла отправить некому
                or_(
                    Order.tg_user_id.is_(None),
                    Order.created_at < func.now() - timedelta(minutes=2),
                ),
            )
            .order_by(Order.id)
            .limit(20)
        )
        orders = pending.all()
    for order in orders:
        await handlers.notify_admins(bot, session_maker, admin_group_id, order)


async def retry_loop(bot: Bot, session_maker: async_sessionmaker, admin_group_id: int) -> None:
    while True:
        try:
            await resend_pending(bot, session_maker, admin_group_id)
            await courier.sync_web_events(bot, session_maker, admin_group_id)
        except Exception as error:  # цикл не должен останавливаться из-за сбоя БД или сети
            logger.error("Повторная отправка не удалась: %s", type(error).__name__)
        await asyncio.sleep(RETRY_SECONDS)


async def main() -> None:
    setup_logging()
    settings = get_settings()
    token = settings.bot_token.get_secret_value()
    if not token or not settings.admin_group_id or not settings.admin_ids:
        raise SystemExit("Заполните в .env: BOT_TOKEN, ADMIN_GROUP_ID, ADMIN_TG_IDS")

    engine = make_engine()
    session_maker = make_session_maker(engine)
    bot = Bot(token)
    dispatcher = build_dispatcher()
    dispatcher["session_maker"] = session_maker
    dispatcher["media_dir"] = settings.media_dir
    dispatcher["admin_group_id"] = settings.admin_group_id
    dispatcher["admin_ids"] = settings.admin_ids

    retry = asyncio.create_task(retry_loop(bot, session_maker, settings.admin_group_id))
    try:
        await bot.delete_webhook()
        # кнопка «Menu» слева от поля ввода в Telegram
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="🏠 Bosh sahifa"),
                BotCommand(command="menu", description="📋 Menyu"),
                BotCommand(command="savat", description="🛒 Savat"),
                BotCommand(command="aloqa", description="📞 Aloqa"),
            ]
        )
        await dispatcher.start_polling(bot)
    finally:
        retry.cancel()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
