"""Диалог целиком через настоящий Dispatcher. Telegram заменён записью вызовов."""

from datetime import UTC, datetime, timedelta
from itertools import count

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.methods import (
    DeleteMessage,
    EditMessageMedia,
    EditMessageText,
    SendMessage,
    SendPhoto,
)
from aiogram.types import CallbackQuery, Chat, Contact, Message, PhotoSize, Update, User
from sqlalchemy import select, update

from app.bot import ui
from app.bot.main import resend_pending
from app.db.models import (
    Branch,
    Category,
    Order,
    OrderStatus,
    Product,
    ProductVariant,
    PromoCode,
    Unit,
)
from app.services import orders

GROUP, ADMIN, CLIENT, STRANGER = -100500, 111, 222, 333
ids = count(1)


def photo_size(file_id: str) -> PhotoSize:
    return PhotoSize(file_id=file_id, file_unique_id=file_id, width=1, height=1)


class FakeTelegram(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.blocked: set[int] = set()
        self.photos_fail = False

    async def make_request(self, bot, method, timeout=None):  # noqa: ASYNC109 (подпись aiogram)
        if getattr(method, "chat_id", None) in self.blocked:
            raise TelegramForbiddenError(method=method, message="blocked")
        if self.photos_fail and isinstance(method, SendPhoto | EditMessageMedia):
            raise TelegramBadRequest(method=method, message="wrong file identifier")
        self.calls.append(method)
        if isinstance(method, SendMessage | SendPhoto | EditMessageMedia):
            has_photo = not isinstance(method, SendMessage)
            return Message(
                message_id=next(ids),
                date=datetime.now(UTC),
                chat=Chat(id=method.chat_id, type="private"),
                photo=[photo_size(f"file-{next(ids)}")] if has_photo else None,
            )
        return True

    async def close(self):
        pass

    async def stream_content(self, *args, **kwargs):
        yield b""

    def texts(self, chat_id: int) -> list[str]:
        return [
            call.text
            for call in self.calls
            if isinstance(call, SendMessage | EditMessageText) and call.chat_id == chat_id
        ]


class Chatting:
    def __init__(self, dispatcher, session_maker, media_dir):
        self.telegram = FakeTelegram()
        self.bot = Bot("123456:" + "A" * 35, session=self.telegram)
        self.dispatcher = dispatcher
        self.data = dict(
            session_maker=session_maker,
            media_dir=media_dir,
            admin_group_id=GROUP,
            admin_ids=frozenset({ADMIN}),
        )

    async def feed(self, **event):
        await self.dispatcher.feed_update(
            self.bot, Update(update_id=next(ids), **event), **self.data
        )

    def message(self, user_id: int, chat_id: int, **content) -> Message:
        return Message(
            message_id=next(ids),
            date=datetime.now(UTC),
            chat=Chat(id=chat_id, type="private" if chat_id > 0 else "supergroup"),
            from_user=User(id=user_id, is_bot=False, first_name="DEMO"),
            **content,
        ).as_(self.bot)

    async def say(self, text: str | None = None, **content):
        await self.feed(message=self.message(CLIENT, CLIENT, text=text, **content))

    async def press(
        self, data: str, user_id: int = CLIENT, chat_id: int = CLIENT, on_photo: bool = False
    ):
        content = {"photo": [photo_size("old")]} if on_photo else {"text": "x"}
        await self.feed(
            callback_query=CallbackQuery(
                id=str(next(ids)),
                from_user=User(id=user_id, is_bot=False, first_name="DEMO"),
                chat_instance="1",
                data=data,
                message=self.message(user_id, chat_id, **content),
            ).as_(self.bot)
        )

    def last(self, chat_id: int = CLIENT) -> str:
        return self.telegram.texts(chat_id)[-1]


@pytest.fixture
async def chat(dispatcher, session_maker, tmp_path):
    dispatcher.storage.storage.clear()
    return Chatting(dispatcher, session_maker, tmp_path)


@pytest.fixture
async def cake(session_maker) -> int:
    async with session_maker() as session:
        product = Product(
            name="DEMO tort",
            price=120_000,
            unit=Unit.KG,
            allows_inscription=True,
            category=Category(name="DEMO"),
        )
        session.add(product)
        await session.commit()
        return product.id


async def all_orders(session_maker) -> list[Order]:
    async with session_maker() as session:
        return list(await session.scalars(select(Order)))


def a_day() -> str:
    return f"{orders.available_dates(orders.now())[1]:%d.%m}"


async def fill_until_confirm(chat: Chatting, cake: int):
    await chat.say(f"/start p_{cake}")
    await chat.press(f"b:{cake}")
    for text in ("1,5", "Tabriklaymiz"):
        await chat.say(text)
    await chat.press("co")
    for text in (a_day(), "15:00", ui.DELIVERY):
        await chat.say(text)
    await chat.say(ui.NO_LOCATION)
    await chat.say("DEMO ko‘cha 1-uy")
    await chat.say("90 123 45 67")
    await chat.say(ui.NO_PROMO)


async def place_order(chat: Chatting, cake: int) -> int:
    await fill_until_confirm(chat, cake)
    await chat.say(ui.CONFIRM)
    return (await all_orders(chat.data["session_maker"]))[0].id


async def test_full_order_and_double_confirm(chat, cake, session_maker):
    await fill_until_confirm(chat, cake)
    assert "Jami: 180 000 so‘m" in chat.last()
    await chat.say(ui.CONFIRM)
    await chat.say(ui.CONFIRM)

    [order] = await all_orders(session_maker)
    assert order.status == OrderStatus.NEW and order.admin_message_id
    [to_group] = chat.telegram.texts(GROUP)
    assert "+998901234567" in to_group and "Tabriklaymiz" in to_group


async def test_wrong_input_keeps_the_step(chat, cake):
    await chat.say(f"/start p_{cake}")
    await chat.press(f"b:{cake}")
    await chat.say("0,3")
    assert "Og‘irlik" in chat.last()
    await chat.say("2")
    assert "yozuv" in chat.last()


async def test_back_and_cancel(chat, cake, session_maker):
    await fill_until_confirm(chat, cake)
    await chat.say(ui.BACK)
    assert "Promokod" in chat.last()
    await chat.say(ui.BACK)
    assert "Telefon" in chat.last()
    await chat.say(ui.BACK)
    assert "Manzil" in chat.last()
    await chat.say(ui.CANCEL)
    await chat.say(ui.CONFIRM)
    assert await all_orders(session_maker) == []


async def test_foreign_contact_is_rejected(chat, cake):
    await fill_until_confirm(chat, cake)
    await chat.say(ui.BACK)
    await chat.say(ui.BACK)
    await chat.say(contact=Contact(phone_number="998901112233", first_name="X", user_id=STRANGER))
    assert "O‘zingizning" in chat.last()


@pytest.mark.parametrize("user_id, chat_id", [(STRANGER, GROUP), (ADMIN, STRANGER)])
async def test_only_admins_in_group_change_status(chat, cake, session_maker, user_id, chat_id):
    order_id = await place_order(chat, cake)
    await chat.press(f"o:a:{order_id}", user_id=user_id, chat_id=chat_id)
    [order] = await all_orders(session_maker)
    assert order.status == OrderStatus.NEW


async def test_admin_decides_once_and_client_is_told(chat, cake, session_maker):
    order_id = await place_order(chat, cake)
    await chat.press(f"o:a:{order_id}", user_id=ADMIN, chat_id=GROUP)
    await chat.press(f"o:r:{order_id}", user_id=ADMIN, chat_id=GROUP)

    [order] = await all_orders(session_maker)
    assert (order.status, order.decided_by) == (OrderStatus.ACCEPTED, ADMIN)
    told = [text for text in chat.telegram.texts(CLIENT) if "qabul qilindi" in text]
    assert len(told) == 1 and "rad etildi" not in " ".join(chat.telegram.texts(CLIENT))


async def test_blocked_client_does_not_break_decision(chat, cake, session_maker):
    order_id = await place_order(chat, cake)
    chat.telegram.blocked.add(CLIENT)
    await chat.press(f"o:r:{order_id}", user_id=ADMIN, chat_id=GROUP)
    assert (await all_orders(session_maker))[0].status == OrderStatus.REJECTED
    assert "не доставлено" in chat.last(GROUP)


async def test_unsent_order_is_resent(chat, cake, session_maker):
    chat.telegram.blocked.add(GROUP)
    order_id = await place_order(chat, cake)
    assert (await all_orders(session_maker))[0].admin_message_id is None

    chat.telegram.blocked.clear()
    async with session_maker() as session:
        old = datetime.now(UTC) - timedelta(minutes=5)
        await session.execute(update(Order).where(Order.id == order_id).values(created_at=old))
        await session.commit()
    await resend_pending(chat.bot, session_maker, GROUP)
    await resend_pending(chat.bot, session_maker, GROUP)
    assert len(chat.telegram.texts(GROUP)) == 1


async def test_cart_keeps_lines_and_asks_branch(chat, cake, session_maker):
    async with session_maker() as session:
        bun = Product(name="DEMO bulochka", price=18_000, category=Category(name="DEMO 2"))
        second = Branch(name="DEMO ikkinchi", address="DEMO", phone="+998000000000")
        session.add_all([bun, second])
        await session.commit()
        bun_id = bun.id
    await chat.press(f"b:{cake}")
    await chat.say("2")
    await chat.say(ui.SKIP)
    await chat.say("/start")  # корзина переживает /start и отмену
    await chat.press(f"b:{bun_id}")
    await chat.say("3")
    assert "Jami: 294 000 so‘m" in chat.last()

    await chat.press("co")
    assert chat.last() == "Qaysi filialdan?"
    steps = ("DEMO ikkinchi", a_day(), "15:00", ui.PICKUP, "90 123 45 67", ui.NO_PROMO, ui.CONFIRM)
    for text in steps:
        await chat.say(text)
    [order] = await all_orders(session_maker)
    assert (order.branch_name, order.total_price) == ("DEMO ikkinchi", 294_000)


async def test_removed_line_button_pressed_twice(chat, cake):
    await chat.press(f"b:{cake}")
    await chat.say("1")
    await chat.say(ui.SKIP)
    await chat.press(f"b:{cake}")
    await chat.say("1")
    await chat.say("Boshqa yozuv")
    first = chat.telegram.calls[-1].reply_markup.inline_keyboard[0][0].callback_data
    await chat.press(first)
    await chat.press(first)
    assert "Boshqa yozuv" in chat.last() and "Jami: 120 000 so‘m" in chat.last()


async def test_site_order_goes_to_group_at_once(chat, cake, session_maker):
    order_id = await place_order(chat, cake)
    async with session_maker() as session:
        await session.execute(
            update(Order).where(Order.id == order_id).values(tg_user_id=None, admin_message_id=None)
        )
        await session.commit()
    chat.telegram.calls.clear()
    await resend_pending(chat.bot, session_maker, GROUP)
    assert "сайт" in chat.last(GROUP)
    await chat.press(f"o:a:{order_id}", user_id=ADMIN, chat_id=GROUP)
    assert "по телефону" in chat.last(GROUP) and chat.telegram.texts(CLIENT) == []


async def menu_of_three(session_maker, media_dir, photos: bool = True) -> tuple[int, list[int]]:
    (media_dir / "products").mkdir(exist_ok=True)
    category = Category(name="DEMO")
    products = []
    for number in range(3):
        path = f"products/{number}.jpg" if photos else None
        if path:
            (media_dir / path).write_bytes(b"jpeg")
        products.append(
            Product(
                name=f"DEMO {number}",
                price=1000,
                image_path=path,
                sort_order=number,
                category=category,
            )
        )
    async with session_maker() as session:
        session.add_all(products)
        await session.commit()
        return category.id, [product.id for product in products]


def buttons(call) -> dict[str, str]:
    return {
        button.text: button.callback_data
        for row in call.reply_markup.inline_keyboard
        for button in row
    }


async def test_paging_edits_the_same_message(chat, session_maker):
    category_id, (first, second, third) = await menu_of_three(session_maker, chat.data["media_dir"])

    # из текстового списка категорий: новое сообщение с фото, список удаляется
    await chat.press(f"c:{category_id}")
    [card, removed] = chat.telegram.calls[-2:]
    assert isinstance(card, SendPhoto) and isinstance(removed, DeleteMessage)
    assert "DEMO 0" in card.caption and "1 000 so‘m" in card.caption
    keys = buttons(card)
    assert keys["1/3"] == "noop" and keys["⬅️ Orqaga"] == "m"
    assert keys["▶️"] == f"p:{second}" and keys["◀️"] == f"p:{third}"

    chat.telegram.calls.clear()
    await chat.press(keys["▶️"], on_photo=True)
    [_, edited] = chat.telegram.calls
    assert isinstance(edited, EditMessageMedia) and "DEMO 1" in edited.media.caption
    assert buttons(edited)["2/3"] == "noop"


async def test_file_id_is_cached_and_reused(chat, session_maker):
    _, (first, *_) = await menu_of_three(session_maker, chat.data["media_dir"])
    await chat.press(f"p:{first}", on_photo=True)
    async with session_maker() as session:
        file_id = (await session.get(Product, first)).telegram_file_id
    assert file_id

    chat.telegram.calls.clear()
    await chat.press(f"p:{first}", on_photo=True)
    assert chat.telegram.calls[-1].media.media == file_id


async def test_product_without_photo_is_a_text_card(chat, session_maker, caplog):
    category_id, (first, second, _) = await menu_of_three(
        session_maker, chat.data["media_dir"], photos=False
    )
    await chat.press(f"c:{category_id}")
    card = chat.telegram.calls[-1]
    assert isinstance(card, EditMessageText) and "DEMO 0" in card.text
    assert buttons(card)["▶️"] == f"p:{second}"
    assert f"Товар {first}: фото нет" in caplog.text


async def test_failed_photo_falls_back_to_text(chat, session_maker, caplog):
    _, (first, *_) = await menu_of_three(session_maker, chat.data["media_dir"])
    chat.telegram.photos_fail = True
    await chat.say(f"/start p_{first}")
    assert "DEMO 0" in chat.last()
    assert "фото не отправлено: TelegramBadRequest" in caplog.text


async def test_promo_code_in_bot(chat, cake, session_maker):
    async with session_maker() as session:
        session.add(PromoCode(code="DEMO10", percent=10, max_uses=1))
        await session.commit()
    await fill_until_confirm(chat, cake)
    await chat.say(ui.BACK)
    await chat.say("demo-yoq")
    assert "promokod yo‘q" in chat.last()
    await chat.say("demo10")
    assert "Promokod DEMO10: −18 000 so‘m" in chat.last()
    await chat.say(ui.CONFIRM)
    [order] = await all_orders(session_maker)
    assert (order.discount, order.total_price) == (18_000, 162_000)
    assert "Promokod DEMO10" in chat.telegram.texts(GROUP)[0]


async def test_variant_step_in_bot(chat, cake, session_maker):
    async with session_maker() as session:
        product = await session.get(Product, cake)
        product.variants = [ProductVariant(name="DEMO katta", price=150_000)]
        await session.commit()
    await chat.press(f"b:{cake}")
    assert chat.last() == "Qaysi biri?"
    await chat.say("boshqa")
    assert "Tugmalardan" in chat.last()
    await chat.say("DEMO katta — 150 000 so‘m")
    await chat.say("2")
    await chat.say(ui.SKIP)
    assert "DEMO tort (DEMO katta): 2 kg = 300 000 so‘m" in "\n".join(chat.telegram.texts(CLIENT))


async def test_pretty_menu_card_and_contacts(chat, session_maker):
    category_id, (first, *_) = await menu_of_three(session_maker, chat.data["media_dir"])
    async with session_maker() as session:
        session.add(Category(name="DEMO Tortlar", sort_order=1))
        (await session.get(Product, first)).is_hit = True
        await session.commit()

    await chat.say("/start")
    welcome = next(call for call in chat.telegram.calls if isinstance(call, SendPhoto))
    assert "Mehribon Boutique Cafe" in welcome.caption and welcome.caption_entities
    menu = chat.telegram.calls[-1]
    rows = menu.reply_markup.inline_keyboard
    assert rows[0][0].text == "🍰 DEMO · 3"  # пустая категория в меню не попадает

    await chat.press(f"p:{first}", on_photo=True)
    card = chat.telegram.calls[-1].media
    assert card.caption.startswith("DEMO 0  🔥 Xit") and card.caption_entities[0].type == "bold"
    add = chat.telegram.calls[-1].reply_markup.inline_keyboard[1][0]
    assert add.callback_data == f"b:{first}" and add.style == "success"

    await chat.say(ui.CONTACT)
    assert "Biz bilan bog‘laning" in chat.last()
