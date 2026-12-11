from datetime import datetime

import anyio
from argon2 import PasswordHasher
from markupsafe import Markup
from sqladmin import ModelView, expose
from sqladmin.fields import FileField
from sqlalchemy import func, select, update
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from wtforms import FloatField, PasswordField, SelectField, SelectMultipleField, TextAreaField
from wtforms.validators import Length, NumberRange, Optional, Regexp
from wtforms.widgets import CheckboxInput, ListWidget

from app.admin.images import MAX_BYTES, save_product_image, webp_path
from app.business import ALLERGENS, OCCASIONS, TASHKENT, money
from app.config import get_settings
from app.db.models import (
    Banner,
    Branch,
    CakeDesign,
    CakeOption,
    Category,
    ClosedDay,
    Courier,
    Order,
    Product,
    ProductVariant,
    PromoCode,
    Review,
    SiteSettings,
)
from app.services.cakes import KINDS, MODELS, valid_key

LOGIN_PATTERN = r"^[a-z0-9_.-]{3,30}$"
LOGIN_HINT = "Login: 3–30 ta kichik lotin harfi, raqam yoki _ . -"
MIN_PASSWORD = 10


def _local_time(model, name: str) -> str:
    value = getattr(model, name)
    return value.astimezone(TASHKENT).strftime("%d.%m.%Y %H:%M") if value else ""


UZ = {
    "piece": "dona",
    "kg": "kg",
    "pickup": "Olib ketish",
    "delivery": "Yetkazib berish",
    "new": "Yangi",
    "accepted": "Qabul qilindi",
    "rejected": "Rad etildi",
    "preparing": "Tayyorlanmoqda",
    "ready": "Tayyor",
    "delivering": "Yo‘lda",
    "done": "Bajarildi",
}


async def _take_photo(data: dict, request: Request) -> None:
    """Новое фото проверяется и сохраняется; галочка «очистить» убирает старое."""
    upload = data.pop("image_path", None)
    content = b""
    if isinstance(upload, UploadFile):
        content = await upload.read(MAX_BYTES + 1)
    if content:
        data["image_path"] = await anyio.to_thread.run_sync(
            save_product_image, content, get_settings().media_dir
        )
    elif (await request.form()).get("image_path_checkbox"):
        data["image_path"] = None


def _uz(model, name: str) -> str:
    return UZ[getattr(model, name)]


class CategoryAdmin(ModelView, model=Category):
    name = "Kategoriya"
    name_plural = "Kategoriyalar"
    can_export = False
    can_import = False
    column_list = [Category.name, Category.sort_order, Category.is_active]
    column_details_list = [Category.name, Category.sort_order, Category.is_active]
    column_default_sort = "sort_order"
    form_columns = [Category.name, Category.sort_order, Category.is_active]
    column_labels = {
        Category.name: "Nomi",
        Category.sort_order: "Tartib",
        Category.is_active: "Faol",
    }


def parse_variants(text: str) -> list[tuple[str, int]]:
    """Строки «Nomi = narx» → [(имя, цена)]. Ошибка видна владельцу над формой."""
    result: list[tuple[str, int]] = []
    for number, row in enumerate(text.splitlines(), 1):
        if not row.strip():
            continue
        name, sign, price = row.rpartition("=")
        name, price = name.strip(), price.replace(" ", "").strip()
        if not sign or not 1 <= len(name) <= 40 or not price.isdigit():
            raise ValueError(f"Variantlar, {number}-qator: «Nomi = narx» ko‘rinishida yozing")
        if not 1 <= int(price) <= 100_000_000:
            raise ValueError(f"Variantlar, {number}-qator: narx noto‘g‘ri")
        if name in dict(result):
            raise ValueError(f"Variantlar: «{name}» ikki marta yozilgan")
        result.append((name, int(price)))
    if len(result) > 10:
        raise ValueError("Ko‘pi bilan 10 ta variant")
    return result


