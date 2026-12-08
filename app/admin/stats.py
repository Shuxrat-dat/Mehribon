from datetime import datetime

from sqladmin import BaseView, expose
from sqlalchemy.ext.asyncio import async_sessionmaker
from starlette.requests import Request
from starlette.responses import Response

from app import business
from app.admin.views import UZ
from app.db.models import OrderStatus
from app.services import stats


class StatsView(BaseView):
    name = "Statistika"
    icon = "fa-solid fa-chart-column"
    sessions: async_sessionmaker  # задаётся при сборке приложения

    # фильтры идут через POST: телефон из поиска не должен попасть в адрес и в логи
    @expose("/stats", methods=["GET", "POST"])
    async def stats(self, request: Request) -> Response:
        form = await request.form() if request.method == "POST" else {}
        filters = stats.parse_filters(form, datetime.now(business.TASHKENT).date())
        async with self.sessions() as session:
            if form.get("action") == "export":
                name = f"buyurtmalar_{filters.date_from}_{filters.date_to}.csv"
                return Response(
                    await stats.export_csv(session, filters, UZ),
                    media_type="text/csv; charset=utf-8",
                    headers={
                        "Content-Disposition": f'attachment; filename="{name}"',
                        "Cache-Control": "no-store",
                    },
                )
            page = str(form.get("page", "1"))
            page = max(int(page), 1) if page.isdecimal() and len(page) < 7 else 1
            orders, total = await stats.history(session, filters, page)
            context = {
                "title": "Statistika",
                "filters": filters,
                "summary": await stats.summary(session, filters),
                "branches": await stats.branch_names(session),
                "statuses": [(status.value, UZ[status]) for status in OrderStatus],
                "orders": orders,
                "total": total,
                "page": page,
                "pages": max((total - 1) // stats.PAGE_SIZE + 1, 1),
                "labels": UZ,
                "money": business.money,
                "tz": business.TASHKENT,
            }
        response = await self.templates.TemplateResponse(request, "stats.html", context)
        response.headers["Cache-Control"] = "no-store"
        return response
