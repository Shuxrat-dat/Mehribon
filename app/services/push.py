"""Push-уведомления курьерам о готовом заказе (Web Push, ключи VAPID из .env)."""

import asyncio
import json
import logging

from pywebpush import WebPushException, webpush
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import get_settings
from app.db.models import PushSubscription

logger = logging.getLogger(__name__)

TTL_SECONDS = 15 * 60  # устаревший заказ курьеру уже не нужен


def _send(subscription: PushSubscription, payload: str) -> int | None:
    """None: доставлено; число: код ответа push-сервиса, если он отказал."""
    settings = get_settings()
    try:
        webpush(
            subscription_info={
                "endpoint": subscription.endpoint,
                "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
            },
            data=payload,
            vapid_private_key=settings.vapid_private_key.get_secret_value(),
            vapid_claims={"sub": settings.vapid_subject or "mailto:admin@example.com"},
            ttl=TTL_SECONDS,
        )
    except WebPushException as error:
        return error.response.status_code if error.response is not None else 0
    except Exception:  # noqa: BLE001  # сеть или ключ: уведомление не должно ронять бота
        return 0
    return None


async def notify_couriers(
    session_maker: async_sessionmaker, courier_ids: list[int], title: str, body: str
) -> None:
    """Без телефонов и адресов: текст видно на заблокированном экране."""
    if not courier_ids or not get_settings().push_enabled:
        return
    async with session_maker() as session:
        subscriptions = (
            await session.scalars(
                select(PushSubscription).where(PushSubscription.courier_id.in_(courier_ids))
            )
        ).all()
    payload = json.dumps({"title": title, "body": body, "url": "/courier"})
    dead = []
    for subscription in subscriptions:
        code = await asyncio.to_thread(_send, subscription, payload)
        if code in (404, 410):
            dead.append(subscription.id)  # браузер отписался или подписка устарела
        elif code is not None:
            logger.error("Push не доставлен курьеру: код %s", code)
    if dead:
        async with session_maker() as session:
            await session.execute(delete(PushSubscription).where(PushSubscription.id.in_(dead)))
            await session.commit()