def _variant(old: ProductVariant | None, name: str, price: int, place: int) -> ProductVariant:
    variant = old or ProductVariant(name=name)
    variant.price, variant.sort_order = price, place
    return variant


class ProductAdmin(ModelView, model=Product):
    name = "Mahsulot"
    name_plural = "Mahsulotlar"
    can_export = False
    can_import = False
    column_list = [
        Product.name,
        Product.category,
        Product.price,
        Product.unit,
        Product.is_hit,
        Product.is_active,
    ]
    column_searchable_list = [Product.name]
    column_default_sort = "sort_order"
    # список товаров: карточки по вкладкам категорий, порядок перетаскиванием
    list_template = "product_board.html"
    create_template = "product_create.html"
    edit_template = "product_edit.html"
    # место в категории задаётся на доске, вручную номер не вводится
    form_columns = [
        Product.category,
        Product.name,
        Product.description,
        Product.ingredients,
        Product.allergens,
        Product.price,
        Product.unit,
        Product.allows_inscription,
        Product.image_path,
        Product.is_hit,
        Product.occasions,
        Product.is_active,
    ]
    column_details_list = [
        Product.category,
        Product.name,
        Product.description,
        Product.ingredients,
        Product.allergens,
        Product.price,
        Product.unit,
        Product.allows_inscription,
        Product.image_path,
        Product.sort_order,
        Product.is_hit,
        Product.occasions,
        Product.is_active,
    ]
    column_labels = {
        Product.category: "Kategoriya",
        Product.name: "Nomi",
        Product.description: "Tavsif",
        Product.ingredients: "Tarkibi",
        Product.allergens: "Allergenlar",
        Product.price: "Narx (so‘m)",
        Product.unit: "O‘lchov",
        Product.allows_inscription: "Yozuv yozish mumkin",
        Product.image_path: "Rasm",
        Product.sort_order: "Tartib",
        Product.is_hit: "Xit",
        Product.occasions: "Bayramlar",
        Product.is_active: "Saytda ko‘rinadi",
    }
    column_formatters = {Product.unit: _uz}
    column_formatters_detail = {
        Product.unit: _uz,
        Product.occasions: lambda m, a: ", ".join(OCCASIONS.get(k, k) for k in m.occasions),
        Product.allergens: lambda m, a: ", ".join(ALLERGENS.get(k, k) for k in m.allergens),
    }
    form_overrides = {
        "unit": SelectField,
        "image_path": FileField,
        "occasions": SelectMultipleField,
        "allergens": SelectMultipleField,
        "ingredients": TextAreaField,
    }
    form_args = {
        "unit": {"choices": [("piece", "dona"), ("kg", "kg")]},
        # галочки вместо списка с Ctrl
        "occasions": {
            "choices": list(OCCASIONS.items()),
            "widget": ListWidget(prefix_label=False),
            "option_widget": CheckboxInput(),
        },
        "price": {
            "validators": [NumberRange(min=1, max=100_000_000)],
            "description": "Faqat raqam, masalan 120000. Kg uchun: 1 kg narxi.",
        },
        "allows_inscription": {"description": "Mijoz tort ustiga yozuv buyurtma qila oladi."},
        "allergens": {
            "choices": list(ALLERGENS.items()),
            "widget": ListWidget(prefix_label=False),
            "option_widget": CheckboxInput(),
            "description": "Mahsulotda bor bo‘lsa belgilang: saytda va botda ko‘rinadi.",
        },
        "ingredients": {
            "validators": [Optional(), Length(max=1000)],
            "description": "Masalan: un, sariyog‘, tuxum, qaymoq, qulupnay.",
        },
        "is_hit": {"description": "Bosh sahifadagi «Xitlar» vitrinasida chiqadi."},
    }

    async def list_context(self, request: Request) -> dict:
        async with self.session_maker() as session:
            categories = list(
                await session.scalars(select(Category).order_by(Category.sort_order, Category.id))
            )
            products = list(
                await session.scalars(select(Product).order_by(Product.sort_order, Product.id))
            )
        tab = request.query_params.get("category", "")
        current = next((c for c in categories if str(c.id) == tab), None)
        current = current or (categories[0] if categories else None)
        counts = {c.id: 0 for c in categories}
        for product in products:
            counts[product.category_id] = counts.get(product.category_id, 0) + 1
        return {
            "categories": categories,
            "current": current,
            "counts": counts,
            "products": [p for p in products if current and p.category_id == current.id],
            "photo": lambda p: f"/media/{webp_path(p.image_path)}" if p.image_path else "",
            "money": money,
            "unit": lambda p: UZ[p.unit],
            "today": datetime.now(TASHKENT).date(),
        }

    async def _product(self, session, form) -> Product:
        raw = str(form.get("product_id", ""))
        product = (
            await session.get(Product, int(raw)) if raw.isdecimal() and len(raw) < 10 else None
        )
        if product is None:
            raise HTTPException(status_code=404)
        return product

    @expose("/board/order", methods=["POST"])
    async def board_order(self, request: Request) -> Response:
        """Новый порядок товаров одной категории: места 1, 2, 3… по присланному списку."""
        form = await request.form()
        raw = str(form.get("ids", ""))[:5000].split(",")
        if not all(item.isdecimal() and len(item) < 10 for item in raw):
            raise HTTPException(status_code=400)
        ids = [int(item) for item in raw]
        async with self.session_maker() as session:
            found = await session.scalars(select(Product.category_id).where(Product.id.in_(ids)))
            # все товары из одной категории и без повторов, иначе это не перестановка
            if len(set(ids)) != len(ids) or len(set(found.all())) != 1:
                raise HTTPException(status_code=400)
            for place, product_id in enumerate(ids, start=1):
                await session.execute(
                    update(Product).where(Product.id == product_id).values(sort_order=place)
                )
            await session.commit()
        return Response(status_code=204)

    @expose("/board/toggle", methods=["POST"])
    async def board_toggle(self, request: Request) -> Response:
        """Переключатель на карточке: показывать на сайте, «Xit» или «Bugun tugadi»."""
        form = await request.form()
        field = str(form.get("field", ""))
        if field not in ("is_active", "is_hit", "sold_out"):
            raise HTTPException(status_code=400)
        on = form.get("value") == "1"
        async with self.session_maker() as session:
            product = await self._product(session, form)
            if field == "sold_out":
                # отметка только на сегодня: завтра товар снова продаётся сам
                product.sold_out_on = datetime.now(TASHKENT).date() if on else None
            else:
                setattr(product, field, on)
            await session.commit()
        return JSONResponse({"value": on})

    @expose("/board/copy", methods=["POST"])
    async def board_copy(self, request: Request) -> Response:
        """Копия товара: те же поля и фото, скрыта с сайта, пока её не поправят."""
        form = await request.form()
        async with self.session_maker() as session:
            source = await self._product(session, form)
            last = await session.scalar(
                select(func.max(Product.sort_order)).where(
                    Product.category_id == source.category_id
                )
            )
            copy = Product(
                category_id=source.category_id,
                name=f"{source.name} (nusxa)"[:100],
                description=source.description,
                ingredients=source.ingredients,
                allergens=list(source.allergens),
                price=source.price,
                unit=source.unit,
                allows_inscription=source.allows_inscription,
                image_path=source.image_path,
                occasions=list(source.occasions),
                variants=[
                    ProductVariant(name=v.name, price=v.price, sort_order=v.sort_order)
                    for v in source.variants
                ],
                is_active=False,
                sort_order=(last or 0) + 1,
            )
            session.add(copy)
            await session.commit()
            url = request.url_for("admin:edit", identity=self.identity, pk=copy.id)
        return RedirectResponse(url, status_code=303)

    @expose("/board/price", methods=["POST"])
    async def board_price(self, request: Request) -> Response:
        form = await request.form()
        raw = str(form.get("price", "")).replace(" ", "")
        if not (raw.isdecimal() and 1 <= int(raw) <= 100_000_000):
            return JSONResponse({"error": "Narx 1 dan 100 000 000 gacha bo‘lsin"}, status_code=400)
        async with self.session_maker() as session:
            product = await self._product(session, form)
            product.price = int(raw)
            await session.commit()
            return JSONResponse({"price": product.price, "text": money(product.price)})

    async def after_model_change(
        self, data: dict, model: Product, is_created: bool, request: Request
    ) -> None:
        if not is_created:
            return
        # новый товар встаёт последним в своей категории
        async with self.session_maker() as session:
            last = await session.scalar(
                select(func.max(Product.sort_order)).where(
                    Product.category_id == model.category_id, Product.id != model.id
                )
            )
            await session.execute(
                update(Product).where(Product.id == model.id).values(sort_order=(last or 0) + 1)
            )
            await session.commit()

    async def scaffold_form(self, rules=None):
        form = await super().scaffold_form(rules)
        # не колонка таблицы: правится текстом, сохраняется в on_model_change
        form.variants_text = TextAreaField(
            "Variantlar (o‘lcham yoki ichi)",
            description="Har qatorda bittasi: «Nomi = narx», masalan «Kichik, 1 kg = 150000». "
            "Bo‘sh qolsa — variantsiz. Variant bo‘lsa, kartada eng arzon narx «dan» bilan chiqadi.",
            render_kw={
                "rows": 4,
                "class": "form-control",
                "placeholder": "Kichik = 150000\nKatta = 250000",
            },
        )
        return form

    async def on_model_change(
        self, data: dict, model: Product, is_created: bool, request: Request
    ) -> None:
        await _take_photo(data, request)
        variants = parse_variants(data.pop("variants_text", None) or "")
        # тот же вариант по имени сохраняет номер: строки корзин клиентов не теряются
        old = {variant.name: variant for variant in model.variants}
        model.variants = [
            _variant(old.get(name), name, price, index)
            for index, (name, price) in enumerate(variants, 1)
        ]
        if variants:
            data["price"] = min(price for _, price in variants)


