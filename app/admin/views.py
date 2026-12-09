import anyio
from argon2 import PasswordHasher
from sqladmin import ModelView
from sqladmin.fields import FileField
from starlette.datastructures import UploadFile
from starlette.requests import Request
from wtforms import FloatField, PasswordField, SelectField
from wtforms.validators import Length, NumberRange, Optional, Regexp

from app.admin.images import MAX_BYTES, save_product_image
from app.business import TASHKENT
from app.config import get_settings
from app.db.models import Branch, Category, Courier, Order, Product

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
    form_columns = [
        Product.category,
        Product.name,
        Product.description,
        Product.price,
        Product.unit,
        Product.allows_inscription,
        Product.image_path,
        Product.sort_order,
        Product.is_hit,
        Product.is_active,
    ]
    column_details_list = [
        Product.category,
        Product.name,
        Product.description,
        Product.price,
        Product.unit,
        Product.allows_inscription,
        Product.image_path,
        Product.sort_order,
        Product.is_hit,
        Product.is_active,
    ]
    column_labels = {
        Product.category: "Kategoriya",
        Product.name: "Nomi",
        Product.description: "Tavsif",
        Product.price: "Narx (so‘m)",
        Product.unit: "O‘lchov",
        Product.allows_inscription: "Yozuv yozish mumkin",
        Product.image_path: "Rasm",
        Product.sort_order: "Tartib",
        Product.is_hit: "Xit",
        Product.is_active: "Faol",
    }
    column_formatters = {Product.unit: _uz}
    column_formatters_detail = {Product.unit: _uz}
    form_overrides = {"unit": SelectField, "image_path": FileField}
    form_args = {
        "unit": {"choices": [("piece", "dona"), ("kg", "kg")]},
        "price": {"validators": [NumberRange(min=1, max=100_000_000)]},
    }

    async def on_model_change(
        self, data: dict, model: Product, is_created: bool, request: Request
    ) -> None:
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
