import re
import secrets
import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, validates


class Unit(StrEnum):
    PIECE = "piece"
    KG = "kg"


class DeliveryType(StrEnum):
    PICKUP = "pickup"
    DELIVERY = "delivery"


class OrderStatus(StrEnum):
    NEW = "new"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    PREPARING = "preparing"
    READY = "ready"
    DELIVERING = "delivering"
    DONE = "done"


class PaymentState(StrEnum):
    """Оплата заказа. Ход выполнения (принят, готовится, выдан) остаётся в OrderStatus."""

    CASH = "cash"  # наличными при получении
    PENDING = "pending"  # ждём онлайн-оплату; группа админов о заказе ещё не знает
    AWAITING_MANUAL = "manual"  # клиент сказал, что оплатил по QR: админ проверяет поступление
    PAID = "paid"
    REFUNDED = "refunded"


class PaymentStatus(StrEnum):
    CREATED = "created"  # ссылка выдана, провайдер ещё не обращался
    PENDING = "pending"  # провайдер создал транзакцию и списывает деньги
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"
    REFUNDED = "refunded"


def _enum(cls: type[StrEnum], name: str) -> Enum:
    return Enum(
        cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=16,
        values_callable=lambda items: [item.value for item in items],
    )


def _slug(context) -> str:
    name = context.get_current_parameters()["name"]
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "item"
    return f"{base[:80]}-{secrets.token_hex(3)}"


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    slug: Mapped[str] = mapped_column(String(100), unique=True, default=_slug)
    sort_order: Mapped[int] = mapped_column(default=0)
    is_active: Mapped[bool] = mapped_column(default=True)

    # passive_deletes="all": удаление категории с товарами запрещает сама БД
    products: Mapped[list["Product"]] = relationship(
        back_populates="category", passive_deletes="all"
    )

    def __str__(self) -> str:
        return self.name


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (CheckConstraint("price > 0", name="price_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    slug: Mapped[str] = mapped_column(String(100), unique=True, default=_slug)
    description: Mapped[str | None] = mapped_column(Text)
    price: Mapped[int]  # UZS за штуку или за килограмм
    unit: Mapped[Unit] = mapped_column(_enum(Unit, "unit"), default=Unit.PIECE)
    allows_inscription: Mapped[bool] = mapped_column(default=False)
    image_path: Mapped[str | None] = mapped_column(String(200))
    sort_order: Mapped[int] = mapped_column(default=0)
    is_active: Mapped[bool] = mapped_column(default=True)
    is_hit: Mapped[bool] = mapped_column(default=False, server_default=false())
    # поводы из business.OCCASIONS: по ним каталог подбирает товары
    occasions: Mapped[list[str]] = mapped_column(
        ARRAY(String(20)), default=list, server_default="{}"
    )
    ingredients: Mapped[str | None] = mapped_column(Text)  # состав для покупателя
    # ключи из business.ALLERGENS
    allergens: Mapped[list[str]] = mapped_column(
        ARRAY(String(20)), default=list, server_default="{}"
    )
    # «Bugun tugadi»: в этот день (по Ташкенту) товар виден, но не заказывается
    sold_out_on: Mapped[date | None]
    # file_id фото, уже загруженного в Telegram: повторно файл не отправляется
    telegram_file_id: Mapped[str | None] = mapped_column(String(200))

    @validates("image_path")
    def _forget_file_id(self, key: str, value: str | None) -> str | None:
        if self.id is not None and value != self.image_path:
            self.telegram_file_id = None
        return value

    category: Mapped[Category] = relationship(back_populates="products")
    # размер или начинка со своей ценой; товары грузятся всегда вместе с ними
    variants: Mapped[list["ProductVariant"]] = relationship(
        order_by="ProductVariant.sort_order",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    @property
    def variants_text(self) -> str:
        """Варианты строками «Nomi = narx» для формы админки."""
        return "\n".join(f"{variant.name} = {variant.price}" for variant in self.variants)

    def __str__(self) -> str:
        return self.name


class ProductVariant(Base):
    __tablename__ = "product_variants"
    __table_args__ = (CheckConstraint("price > 0", name="price_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(40))
    price: Mapped[int]  # как у товара: за штуку или за килограмм
    sort_order: Mapped[int] = mapped_column(default=0)

    def __str__(self) -> str:
        return self.name


branch_stops = Table(
    "branch_stops",
    Base.metadata,
    Column("branch_id", ForeignKey("branches.id", ondelete="CASCADE"), primary_key=True),
    Column("product_id", ForeignKey("products.id", ondelete="CASCADE"), primary_key=True),
)


class Branch(Base):
    __tablename__ = "branches"
    __table_args__ = (
        CheckConstraint(
            "open_hour >= 0 AND close_hour <= 23 AND open_hour < close_hour", name="hours"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    address: Mapped[str] = mapped_column(String(300))
    phone: Mapped[str] = mapped_column(String(20))
    open_hour: Mapped[int] = mapped_column(default=11)
    close_hour: Mapped[int] = mapped_column(default=23)
    # откуда считать доставку; без точки цену называет оператор
    lat: Mapped[float | None]
    lon: Mapped[float | None]
    sort_order: Mapped[int] = mapped_column(default=0)
    is_active: Mapped[bool] = mapped_column(default=True)

    # стоп-лист: чего в этом филиале сейчас нет
    stopped: Mapped[list["Product"]] = relationship(secondary=branch_stops)

    @property
    def hours_text(self) -> str:
        return f"{self.open_hour}:00–{self.close_hour}:00"

    def __str__(self) -> str:
        return self.name


class Courier(Base):
    __tablename__ = "couriers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    # пусто у курьера, который работает только через сайт
    tg_user_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    # вход в кабинет курьера на сайте; пароль хранится только в виде хеша
    login: Mapped[str | None] = mapped_column(String(30), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(200))
    # пусто: курьер возит из всех филиалов
    branch_id: Mapped[int | None] = mapped_column(ForeignKey("branches.id", ondelete="SET NULL"))
    is_active: Mapped[bool] = mapped_column(default=True)

    branch: Mapped[Branch | None] = relationship()

    def __str__(self) -> str:
        return self.name


class Review(Base):
    """Отзыв клиента на главной. Только настоящие, их вносит владелец."""

    __tablename__ = "reviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    author: Mapped[str] = mapped_column(String(60))
    text: Mapped[str] = mapped_column(String(400))
    sort_order: Mapped[int] = mapped_column(default=0)
    is_active: Mapped[bool] = mapped_column(default=True)

    def __str__(self) -> str:
        return self.author


class Banner(Base):
    """Баннер акции на главной; показывается в свои даты."""

    __tablename__ = "banners"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(80))
    text: Mapped[str | None] = mapped_column(String(200))
    image_path: Mapped[str | None] = mapped_column(String(200))
    link: Mapped[str | None] = mapped_column(String(200))
    starts_on: Mapped[date | None]  # пусто — с сегодняшнего дня
    ends_on: Mapped[date | None]  # пусто — без конца
    sort_order: Mapped[int] = mapped_column(default=0)
    is_active: Mapped[bool] = mapped_column(default=True)

    def __str__(self) -> str:
        return self.title


class PromoCode(Base):
    """Промокод: скидка в процентах или суммой на товары (доставка без скидки)."""

    __tablename__ = "promo_codes"
    __table_args__ = (
        CheckConstraint("(percent IS NULL) <> (amount IS NULL)", name="one_kind"),
        CheckConstraint("percent IS NULL OR percent BETWEEN 1 AND 90", name="percent_range"),
        CheckConstraint("amount IS NULL OR amount > 0", name="amount_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)  # заглавными буквами
    percent: Mapped[int | None]
    amount: Mapped[int | None]
    min_total: Mapped[int] = mapped_column(default=0)
    starts_on: Mapped[date | None]
    ends_on: Mapped[date | None]
    max_uses: Mapped[int | None]  # пусто — без ограничения
    used: Mapped[int] = mapped_column(default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(default=True)

    def __str__(self) -> str:
        return self.code


class SiteSettings(Base):
    """Одна строка настроек, которые владелец меняет сам в админке."""

    __tablename__ = "site_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="single_row"),
        CheckConstraint("day_limit IS NULL OR day_limit > 0", name="day_limit_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    # оформление: "", "new_year", "navruz", "ramazon", "8mart"
    theme: Mapped[str] = mapped_column(String(20), default="", server_default="")
    # сколько заказов можно принять на один день; пусто — без ограничения
    day_limit: Mapped[int | None]

    def __str__(self) -> str:
        return "Sayt sozlamalari"


class ClosedDay(Base):
    """День, когда кафе не работает: на него заказ не принимается."""

    __tablename__ = "closed_days"

    day: Mapped[date] = mapped_column(primary_key=True)
    note: Mapped[str | None] = mapped_column(String(100))

    def __str__(self) -> str:
        return f"{self.day:%d.%m.%Y}"


class PushSubscription(Base):
    """Браузер курьера, которому можно прислать push о новом заказе."""

    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    courier_id: Mapped[int] = mapped_column(ForeignKey("couriers.id", ondelete="CASCADE"))
    endpoint: Mapped[str] = mapped_column(String(600), unique=True)
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("total_price > 0", name="total_positive"),
        CheckConstraint(
            "delivery_type <> 'delivery' OR address IS NOT NULL", name="delivery_has_address"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    idempotency_key: Mapped[uuid.UUID] = mapped_column(unique=True)
    # пусто у заказов с сайта
    tg_user_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    branch_id: Mapped[int | None] = mapped_column(
        ForeignKey("branches.id", ondelete="SET NULL"), index=True
    )
    branch_name: Mapped[str | None] = mapped_column(String(100))
    customer_name: Mapped[str] = mapped_column(String(150))
    phone: Mapped[str] = mapped_column(String(20))
    delivery_type: Mapped[DeliveryType] = mapped_column(_enum(DeliveryType, "delivery_type"))
    address: Mapped[str | None] = mapped_column(String(300))
    comment: Mapped[str | None] = mapped_column(String(300))
    lat: Mapped[float | None]
    lon: Mapped[float | None]
    distance_m: Mapped[int | None]
    delivery_fee: Mapped[int | None]  # входит в total_price
    promo_code: Mapped[str | None] = mapped_column(String(30))
    discount: Mapped[int | None]  # скидка по промокоду, уже вычтена из total_price
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[OrderStatus] = mapped_column(
        _enum(OrderStatus, "status"), default=OrderStatus.NEW, index=True
    )
    total_price: Mapped[int] = mapped_column(BigInteger)
    decided_by: Mapped[int | None] = mapped_column(BigInteger)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    admin_message_id: Mapped[int | None] = mapped_column(BigInteger)
    courier_id: Mapped[int | None] = mapped_column(
        ForeignKey("couriers.id", ondelete="SET NULL"), index=True
    )
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # что сделал курьер на сайте; бот сообщает об этом группе и клиенту и очищает поле
    web_event: Mapped[str | None] = mapped_column(String(16))
    # cash, click, payme, paynet, uzum, visa, mastercard
    payment_method: Mapped[str] = mapped_column(String(16), default="cash", server_default="cash")
    payment_state: Mapped[PaymentState] = mapped_column(
        _enum(PaymentState, "payment_state"),
        default=PaymentState.CASH,
        server_default=PaymentState.CASH.value,
        index=True,
    )
    courier: Mapped[Courier | None] = relationship(lazy="selectin")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )

    def __str__(self) -> str:
        return f"№{self.id}"


class CakeOption(Base):
    """Элемент 3D-конструктора с ценой: форма, цвет, свеча, украшение и так далее."""

    __tablename__ = "cake_options"
    __table_args__ = (
        UniqueConstraint("kind", "key"),
        CheckConstraint("price >= 0", name="price_not_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    key: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(60))
    price: Mapped[int] = mapped_column(default=0)
    sort_order: Mapped[int] = mapped_column(default=0)
    is_active: Mapped[bool] = mapped_column(default=True)

    def __str__(self) -> str:
        return self.name


class CakeDesign(Base):
    """Собранный клиентом торт. Id случайный: по нему и открывается ссылка на дизайн."""

    __tablename__ = "cake_designs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    data: Mapped[dict] = mapped_column(JSON)
    preview_path: Mapped[str | None] = mapped_column(String(200))
    # дизайн с названием виден всем как готовый образец
    name: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    product: Mapped[Product] = relationship()

    def __str__(self) -> str:
        return self.name or str(self.id)[:8]


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("unit_price > 0", name="unit_price_positive"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("line_total > 0", name="line_total_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"))
    # копии на момент заказа: правки меню не меняют старые заказы
    product_name: Mapped[str] = mapped_column(String(100))
    unit: Mapped[Unit] = mapped_column(_enum(Unit, "unit"))
    unit_price: Mapped[int]
    quantity: Mapped[int]  # штуки или граммы
    inscription: Mapped[str | None] = mapped_column(String(100))
    line_total: Mapped[int] = mapped_column(BigInteger)
    # торт из конструктора: ссылка на дизайн и его описание на момент заказа
    design_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cake_designs.id", ondelete="SET NULL")
    )
    design_summary: Mapped[str | None] = mapped_column(String(320))
    variant_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_variants.id", ondelete="SET NULL")
    )

    order: Mapped[Order] = relationship(back_populates="items")

    def __str__(self) -> str:
        amount = f"{self.quantity / 1000:g} kg" if self.unit == Unit.KG else f"{self.quantity} dona"
        design = f" ({self.design_summary})" if self.design_summary else ""
        return f"{self.product_name}, {amount}, {self.line_total} so‘m{design}"


class Payment(Base):
    """Одна попытка онлайн-оплаты заказа. Попыток может быть несколько, успешная — одна."""

    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="amount_positive"),
        UniqueConstraint("provider", "provider_txn_id"),
        # защита от двойной оплаты на уровне базы: успешная попытка у заказа одна
        Index(
            "uq_payments_one_success",
            "order_id",
            unique=True,
            postgresql_where=text("status IN ('success', 'refunded')"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    provider: Mapped[str] = mapped_column(String(16))  # click, payme, paynet, uzum, qr
    method: Mapped[str] = mapped_column(String(16))  # что выбрал клиент: visa, mastercard, ...
    status: Mapped[PaymentStatus] = mapped_column(
        _enum(PaymentStatus, "payment_status"), default=PaymentStatus.CREATED, index=True
    )
    amount: Mapped[int] = mapped_column(BigInteger)  # в тийинах: 1 so‘m = 100 tiyin
    currency: Mapped[str] = mapped_column(String(3), default="UZS")
    provider_txn_id: Mapped[str | None] = mapped_column(String(64))
    provider_time: Mapped[int | None] = mapped_column(BigInteger)  # мс, время транзакции Payme
    cancel_reason: Mapped[int | None]
    pay_url: Mapped[str | None] = mapped_column(String(2083))
    error: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    order: Mapped[Order] = relationship(lazy="joined", innerjoin=True)

    def __str__(self) -> str:
        return f"#{self.id}"


class PaymentProvider(Base):
    """Включён ли способ оплаты и статический QR для ручной оплаты. Ключи — только в .env."""

    __tablename__ = "payment_providers"

    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    is_enabled: Mapped[bool] = mapped_column(default=True)
    qr_image: Mapped[str | None] = mapped_column(String(200))


class PaymentWebhookLog(Base):
    """Каждое обращение провайдера: без подписи, ключей и персональных данных."""

    __tablename__ = "payment_webhook_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(16), index=True)
    action: Mapped[str] = mapped_column(String(40))
    payment_id: Mapped[int | None] = mapped_column(
        ForeignKey("payments.id", ondelete="SET NULL"), index=True
    )
    error_code: Mapped[str | None] = mapped_column(String(20))  # пусто — ответили успехом
    body: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Refund(Base):
    __tablename__ = "refunds"
    __table_args__ = (CheckConstraint("amount > 0", name="amount_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id"), index=True)
    amount: Mapped[int] = mapped_column(BigInteger)  # тийины
    status: Mapped[str] = mapped_column(String(16))  # pending, success, failed
    provider_refund_id: Mapped[str | None] = mapped_column(String(64))
    admin: Mapped[str] = mapped_column(String(50))
    error: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PaymentAuditLog(Base):
    """Кто и что сделал с оплатой: провайдер, система или админ."""

    __tablename__ = "payment_audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int | None] = mapped_column(
        ForeignKey("payments.id", ondelete="SET NULL"), index=True
    )
    order_id: Mapped[int] = mapped_column(index=True)
    actor: Mapped[str] = mapped_column(String(50))  # click, payme, …, system или логин админа
    action: Mapped[str] = mapped_column(String(40))
    detail: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