THEMES = [
    ("", "Oddiy (bezaksiz)"),
    ("new_year", "Yangi yil"),
    ("navruz", "Navro‘z"),
    ("ramazon", "Ramazon"),
    ("8mart", "8 Mart"),
]


class ReviewAdmin(ModelView, model=Review):
    """Отзывы на главной: только настоящие, со слов клиентов."""

    name = "Sharh"
    name_plural = "Sharhlar"
    icon = "fa-solid fa-comment"
    can_export = False
    can_import = False
    column_list = [Review.author, Review.text, Review.sort_order, Review.is_active]
    column_details_list = column_list
    column_default_sort = "sort_order"
    form_columns = [Review.author, Review.text, Review.sort_order, Review.is_active]
    column_labels = {
        Review.author: "Mijoz ismi",
        Review.text: "Sharh matni",
        Review.sort_order: "Tartib",
        Review.is_active: "Saytda ko‘rinadi",
    }
    form_overrides = {"text": TextAreaField}
    form_args = {
        "author": {"validators": [Length(min=2, max=60)]},
        "text": {"validators": [Length(min=5, max=400)]},
    }


class BannerAdmin(ModelView, model=Banner):
    """Баннеры акций на главной: картинка, текст, ссылка и даты показа."""

    name = "Banner"
    name_plural = "Bannerlar"
    icon = "fa-solid fa-image"
    can_export = False
    can_import = False
    column_list = [
        Banner.image_path,
        Banner.title,
        Banner.starts_on,
        Banner.ends_on,
        Banner.is_active,
    ]
    column_default_sort = "sort_order"
    form_columns = [
        Banner.title,
        Banner.text,
        Banner.image_path,
        Banner.link,
        Banner.starts_on,
        Banner.ends_on,
        Banner.sort_order,
        Banner.is_active,
    ]
    column_details_list = form_columns
    column_labels = {
        Banner.title: "Sarlavha",
        Banner.text: "Matn",
        Banner.image_path: "Rasm",
        Banner.link: "Havola",
        Banner.starts_on: "Boshlanishi",
        Banner.ends_on: "Tugashi",
        Banner.sort_order: "Tartib",
        Banner.is_active: "Faol",
    }
    column_formatters = {
        Banner.image_path: lambda m, a: (
            Markup(
                f'<img src="/media/{webp_path(m.image_path)}" alt="" width="96" '
                'style="border-radius:8px">'
            )
            if m.image_path
            else ""
        ),
    }
    form_overrides = {"image_path": FileField, "text": TextAreaField}
    form_args = {
        "title": {"validators": [Length(min=2, max=80)]},
        "text": {"validators": [Optional(), Length(max=200)]},
        "link": {
            # только свои страницы или https: javascript: и прочее не пройдёт
            "validators": [
                Optional(),
                Length(max=200),
                Regexp(r"^(/[^\s]*|https://[^\s]+)$", message="Havola / yoki https:// bilan"),
            ],
            "description": "Masalan: /menu?occasion=toy yoki /aksiya",
        },
        "starts_on": {"description": "Bo‘sh — darhol ko‘rinadi."},
        "ends_on": {"description": "Bo‘sh — muddatsiz. Shu kundan keyin o‘zi yashirinadi."},
    }

    async def on_model_change(
        self, data: dict, model: Banner, is_created: bool, request: Request
    ) -> None:
        await _take_photo(data, request)
        start, end = data.get("starts_on"), data.get("ends_on")
        if start and end and end < start:
            raise ValueError("Tugash sanasi boshlanishidan oldin bo‘lmasin")


