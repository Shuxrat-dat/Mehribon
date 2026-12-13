"""Раздел «To‘lovlar»: сводка, таблица попыток оплаты, карточка, возврат, проверка QR, настройки.

Ключи провайдеров здесь не показываются и не меняются: они только в .env на сервере.
"""

import csv
import io
from datetime import date, datetime, time, timedelta
from urllib.parse import urlencode

import anyio
from sqladmin import BaseView, expose
from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import async_sessionmaker
from starlette.datastructures import UploadFile
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from app import business
from app.admin.images import MAX_BYTES, save_product_image
from app.config import get_settings
from app.db.models import (
    Order,
    Payment,
    PaymentAuditLog,
    PaymentProvider,
    PaymentStatus,
    PaymentWebhookLog,
    Refund,
)
from app.services import payments
from app.services.payments.core import QR_PROVIDERS

STATUS_LABELS = {
    PaymentStatus.CREATED: ("Yaratilgan", "secondary"),
    PaymentStatus.PENDING: ("Kutilmoqda", "yellow"),
    PaymentStatus.SUCCESS: ("To‘langan", "green"),
    PaymentStatus.FAILED: ("Muvaffaqiyatsiz", "red"),
    PaymentStatus.CANCELLED: ("Bekor qilingan", "secondary"),
    PaymentStatus.REFUNDED: ("Qaytarilgan", "purple"),
}
PROVIDERS = {"click": "Click", "payme": "Payme", "paynet": "Paynet", "uzum": "Uzum Bank"}
PROVIDERS |= {"card": "Visa / Mastercard (Uzum)", "qr": "Statik QR (qo‘lda)"}
LIMIT = 200


def _day(text: str) -> date | None:
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _filters(request: Request) -> dict:
    params = request.query_params
    return {
        "q": params.get("q", "").strip()[:64],
        "provider": params.get("provider", "") if params.get("provider") in PROVIDERS else "",
        "status": params.get("status", "") if params.get("status") in PaymentStatus else "",
        "start": _day(params.get("start", "")),
        "end": _day(params.get("end", "")),
    }


def _query(filters: dict) -> Select:
    query = select(Payment).join(Order).order_by(Payment.id.desc())
    if filters["q"]:
        number = int(filters["q"]) if filters["q"].isdigit() else -1
        query = query.where(
            or_(
                Payment.order_id == number,
                Payment.id == number,
                Payment.provider_txn_id == filters["q"],
            )
        )
    if filters["provider"]:
        query = query.where(Payment.provider == filters["provider"])
    if filters["status"]:
        query = query.where(Payment.status == filters["status"])
    if filters["start"]:
        start = datetime.combine(filters["start"], time(0), business.TASHKENT)
        query = query.where(Payment.created_at >= start)
    if filters["end"]:
        end = datetime.combine(filters["end"], time(0), business.TASHKENT) + timedelta(days=1)
        query = query.where(Payment.created_at < end)
    return query