class PromoCodeAdmin(ModelView, model=PromoCode):
    """Промокоды: скидка в процентах или суммой, срок, лимит использований."""

    name = "Promokod"
    name_plural = "Promokodlar"
    icon = "fa-solid fa-ticket"
    can_export = False
    can_import = False
    column_list = [
        PromoCode.code,
        PromoCode.percent,
        PromoCode.amount,
        PromoCode.ends_on,
        PromoCode.used,
        PromoCode.max_uses,
        PromoCode.is_active,
    ]
    column_default_sort = ("id", True)
    form_columns = [
        PromoCode.code,
        PromoCode.percent,
        PromoCode.amount,
        PromoCode.min_total,
        PromoCode.starts_on,
        PromoCode.ends_on,
        PromoCode.max_uses,
        PromoCode.is_active,
    ]
    column_details_list = [*form_columns, PromoCode.used]
    column_labels = {
        PromoCode.code: "Kod",
        PromoCode.percent: "Chegirma, %",
        PromoCode.amount: "Chegirma, so‘m",
        PromoCode.min_total: "Eng kam buyurtma (so‘m)",
        PromoCode.starts_on: "Boshlanishi",
        PromoCode.ends_on: "Tugashi",
        PromoCode.max_uses: "Necha marta ishlatish mumkin",
        PromoCode.used: "Ishlatildi",
        PromoCode.is_active: "Faol",
    }
    form_args = {
        "code": {
            "validators": [
                Regexp(r"^[A-Za-z0-9-]{3,30}$", message="3–30 ta lotin harfi, raqam yoki -")
            ],
            "description": "Masalan: YANGIYIL10. Katta-kichik harf farqi yo‘q.",
        },
        "percent": {
            "validators": [Optional(), NumberRange(min=1, max=90)],
            "description": "Foiz YOKI so‘m — faqat bittasini to‘ldiring.",
        },
        "amount": {"validators": [Optional(), NumberRange(min=1, max=10_000_000)]},
        "min_total": {"validators": [NumberRange(min=0, max=100_000_000)]},
        "max_uses": {
            "validators": [Optional(), NumberRange(min=1, max=1_000_000)],
            "description": "Bo‘sh — cheklovsiz.",
        },
    }

    async def on_model_change(
        self, data: dict, model: PromoCode, is_created: bool, request: Request
    ) -> None:
        data["code"] = (data.get("code") or "").strip().upper()
        if (data.get("percent") is None) == (data.get("amount") is None):
            raise ValueError("Chegirmani foizda YOKI so‘mda kiriting (faqat bittasini)")
        start, end = data.get("starts_on"), data.get("ends_on")
        if start and end and end < start:
            raise ValueError("Tugash sanasi boshlanishidan oldin bo‘lmasin")


class SiteSettingsAdmin(ModelView, model=SiteSettings):
    """Одна строка: оформление сайта и лимит заказов на день."""

    name = "Sayt sozlamalari"
    name_plural = "Sayt sozlamalari"
    icon = "fa-solid fa-sliders"
    can_create = False
    can_delete = False
    can_export = False
    can_import = False
    column_list = [SiteSettings.theme, SiteSettings.day_limit]
    column_details_list = column_list
    form_columns = column_list
    column_labels = {
        SiteSettings.theme: "Bezak (mavzu)",
        SiteSettings.day_limit: "Bir kunga ko‘pi bilan buyurtma",
    }
    column_formatters = {
        SiteSettings.theme: lambda m, a: dict(THEMES).get(m.theme, m.theme),
        SiteSettings.day_limit: lambda m, a: m.day_limit or "Cheklanmagan",
    }
    column_formatters_detail = column_formatters
    form_overrides = {"theme": SelectField}
    form_args = {
        "theme": {"choices": THEMES},
        "day_limit": {
            "validators": [Optional(), NumberRange(min=1, max=1000)],
            "description": "Shu kunga shuncha buyurtma bo‘lsa, sayt va bot boshqa kunni "
            "taklif qiladi. Bo‘sh qoldirsangiz — cheklovsiz.",
        },
    }