async def dashboard(session) -> dict:
    paid = Payment.status == PaymentStatus.SUCCESS
    today = datetime.combine(datetime.now(business.TASHKENT).date(), time(0), business.TASHKENT)
    week = today - timedelta(days=today.weekday())
    month = today.replace(day=1)

    async def revenue(since: datetime) -> int:
        total = await session.scalar(
            select(func.coalesce(func.sum(Payment.amount), 0)).where(paid, Payment.paid_at >= since)
        )
        return total // 100

    counts = dict(
        (await session.execute(select(Payment.status, func.count()).group_by(Payment.status))).all()
    )
    by_provider = (
        await session.execute(
            select(Payment.method, func.count(), func.coalesce(func.sum(Payment.amount), 0))
            .where(paid)
            .group_by(Payment.method)
            .order_by(func.sum(Payment.amount).desc())
        )
    ).all()
    return {
        "total": sum(amount for _, _, amount in by_provider) // 100,
        "success": counts.get(PaymentStatus.SUCCESS, 0),
        "failed": counts.get(PaymentStatus.FAILED, 0) + counts.get(PaymentStatus.CANCELLED, 0),
        "pending": counts.get(PaymentStatus.PENDING, 0) + counts.get(PaymentStatus.CREATED, 0),
        "refunded": counts.get(PaymentStatus.REFUNDED, 0),
        "by_provider": [(method, count, amount // 100) for method, count, amount in by_provider],
        "today": await revenue(today),
        "week": await revenue(week),
        "month": await revenue(month),
    }


def _admin(request: Request) -> str:
    return str(request.session.get("user_id", "admin"))


class PaymentsView(BaseView):
    name = "To‘lovlar"
    icon = "fa-solid fa-credit-card"
    sessions: async_sessionmaker  # задаётся при сборке приложения

    async def _render(self, request: Request, template: str, **context) -> Response:
        context |= {
            "statuses": STATUS_LABELS,
            "providers": PROVIDERS,
            "methods": payments.METHODS,
            "money": business.money,
            "tz": business.TASHKENT,
        }
        response = await self.templates.TemplateResponse(request, template, context)
        response.headers["Cache-Control"] = "no-store"
        return response

    @expose("/payments/export.csv", methods=["GET"])
    async def payment_export(self, request: Request) -> Response:
        async with self.sessions() as session:
            rows = (await session.scalars(_query(_filters(request)))).all()
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            ["ID", "Buyurtma", "Mijoz", "Telefon", "Summa", "Valyuta", "Usul", "Provayder"]
            + ["Holat", "Sana", "To‘langan", "Tashqi ID"]
        )
        for payment in rows:
            paid_at = payment.paid_at.astimezone(business.TASHKENT) if payment.paid_at else None
            writer.writerow(
                [
                    payment.id,
                    payment.order_id,
                    payment.order.customer_name,
                    payment.order.phone,
                    f"{payment.amount // 100}.{payment.amount % 100:02d}",
                    payment.currency,
                    payment.method,
                    payment.provider,
                    payment.status.value,
                    payment.created_at.astimezone(business.TASHKENT).strftime("%Y-%m-%d %H:%M"),
                    paid_at.strftime("%Y-%m-%d %H:%M") if paid_at else "",
                    payment.provider_txn_id or "",
                ]
            )
        # BOM: Excel открывает узбекские буквы без кракозябр
        return Response(
            "﻿" + buffer.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="tolovlar.csv"',
                "Cache-Control": "no-store",
            },
        )

    @expose("/payments/{payment_id:int}", methods=["GET"])
    async def payment_detail(self, request: Request) -> Response:
        payment_id = request.path_params["payment_id"]
        async with self.sessions() as session:
            payment = await session.get(Payment, payment_id)
            if payment is None:
                return Response("Topilmadi", status_code=404)
            audit = (
                await session.scalars(
                    select(PaymentAuditLog)
                    .where(PaymentAuditLog.order_id == payment.order_id)
                    .order_by(PaymentAuditLog.id)
                )
            ).all()
            hooks = (
                await session.scalars(
                    select(PaymentWebhookLog)
                    .where(PaymentWebhookLog.payment_id == payment.id)
                    .order_by(PaymentWebhookLog.id)
                )
            ).all()
            refunds = (
                await session.scalars(select(Refund).where(Refund.payment_id == payment.id))
            ).all()
        adapter = payments.ADAPTERS.get(payment.provider)
        return await self._render(
            request,
            "payment.html",
            title=f"To‘lov #{payment.id}",
            payment=payment,
            audit=audit,
            hooks=hooks,
            refunds=refunds,
            message=request.query_params.get("message", "")[:300],
            refund_note=adapter.refund_note if adapter else "",
            can_check=payment.provider in ("uzum", "card") and bool(payment.provider_txn_id),
        )

    @expose("/payments/{payment_id:int}/action", methods=["POST"])
    async def payment_action(self, request: Request) -> Response:
        payment_id = request.path_params["payment_id"]
        action = str((await request.form()).get("action", ""))
        settings, admin = get_settings(), _admin(request)
        async with self.sessions() as session:
            try:
                message = await self._act(session, action, payment_id, admin, settings)
            except payments.PaymentError as error:
                message = str(error)
        url = request.url_for("admin:view-payment_detail", payment_id=payment_id)
        return RedirectResponse(f"{url}?{urlencode({'message': message})}", status_code=303)

    async def _act(self, session, action: str, payment_id: int, admin: str, settings) -> str:
        if action == "refund":
            refund = await payments.refund(session, payment_id, admin, settings)
            if refund.status == "success":
                return "Pul qaytarildi"
            return "Qaytarish so‘raldi: provayder tasdiqlashini kuting"
        if action in ("approve", "reject"):
            await payments.decide_manual(session, payment_id, admin, action == "approve")
            return "To‘lov tasdiqlandi" if action == "approve" else "To‘lov rad etildi"
        if action == "check":
            payment = await session.get(Payment, payment_id, with_for_update=True)
            if payment is None or payment.provider not in ("uzum", "card"):
                raise payments.PaymentError("Bu to‘lovni tekshirib bo‘lmaydi")
            await payments.ADAPTERS[payment.provider].check(session, payment, settings)
            await session.commit()
            return f"Holat: {STATUS_LABELS[payment.status][0]}"
        return "Noma’lum amal"

    @expose("/payments/settings", methods=["GET", "POST"])
    async def payment_settings(self, request: Request) -> Response:
        settings = get_settings()
        message = ""
        async with self.sessions() as session:
            if request.method == "POST":
                message = await self._save_provider(session, request, settings)
            rows = (
                await session.scalars(select(PaymentProvider).order_by(PaymentProvider.code))
            ).all()
        providers = [
            {
                "row": row,
                "title": PROVIDERS.get(row.code, row.code),
                "connected": payments.ADAPTERS[row.code].configured(settings),
                "live": payments.is_live(settings, row.code),
                "qr": row.code in QR_PROVIDERS,
            }
            for row in rows
        ]
        return await self._render(
            request,
            "payment_settings.html",
            title="To‘lov sozlamalari",
            items=providers,
            message=message,
            callback_base=settings.site_url or str(request.base_url).rstrip("/"),
        )

    async def _save_provider(self, session, request: Request, settings) -> str:
        form = await request.form()
        row = await session.get(PaymentProvider, str(form.get("code", "")))
        if row is None:
            return "Provayder topilmadi"
        row.is_enabled = form.get("is_enabled") == "on"
        message = "Saqlandi"
        upload = form.get("qr_image")
        if row.code in QR_PROVIDERS and isinstance(upload, UploadFile) and upload.filename:
            data = await upload.read(MAX_BYTES + 1)
            try:
                row.qr_image = await anyio.to_thread.run_sync(
                    save_product_image, data, settings.media_dir
                )
            except ValueError as error:
                message = str(error)
        if form.get("remove_qr") == "on":
            row.qr_image = None
        await payments.core.audit(session, 0, _admin(request), "provider_settings", detail=row.code)
        await session.commit()
        return message

    @expose("/payments", methods=["GET"])
    async def payments(self, request: Request) -> Response:
        filters = _filters(request)
        async with self.sessions() as session:
            rows = (await session.scalars(_query(filters).limit(LIMIT))).all()
            stats = await dashboard(session)
        query = request.url.query
        export = str(request.url_for("admin:view-payment_export")) + (f"?{query}" if query else "")
        return await self._render(
            request,
            "payments.html",
            title="To‘lovlar",
            rows=rows,
            stats=stats,
            filters=filters,
            limit=LIMIT,
            export_url=export,
        )