class ClosedDayAdmin(ModelView, model=ClosedDay):
    """Выходные и праздничные дни: на них заказ не принимается."""

    name = "Dam olish kuni"
    name_plural = "Dam olish kunlari"
    icon = "fa-solid fa-calendar-xmark"
    can_export = False
    can_import = False
    column_list = [ClosedDay.day, ClosedDay.note]
    column_details_list = column_list
    column_default_sort = ("day", True)
    form_columns = column_list
    column_labels = {ClosedDay.day: "Sana", ClosedDay.note: "Izoh (mijozga ko‘rinadi)"}
    column_formatters = {ClosedDay.day: lambda m, a: f"{m.day:%d.%m.%Y}"}
    form_args = {"note": {"validators": [Optional(), Length(max=100)]}}


class BranchAdmin(ModelView, model=Branch):
    name = "Filial"
    name_plural = "Filiallar"
    can_export = False
    can_import = False
    column_list = [Branch.name, Branch.address, Branch.phone, Branch.is_active]
    column_default_sort = "sort_order"
    form_columns = [
        Branch.name,
        Branch.address,
        Branch.phone,
        Branch.open_hour,
        Branch.close_hour,
        Branch.lat,
        Branch.lon,
        Branch.stopped,
        Branch.sort_order,
        Branch.is_active,
    ]
    column_details_list = form_columns
    column_labels = {
        Branch.name: "Nomi",
        Branch.address: "Manzil",
        Branch.phone: "Telefon",
        Branch.open_hour: "Ochilish soati (0–23)",
        Branch.close_hour: "Yopilish soati (0–23)",
        Branch.stopped: "Stop-list (hozir yo‘q mahsulotlar)",
        Branch.lat: "Kenglik (latitude), masalan 39.716",
        Branch.lon: "Uzunlik (longitude), masalan 66.664",
        Branch.sort_order: "Tartib",
        Branch.is_active: "Faol",
    }
    # для дробных чисел своего поля у админки нет
    form_overrides = {"lat": FloatField, "lon": FloatField}
    form_args = {
        "open_hour": {"validators": [NumberRange(min=0, max=23)]},
        "close_hour": {"validators": [NumberRange(min=0, max=23)]},
        "lat": {"validators": [Optional(), NumberRange(min=-90, max=90)]},
        "lon": {"validators": [Optional(), NumberRange(min=-180, max=180)]},
    }


class CourierAdmin(ModelView, model=Courier):
    name = "Kuryer"
    name_plural = "Kuryerlar"
    can_export = False
    can_import = False
    column_list = [
        Courier.name,
        Courier.login,
        Courier.tg_user_id,
        Courier.branch,
        Courier.is_active,
    ]
    form_columns = [
        Courier.name,
        Courier.login,
        Courier.tg_user_id,
        Courier.branch,
        Courier.is_active,
    ]
    column_details_list = form_columns
    column_labels = {
        Courier.name: "Ismi",
        Courier.login: "Saytga kirish logini (kichik lotin harflari)",
        Courier.tg_user_id: "Telegram ID (botga /kuryer yozing), bo‘sh bo‘lishi mumkin",
        Courier.branch: "Filial (bo‘sh: hammasi)",
        Courier.is_active: "Faol",
    }
    form_args = {
        "tg_user_id": {"validators": [Optional(), NumberRange(min=1)]},
        "login": {"validators": [Optional(), Regexp(LOGIN_PATTERN, message=LOGIN_HINT)]},
    }

    async def scaffold_form(self, rules=None):
        form = await super().scaffold_form(rules)
        # поля пароля в таблице нет: в базу попадает только его хеш
        form.password = PasswordField(
            "Parol (kamida 10 belgi; bo‘sh qoldirsangiz o‘zgarmaydi)",
            validators=[Optional(), Length(min=MIN_PASSWORD, max=100)],
        )
        return form

    async def on_model_change(
        self, data: dict, model: Courier, is_created: bool, request: Request
    ) -> None:
        password = data.pop("password", "")
        # пустые поля формы приходят как "", а в базе должны быть NULL: иначе второй
        # курьер без логина или без Telegram нарушит уникальность
        for field in ("login", "tg_user_id"):
            data[field] = data.get(field) or None
        if password:
            data["password_hash"] = await anyio.to_thread.run_sync(PasswordHasher().hash, password)
        if data["login"] and not (password or model.password_hash):
            raise ValueError("Login uchun parol kiriting")


def _design_url(product_id: int, design_id) -> str:
    return f"/catalog/cakes/{product_id}/customize?design={design_id}"


class CakeOptionAdmin(ModelView, model=CakeOption):
    """Что конструктор предлагает клиенту и сколько это стоит."""

    name = "Konstruktor elementi"
    name_plural = "Konstruktor"
    can_export = False
    can_import = False
    page_size = 100
    column_list = [CakeOption.kind, CakeOption.name, CakeOption.price, CakeOption.is_active]
    column_searchable_list = [CakeOption.name, CakeOption.kind]
    column_sortable_list = [CakeOption.kind, CakeOption.name, CakeOption.price]
    column_default_sort = "kind"
    form_columns = [
        CakeOption.kind,
        CakeOption.key,
        CakeOption.name,
        CakeOption.price,
        CakeOption.sort_order,
        CakeOption.is_active,
    ]
    column_details_list = form_columns
    column_labels = {
        CakeOption.kind: "Turi",
        CakeOption.key: "Kalit (rang: #rrggbb, diametr: sm, shrift: Google Fonts nomi)",
        CakeOption.name: "Nomi",
        CakeOption.price: "Qo‘shimcha narx (so‘m)",
        CakeOption.sort_order: "Tartib",
        CakeOption.is_active: "Faol (tayyorlay olamiz)",
    }
    column_formatters = {CakeOption.kind: lambda model, _: KINDS.get(model.kind, model.kind)}
    column_formatters_detail = column_formatters
    form_overrides = {"kind": SelectField}
    form_args = {
        "kind": {"choices": list(KINDS.items())},
        "price": {"validators": [NumberRange(min=0, max=100_000_000)]},
    }

    async def on_model_change(
        self, data: dict, model: CakeOption, is_created: bool, request: Request
    ) -> None:
        data["key"] = data["key"].strip()
        if data["kind"] in ("color", "size"):
            data["key"] = data["key"].lower()
        if not valid_key(data["kind"], data["key"]):
            known = ", ".join(MODELS.get(data["kind"], ()))
            hint = f" Mumkin: {known}" if known else ""
            raise ValueError(f"Bu kalit uchun 3D model yo‘q.{hint}")


class CakeDesignAdmin(ModelView, model=CakeDesign):
    """Дизайны клиентов. Название превращает дизайн в готовый образец в конструкторе."""

    name = "Dizayn"
    name_plural = "Dizaynlar"
    can_create = False
    can_delete = False  # на дизайн ссылаются заказы
    can_export = False
    can_import = False
    column_list = [CakeDesign.preview_path, CakeDesign.product, CakeDesign.name, "created_at"]
    column_default_sort = ("created_at", True)
    column_details_list = column_list
    form_columns = [CakeDesign.name]
    column_labels = {
        CakeDesign.preview_path: "Rasm / 3D",
        CakeDesign.product: "Tort",
        CakeDesign.name: "Namuna nomi (bo‘sh: namuna emas)",
        CakeDesign.created_at: "Yaratilgan",
    }
    column_formatters = {
        CakeDesign.preview_path: lambda model, _: Markup(
            '<a href="{}" target="_blank"><img src="/media/{}" width="96" alt="3D"></a>'
        ).format(
            _design_url(model.product_id, model.id),
            webp_path(model.preview_path) if model.preview_path else "",
        ),
        CakeDesign.created_at: _local_time,
    }
    column_formatters_detail = column_formatters

    async def on_model_change(
        self, data: dict, model: CakeDesign, is_created: bool, request: Request
    ) -> None:
        data["name"] = (data.get("name") or "").strip() or None


class OrderAdmin(ModelView, model=Order):
    """Только просмотр: статус заказа меняется кнопками в Telegram."""

    name = "Buyurtma"
    name_plural = "Buyurtmalar"
    can_create = False
    can_edit = False
    can_delete = False
    can_export = False
    can_import = False
    column_list = [
        Order.id,
        Order.created_at,
        Order.due_at,
        Order.branch_name,
        Order.status,
        Order.total_price,
        Order.phone,
    ]
    column_default_sort = ("created_at", True)
    column_details_list = [
        Order.id,
        Order.created_at,
        Order.status,
        Order.branch_name,
        Order.customer_name,
        Order.phone,
        Order.delivery_type,
        Order.address,
        Order.delivery_fee,
        Order.promo_code,
        Order.discount,
        Order.distance_m,
        Order.due_at,
        Order.items,
        Order.total_price,
        Order.courier,
        Order.decided_at,
        Order.done_at,
    ]
    column_labels = {
        Order.id: "№",
        Order.created_at: "Yaratilgan",
        Order.due_at: "Tayyor bo‘lish vaqti",
        Order.status: "Holat",
        Order.total_price: "Jami (so‘m)",
        Order.phone: "Telefon",
        Order.customer_name: "Mijoz",
        Order.delivery_type: "Olib ketish / yetkazish",
        Order.address: "Manzil",
        Order.items: "Tarkibi",
        Order.branch_name: "Filial",
        Order.delivery_fee: "Yetkazish narxi (so‘m)",
        Order.promo_code: "Promokod",
        Order.discount: "Chegirma (so‘m)",
        Order.distance_m: "Masofa (m)",
        Order.decided_at: "Qaror vaqti",
        Order.courier: "Kuryer",
        Order.done_at: "Bajarilgan vaqti",
    }
    column_formatters = {
        Order.created_at: _local_time,
        Order.due_at: _local_time,
        Order.status: _uz,
    }
    column_formatters_detail = {
        Order.created_at: _local_time,
        Order.due_at: _local_time,
        Order.decided_at: _local_time,
        Order.done_at: _local_time,
        Order.status: _uz,
        Order.delivery_type: _uz,
    }
