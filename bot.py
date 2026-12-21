import asyncio
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from urllib.parse import urlparse

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.utils.token import TokenValidationError
from aiogram.types import (
    Message, CallbackQuery, ReplyKeyboardMarkup, KeyboardButton,
    InlineKeyboardMarkup, InlineKeyboardButton, InputMediaPhoto
)

# ================= НАСТРОЙКАЛАР =================
TOKEN = os.getenv("BOT_TOKEN", "").strip().strip("\"'")
if not TOKEN:
    raise RuntimeError("BOT_TOKEN муҳит ўзгарувчиси белгиланмаган.")

ADMIN_ID = 1213760743
CHANNEL_ID = "@UZ_GM_onlayn"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.getenv("DB_PATH", "avtoon.db")
DB_NAME = DB_PATH if os.path.isabs(DB_PATH) else os.path.join(BASE_DIR, DB_PATH)
MAX_PHOTOS = 10

try:
    bot = Bot(token=TOKEN)
except TokenValidationError as error:
    raise RuntimeError(
        "BOT_TOKEN нотўғри. Railway Variables'даги BOT_TOKEN ни "
        "@BotFather берган амалдаги токенга алмаштиринг."
    ) from error
dp = Dispatcher(storage=MemoryStorage())


# ================= МАЪЛУМОТЛАР БАЗАСИ =================
@contextmanager
def db():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cars (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                brand TEXT NOT NULL,
                position TEXT,
                paint TEXT,
                color TEXT,
                year TEXT,
                mileage TEXT,
                fuel TEXT,
                price TEXT,
                phone TEXT,
                location TEXT,
                photos TEXT,
                channel_ids TEXT,
                created_at TEXT,
                status TEXT NOT NULL DEFAULT 'published',
                seller_user_id INTEGER
            )
        """)
        car_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(cars)")
        }
        if "status" not in car_columns:
            conn.execute(
                "ALTER TABLE cars ADD COLUMN status TEXT NOT NULL "
                "DEFAULT 'published'"
            )
        if "seller_user_id" not in car_columns:
            conn.execute("ALTER TABLE cars ADD COLUMN seller_user_id INTEGER")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS channels (
                channel_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                added_at TEXT NOT NULL,
                invite_link TEXT
            )
        """)
        channel_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(channels)")
        }
        if "invite_link" not in channel_columns:
            conn.execute("ALTER TABLE channels ADD COLUMN invite_link TEXT")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS car_channel_posts (
                car_id INTEGER NOT NULL,
                channel_id TEXT NOT NULL,
                message_ids TEXT NOT NULL,
                PRIMARY KEY (car_id, channel_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS admin_replies (
                admin_message_id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS buyer_conversations (
                user_id INTEGER PRIMARY KEY
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS buyer_inquiries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                car_id INTEGER NOT NULL,
                seller_user_id INTEGER NOT NULL,
                buyer_user_id INTEGER NOT NULL,
                buyer_name TEXT NOT NULL,
                buyer_username TEXT,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS bot_migrations (
                name TEXT PRIMARY KEY
            )
        """)
        seeded_channels = conn.execute(
            "SELECT 1 FROM bot_migrations WHERE name = ?",
            ("default_channel_v1",)
        ).fetchone()
        if not seeded_channels:
            conn.execute(
                "INSERT OR IGNORE INTO channels "
                "(channel_id, title, added_at, invite_link) VALUES (?, ?, ?, ?)",
                (
                    CHANNEL_ID,
                    CHANNEL_ID,
                    datetime.now().isoformat(timespec="seconds"),
                    f"https://t.me/{CHANNEL_ID[1:]}"
                    if CHANNEL_ID.startswith("@") else None
                )
            )
            conn.execute(
                "INSERT INTO bot_migrations (name) VALUES (?)",
                ("default_channel_v1",)
            )
        for car in conn.execute("SELECT id, channel_ids FROM cars"):
            try:
                message_ids = json.loads(car["channel_ids"] or "[]")
            except json.JSONDecodeError:
                message_ids = []
            if isinstance(message_ids, list) and message_ids:
                conn.execute(
                    "INSERT OR IGNORE INTO car_channel_posts "
                    "(car_id, channel_id, message_ids) VALUES (?, ?, ?)",
                    (car["id"], CHANNEL_ID, json.dumps(message_ids))
                )
        if CHANNEL_ID.startswith("@"):
            conn.execute(
                "UPDATE channels SET invite_link = COALESCE(invite_link, ?) "
                "WHERE channel_id = ?",
                (f"https://t.me/{CHANNEL_ID[1:]}", CHANNEL_ID)
            )
        migrated = conn.execute(
            "SELECT 1 FROM bot_migrations WHERE name = ?",
            ("buyer_conversations_v1",)
        ).fetchone()
        if not migrated:
            conn.execute("""
                INSERT OR IGNORE INTO buyer_conversations (user_id)
                SELECT DISTINCT user_id FROM admin_replies
            """)
            conn.execute(
                "INSERT INTO bot_migrations (name) VALUES (?)",
                ("buyer_conversations_v1",)
            )


def get_car(car_id):
    with db() as conn:
        return conn.execute(
            "SELECT * FROM cars WHERE id = ?", (car_id,)
        ).fetchone()


def get_all_cars(limit=30):
    with db() as conn:
        return conn.execute(
            "SELECT * FROM cars ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()


def get_pending_cars(limit=30):
    with db() as conn:
        return conn.execute(
            "SELECT * FROM cars WHERE status = 'pending' "
            "ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()


def get_seller_cars(user_id, limit=20):
    with db() as conn:
        return conn.execute(
            "SELECT * FROM cars WHERE seller_user_id = ? "
            "ORDER BY id DESC LIMIT ?", (user_id, limit)
        ).fetchall()


def format_car(car):
    return (
        f"🚘 Модель: {car['brand']}\n"
        f"🔢 Позиция: {car['position']}\n"
        f"🔄 Краска: {car['paint']}\n"
        f"♻️ Ранги: {car['color']}\n"
        f"📅 Йили: {car['year']}\n"
        f"🛣 Пробег: {car['mileage']}\n"
        f"⛽ Ёқилғи: {car['fuel']}\n"
        f"💰 Нарх: {car['price']}\n"
        f"📞 Телефон: {car['phone']}\n"
        f"📍 Манзил: {car['location']}\n"
        f"🆔 Эълон рақами: {car['id']}\n\n"
        "‼️ Машинани кўрмасдан туриб пул юборманг.\n"
        "Админ савдо учун жавобгар эмас."
    )


def format_seller_info(user):
    username = f"@{user.username}" if user.username else "Username йўқ"
    return (
        "👤 Сотувчи:\n"
        f"• Исм: {user.full_name}\n"
        f"• Username: {username}\n"
        f"• Telegram ID: {user.id}"
    )


def save_car(data, photos, status="published", seller_user_id=None):
    with db() as conn:
        cur = conn.execute("""
            INSERT INTO cars
            (brand, position, paint, color, year, mileage, fuel,
             price, phone, location, photos, channel_ids, created_at,
             status, seller_user_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            data["brand"], data["position"], data["paint"], data["color"],
            data["year"], data["mileage"], data["fuel"], data["price"],
            data["phone"], data["location"], json.dumps(photos), "[]",
            datetime.now().strftime("%Y-%m-%d %H:%M"), status, seller_user_id
        ))
        return cur.lastrowid


def update_car_field(car_id, field, value):
    allowed = {
        "brand", "position", "paint", "color", "year",
        "mileage", "fuel", "price", "phone", "location"
    }
    if field not in allowed:
        return
    with db() as conn:
        conn.execute(
            f"UPDATE cars SET {field} = ? WHERE id = ?",
            (value, car_id)
        )


def save_channel_ids(car_id, ids):
    with db() as conn:
        conn.execute(
            "UPDATE cars SET channel_ids = ? WHERE id = ?",
            (json.dumps(ids), car_id)
        )


def get_channels():
    with db() as conn:
        return conn.execute(
            "SELECT channel_id, title, invite_link FROM channels "
            "ORDER BY added_at, title"
        ).fetchall()


def add_channel(channel_id, title, invite_link):
    with db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO channels "
            "(channel_id, title, added_at, invite_link) VALUES (?, ?, ?, ?)",
            (
                str(channel_id), title,
                datetime.now().isoformat(timespec="seconds"), invite_link
            )
        )


def remove_channel(channel_id):
    with db() as conn:
        conn.execute(
            "DELETE FROM channels WHERE channel_id = ?", (str(channel_id),)
        )


def get_car_channel_posts(car_id):
    with db() as conn:
        rows = conn.execute(
            "SELECT channel_id, message_ids FROM car_channel_posts "
            "WHERE car_id = ?", (car_id,)
        ).fetchall()
    return {
        row["channel_id"]: json.loads(row["message_ids"])
        for row in rows
    }


def save_car_channel_posts(car_id, channel_id, message_ids):
    with db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO car_channel_posts "
            "(car_id, channel_id, message_ids) VALUES (?, ?, ?)",
            (car_id, str(channel_id), json.dumps(message_ids))
        )


def clear_car_channel_posts(car_id):
    with db() as conn:
        conn.execute(
            "DELETE FROM car_channel_posts WHERE car_id = ?", (car_id,)
        )
        conn.execute("UPDATE cars SET channel_ids = '[]' WHERE id = ?", (car_id,))


def update_car_status(car_id, status):
    with db() as conn:
        conn.execute(
            "UPDATE cars SET status = ? WHERE id = ?", (status, car_id)
        )


def delete_car_db(car_id):
    with db() as conn:
        conn.execute(
            "DELETE FROM buyer_inquiries WHERE car_id = ?", (car_id,)
        )
        conn.execute("DELETE FROM cars WHERE id = ?", (car_id,))


def save_admin_reply_link(message_id, user_id):
    with db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO admin_replies VALUES (?, ?)",
            (message_id, user_id)
        )


def get_admin_reply_user(message_id):
    with db() as conn:
        row = conn.execute(
            "SELECT user_id FROM admin_replies WHERE admin_message_id = ?",
            (message_id,)
        ).fetchone()
        return row["user_id"] if row else None


def save_buyer_conversation(user_id):
    with db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO buyer_conversations (user_id) VALUES (?)",
            (user_id,)
        )


def has_buyer_conversation(user_id):
    with db() as conn:
        return conn.execute(
            "SELECT 1 FROM buyer_conversations WHERE user_id = ?",
            (user_id,)
        ).fetchone() is not None


def get_buyer_conversations(limit=30):
    with db() as conn:
        return conn.execute(
            "SELECT user_id FROM buyer_conversations "
            "ORDER BY rowid DESC LIMIT ?",
            (limit,)
        ).fetchall()


def save_buyer_inquiry(car, user, message):
    content = message.text or message.caption or f"📎 {message.content_type}"
    with db() as conn:
        cur = conn.execute("""
            INSERT INTO buyer_inquiries
            (car_id, seller_user_id, buyer_user_id, buyer_name,
             buyer_username, message, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            car["id"], car["seller_user_id"], user.id, user.full_name,
            user.username, content,
            datetime.now().strftime("%Y-%m-%d %H:%M")
        ))
        return cur.lastrowid


def get_seller_inquiries(seller_user_id, limit=20):
    with db() as conn:
        return conn.execute("""
            SELECT buyer_inquiries.*, cars.brand
            FROM buyer_inquiries
            JOIN cars ON cars.id = buyer_inquiries.car_id
            WHERE buyer_inquiries.seller_user_id = ?
            ORDER BY buyer_inquiries.id DESC LIMIT ?
        """, (seller_user_id, limit)).fetchall()


def get_recent_buyer_inquiries(limit=20):
    with db() as conn:
        return conn.execute("""
            SELECT buyer_inquiries.*, cars.brand
            FROM buyer_inquiries
            JOIN cars ON cars.id = buyer_inquiries.car_id
            WHERE buyer_inquiries.id = (
                SELECT MAX(latest.id)
                FROM buyer_inquiries AS latest
                WHERE latest.buyer_user_id = buyer_inquiries.buyer_user_id
                  AND latest.car_id = buyer_inquiries.car_id
            )
            ORDER BY buyer_inquiries.id DESC LIMIT ?
        """, (limit,)).fetchall()


def delete_buyer_conversation(user_id):
    with db() as conn:
        conn.execute(
            "DELETE FROM buyer_conversations WHERE user_id = ?", (user_id,)
        )


async def send_car_to_channel(car, channel_id):
    photos = json.loads(car["photos"] or "[]")
    caption = format_car(car)
    if len(photos) == 1:
        sent = await bot.send_photo(channel_id, photos[0], caption=caption)
        channel_ids = [sent.message_id]
    elif photos:
        media = [
            InputMediaPhoto(
                media=photo, caption=caption if index == 0 else None
            )
            for index, photo in enumerate(photos)
        ]
        sent_group = await bot.send_media_group(channel_id, media)
        channel_ids = [item.message_id for item in sent_group]
    else:
        sent = await bot.send_message(channel_id, caption)
        channel_ids = [sent.message_id]

    try:
        button_message = await bot.send_message(
            channel_id,
            f"🚘 {car['brand']} — эълон №{car['id']}",
            reply_markup=contact_keyboard(car["id"])
        )
    except Exception as error:
        cleanup_errors = []
        for message_id in channel_ids:
            try:
                await bot.delete_message(channel_id, message_id)
            except Exception as cleanup_error:
                cleanup_errors.append(str(cleanup_error))
        if cleanup_errors:
            raise RuntimeError(
                f"Contact button failed ({error}); partial channel post "
                f"could not be cleaned up: {'; '.join(cleanup_errors)}"
            ) from error
        raise
    channel_ids.append(button_message.message_id)
    return channel_ids


async def publish_car_to_channels(car):
    channels = get_channels()
    existing_posts = get_car_channel_posts(car["id"])
    sent_channels = []
    errors = []
    for channel in channels:
        channel_id = channel["channel_id"]
        if existing_posts.get(channel_id):
            continue
        try:
            message_ids = await send_car_to_channel(car, channel_id)
            save_car_channel_posts(car["id"], channel_id, message_ids)
            if channel_id == CHANNEL_ID:
                save_channel_ids(car["id"], message_ids)
            sent_channels.append(channel["title"])
        except Exception as error:
            errors.append((channel["title"], str(error)))
    return sent_channels, errors


async def delete_car_posts_from_channels(car_id):
    errors = []
    posts = get_car_channel_posts(car_id)
    for channel_id, message_ids in posts.items():
        for message_id in message_ids:
            try:
                await bot.delete_message(channel_id, message_id)
            except Exception as error:
                errors.append((channel_id, str(error)))
    clear_car_channel_posts(car_id)
    return errors


# ================= ҲОЛАТЛАР =================
class CarForm(StatesGroup):
    brand = State()
    position = State()
    paint = State()
    color = State()
    year = State()
    mileage = State()
    fuel = State()
    price = State()
    phone = State()
    location = State()
    photo = State()


class ContactForm(StatesGroup):
    message = State()


class SearchForm(StatesGroup):
    query = State()


class EditForm(StatesGroup):
    value = State()


class AdminChat(StatesGroup):
    message = State()


class ChannelForm(StatesGroup):
    identifier = State()
    invite_link = State()
    confirm = State()


class SellerSubscription(StatesGroup):
    channels = State()


# ================= КЛАВИАТУРАЛАР =================
def main_menu(is_admin=False):
    rows = [
        [KeyboardButton(text="🔍 Машина қидириш")],
        [KeyboardButton(text="📢 Барча эълонлар")],
        [KeyboardButton(text="📞 Администраторга ёзиш")],
        [KeyboardButton(text="🚘 Машина сотиш")],
        [KeyboardButton(text="📋 Менинг эълонларим")]
    ]
    if is_admin:
        rows.append([KeyboardButton(text="⚙️ Администратор панели")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def admin_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📥 Янги эълонлар", callback_data="admin:pending")],
        [InlineKeyboardButton(text="➕ Эълон қўшиш", callback_data="admin:add")],
        [InlineKeyboardButton(text="✏️ Эълонни таҳрирлаш", callback_data="admin:editlist")],
        [InlineKeyboardButton(text="🗑 Эълонни ўчириш", callback_data="admin:deletelist")],
        [InlineKeyboardButton(text="📣 Каналларни бошқариш", callback_data="admin:channels")],
        [InlineKeyboardButton(text="📩 Харидор мурожаатлари", callback_data="admin:buyers")],
        [InlineKeyboardButton(text="📊 Статистика", callback_data="admin:stats")]
    ])


def channel_menu(channels):
    rows = [
        [InlineKeyboardButton(
            text=f"🗑 {channel['title'][:24]}",
            callback_data=f"admin:channel:remove:{channel['channel_id']}"
        )]
        for channel in channels
    ]
    rows.append([
        InlineKeyboardButton(
            text="➕ Канал қўшиш",
            callback_data="admin:channel:add"
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def channel_confirmation_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="✅ Канални қўшиш",
            callback_data="admin:channel:confirm"
        ),
        InlineKeyboardButton(
            text="❌ Бекор қилиш",
            callback_data="admin:channel:cancel"
        )
    ]])


def subscription_keyboard(channels):
    rows = []
    for channel in channels:
        invite_link = channel["invite_link"]
        if invite_link:
            rows.append([InlineKeyboardButton(
                text=f"📢 {channel['title'][:30]}",
                url=invite_link
            )])
    rows.append([InlineKeyboardButton(
        text="✅ Барчасига обуна бўлдим",
        callback_data="seller:check_subscriptions"
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def contact_keyboard(car_id):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="✉️ Шу машина бўйича администраторга ёзиш",
            callback_data=f"contact:{car_id}"
        )]
    ])


def seller_review_keyboard(car_id):
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="✅ Тасдиқлаш",
                callback_data=f"seller:approve:{car_id}"
            ),
            InlineKeyboardButton(
                text="❌ Рад этиш",
                callback_data=f"seller:reject:{car_id}"
            )
        ]
    ])


def seller_broadcast_keyboard(car_id):
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="✅ Барча каналларга юбориш",
                callback_data=f"seller:publish:{car_id}"
            ),
            InlineKeyboardButton(
                text="↩️ Қайтиш",
                callback_data=f"seller:cancelpublish:{car_id}"
            )
        ]
    ])


MENU_ACTIONS = {
    "🔍 Машина қидириш",
    "📢 Барча эълонлар",
    "📞 Администраторга ёзиш",
    "🚘 Машина сотиш",
    "📋 Менинг эълонларим",
    "⚙️ Администратор панели"
}


@dp.message(F.text.in_(MENU_ACTIONS))
async def route_menu_action(message: Message, state: FSMContext):
    await state.clear()
    handlers = {
        "🔍 Машина қидириш": search_start,
        "📢 Барча эълонлар": show_channel,
        "📞 Администраторга ёзиш": contact_admin_general,
        "🚘 Машина сотиш": start_seller_listing,
        "📋 Менинг эълонларим": show_seller_listings,
        "⚙️ Администратор панели": open_admin_panel
    }
    await handlers[message.text](message, state)


# ================= УМУМИЙ БУЙРУҚЛАР =================
@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "🚘 AVTOON UZ — автомобиль савдо ботига хуш келибсиз!\n\n"
        "Машина қидиринг ёки администраторга мурожаат қилинг.",
        reply_markup=main_menu(message.from_user.id == ADMIN_ID)
    )


@dp.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    data = await state.get_data()
    data_state = await state.get_state()
    if data_state == "AdminChat:message":
        user_id = data.get("admin_chat_user_id")
        if user_id:
            delete_buyer_conversation(user_id)
    else:
        delete_buyer_conversation(message.from_user.id)
    await state.clear()
    await message.answer("❎ Амал бекор қилинди.", reply_markup=main_menu(
        message.from_user.id == ADMIN_ID
    ))


@dp.message(
    F.text,
    F.text.lower().in_((
        "cancel", "cane", "stop", "tugatish", "toxtatish",
        "бекор", "бекор қилиш", "суҳбатни тугатиш"
    ))
)
async def cancel_by_text(message: Message, state: FSMContext):
    data = await state.get_data()
    data_state = await state.get_state()
    if data_state == "AdminChat:message":
        user_id = data.get("admin_chat_user_id")
        if user_id:
            delete_buyer_conversation(user_id)
    else:
        delete_buyer_conversation(message.from_user.id)
    await state.clear()
    await message.answer(
        "❎ Суҳбат тугатилди.",
        reply_markup=main_menu(message.from_user.id == ADMIN_ID)
    )


@dp.message(Command("admin"))
async def admin_command(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        await message.answer("⛔ Администратор панелига рухсат йўқ.")
        return
    await state.clear()
    await message.answer("⚙️ Администратор панели:", reply_markup=admin_menu())


# ================= ЭЪЛОН ҚЎШИШ =================
@dp.message(F.text == "⚙️ Администратор панели")
async def open_admin_panel(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    await state.clear()
    await message.answer("⚙️ Администратор панели:", reply_markup=admin_menu())


@dp.callback_query(F.data == "admin:pending")
async def admin_pending_list(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()

    cars = get_pending_cars()
    if not cars:
        await callback.message.answer("📥 Кўриб чиқиш учун янги эълон йўқ.")
        await callback.answer()
        return

    await callback.message.answer(f"📥 Кўриб чиқиш керак бўлган эълонлар: {len(cars)}")
    for car in cars:
        seller_id = car["seller_user_id"] or "номаълум"
        caption = (
            f"📥 Янги сотув эълони №{car['id']}\n"
            f"👤 Сотувчи ID: {seller_id}\n\n"
            f"{format_car(car)}"
        )
        photos = json.loads(car["photos"] or "[]")
        if photos:
            await bot.send_photo(
                callback.message.chat.id,
                photos[0],
                caption=caption,
                reply_markup=seller_review_keyboard(car["id"])
            )
        else:
            await callback.message.answer(
                caption, reply_markup=seller_review_keyboard(car["id"])
            )
    await callback.answer()


@dp.callback_query(F.data == "admin:channels")
async def admin_manage_channels(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    channels = get_channels()
    text = "📣 Каналлар рўйхати:"
    if channels:
        text += "\n" + "\n".join(
            f"• {channel['title']} ({channel['channel_id']})"
            for channel in channels
        )
    else:
        text += "\nҲали канал қўшилмаган."
    await callback.message.answer(text, reply_markup=channel_menu(channels))
    await callback.answer()


@dp.callback_query(F.data == "admin:channel:add")
async def admin_add_channel(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    await state.set_state(ChannelForm.identifier)
    await callback.message.answer(
        "Канал ҳаволасини (https://t.me/kanal ёки @kanal) юборинг.\n"
        "Ёпиқ канал учун -100... кўринишидаги ID'сини киритинг. "
        "Бот канал администратори бўлиб, пост ёзиш ҳуқуқига эга бўлиши шарт."
    )
    await callback.answer()


def parse_channel_identifier(value):
    value = value.strip()
    if value.startswith("@") and len(value) > 1:
        return value, None
    if value.startswith("-100") and value[1:].isdigit():
        return int(value), None

    url = value if "://" in value else f"https://{value}"
    parsed = urlparse(url)
    if parsed.netloc.lower() not in {
        "t.me", "www.t.me", "telegram.me", "www.telegram.me"
    }:
        return None, "Канал ҳаволаси ёки @username киритинг."
    parts = [part for part in parsed.path.split("/") if part]
    if not parts:
        return None, "Ҳаволада канал номи топилмади."
    if parts[0].startswith("+") or parts[0] == "joinchat":
        return None, (
            "Ёпиқ канал invite ҳаволаси орқали аниқланмайди. "
            "Аввал каналнинг -100... ID'сини киритинг."
        )
    if parts[0] == "s" and len(parts) > 1:
        parts.pop(0)
    if parts[0] == "c" and len(parts) > 1 and parts[1].isdigit():
        return int(f"-100{parts[1]}"), None
    if parts[0] in {"share", "iv"}:
        return None, "Бу Telegram ҳаволаси канал ҳаволаси эмас."
    return f"@{parts[0]}", None


async def show_channel_preview(message: Message, state: FSMContext, data):
    invite_link = data.get("pending_channel_invite_link")
    if not invite_link:
        await state.set_state(ChannelForm.invite_link)
        await message.answer(
            "Бу ёпиқ каналга обуна бўлиш учун таклиф ҳаволасини юборинг "
            "(https://t.me/+...)."
        )
        return

    await state.set_state(ChannelForm.confirm)
    description = data.get("pending_channel_description") or "Тавсиф йўқ"
    caption = (
        f"📣 Канал: {data['pending_channel_title']}\n"
        f"🆔 ID: {data['pending_channel_id']}\n"
        f"🔗 {invite_link}\n\n"
        f"ℹ️ {description[:500]}\n\n"
        "Канални ботга улашни тасдиқлайсизми?"
    )
    photo_id = data.get("pending_channel_photo_id")
    if photo_id:
        try:
            await bot.send_photo(
                message.chat.id,
                photo_id,
                caption=caption,
                reply_markup=channel_confirmation_keyboard()
            )
            return
        except Exception as error:
            await message.answer(f"Канал расмини юбориб бўлмади: {error}")
    await message.answer(
        caption, reply_markup=channel_confirmation_keyboard()
    )


@dp.message(ChannelForm.identifier, F.from_user.id == ADMIN_ID, F.text)
async def save_channel(message: Message, state: FSMContext):
    identifier = message.text.strip()
    chat_id, parse_error = parse_channel_identifier(identifier)
    if parse_error:
        await message.answer(f"❗ {parse_error}")
        return

    try:
        chat = await bot.get_chat(chat_id)
        bot_user = await bot.get_me()
        membership = await bot.get_chat_member(chat.id, bot_user.id)
        can_post = getattr(membership, "can_post_messages", True)
        if membership.status not in ("administrator", "creator") or not can_post:
            await message.answer(
                "❌ Бот бу каналга пост жойлай олмайди. "
                "Уни каналга администратор қилиб қўшинг ва пост ёзиш "
                "ҳуқуқини беринг."
            )
            return
        title = chat.title or identifier
        channel_id = str(chat.id)
        if (
            CHANNEL_ID.startswith("@")
            and chat.username
            and chat.username.casefold() == CHANNEL_ID[1:].casefold()
        ):
            channel_id = CHANNEL_ID

        public_link = (
            f"https://t.me/{chat.username}" if chat.username else None
        )
        await state.update_data(
            pending_channel_id=channel_id,
            pending_channel_title=title,
            pending_channel_description=getattr(chat, "description", None),
            pending_channel_photo_id=(
                chat.photo.big_file_id if chat.photo else None
            ),
            pending_channel_invite_link=(
                public_link or getattr(chat, "invite_link", None)
            )
        )
        await show_channel_preview(message, state, await state.get_data())
    except Exception as error:
        await message.answer(
            f"❌ Канални қўшиб бўлмади: {error}\n"
            "Канал ID'сини текширинг ва ботни каналга администратор қилинг."
        )


@dp.message(ChannelForm.invite_link, F.from_user.id == ADMIN_ID, F.text)
async def save_private_channel_invite(message: Message, state: FSMContext):
    invite_link = message.text.strip()
    url = invite_link if "://" in invite_link else f"https://{invite_link}"
    parsed = urlparse(url)
    if (
        parsed.netloc.lower() not in {"t.me", "www.t.me", "telegram.me"}
        or not parsed.path.strip("/")
    ):
        await message.answer(
            "❗ https://t.me/+... кўринишидаги таклиф ҳаволасини юборинг."
        )
        return

    await state.update_data(pending_channel_invite_link=url)
    await show_channel_preview(message, state, await state.get_data())


@dp.callback_query(F.data == "admin:channel:confirm")
async def confirm_channel(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    data = await state.get_data()
    channel_id = data.get("pending_channel_id")
    title = data.get("pending_channel_title")
    invite_link = data.get("pending_channel_invite_link")
    if not channel_id or not title or not invite_link:
        await callback.answer("Канал маълумоти топилмади.", show_alert=True)
        return
    if any(row["channel_id"] == channel_id for row in get_channels()):
        await state.clear()
        await callback.answer("Бу канал аввал уланган.", show_alert=True)
        await callback.message.edit_reply_markup(reply_markup=None)
        return

    try:
        await bot.send_message(
            channel_id,
            "✅ AVTOON UZ боти ушбу каналга уланди."
        )
    except Exception as error:
        await callback.message.answer(
            f"❌ Каналга уланиш хабарини юбориб бўлмади: {error}"
        )
        await callback.answer("Каналга хабар юборилмади.", show_alert=True)
        return

    add_channel(channel_id, title, invite_link)
    await state.clear()
    channels = get_channels()
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(
        f"✅ {title} канали уланди. Жами: {len(channels)} та канал.",
        reply_markup=channel_menu(channels)
    )
    await callback.answer("Канал қўшилди.")


@dp.callback_query(F.data == "admin:channel:cancel")
async def cancel_channel_add(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.answer("Канал қўшиш бекор қилинди.")


@dp.callback_query(F.data.startswith("admin:channel:remove:"))
async def admin_remove_channel(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    channel_id = callback.data.rsplit(":", 1)[1]
    remove_channel(channel_id)
    channels = get_channels()
    await callback.message.answer(
        f"✅ {channel_id} канали рўйхатдан ўчирилди.",
        reply_markup=channel_menu(channels)
    )
    await callback.answer()


@dp.callback_query(F.data == "admin:add")
async def admin_add_callback(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    await state.update_data(seller_submission=False)
    await state.set_state(CarForm.brand)
    await callback.message.answer("🚘 Машина моделини киритинг:")
    await callback.answer()


async def find_unsubscribed_channels(channels, user_id):
    retry_channels = []
    not_joined = []
    check_errors = []
    for channel in channels:
        try:
            member = await bot.get_chat_member(channel["channel_id"], user_id)
        except Exception as error:
            retry_channels.append(channel)
            check_errors.append((channel["title"], str(error)))
            continue
        is_member = (
            member.status in ("member", "administrator", "creator")
            or (
                member.status == "restricted"
                and getattr(member, "is_member", False)
            )
        )
        if not is_member:
            retry_channels.append(channel)
            not_joined.append(channel["title"])
    return retry_channels, not_joined, check_errors


@dp.message(F.text == "🚘 Машина сотиш")
async def start_seller_listing(message: Message, state: FSMContext):
    channels = get_channels()
    if not channels:
        await message.answer(
            "Ҳозирча эълон қабул қилинадиган каналлар белгиланмаган. "
            "Администраторга мурожаат қилинг.",
            reply_markup=main_menu(message.from_user.id == ADMIN_ID)
        )
        return

    retry_channels, not_joined, check_errors = (
        await find_unsubscribed_channels(channels, message.from_user.id)
    )
    await state.clear()
    await state.update_data(seller_submission=True)
    if not retry_channels:
        await state.set_state(CarForm.brand)
        await message.answer(
            "✅ Барча каналларга обуна эканингиз тасдиқланди.\n"
            "🚘 Машина моделини киритинг:"
        )
        return

    await state.set_state(SellerSubscription.channels)
    details = []
    if not_joined:
        details.append(
            "Ҳали обуна бўлмаган каналлар: " + ", ".join(not_joined)
        )
    if check_errors:
        details.append(
            "Айрим каналларда обунани текшириб бўлмади:\n"
            + "\n".join(
                f"• {title}: {error}" for title, error in check_errors
            )
        )
    await message.answer(
        "🚘 Машина эълонини юборишдан олдин қуйидаги каналларга обуна бўлинг."
        + ("\n❌ " + "\n".join(details) if details else "")
        + "\nСўнг «Барчасига обуна бўлдим» тугмасини босинг:",
        reply_markup=subscription_keyboard(retry_channels)
    )


@dp.callback_query(F.data == "seller:check_subscriptions")
async def check_seller_subscriptions(
    callback: CallbackQuery, state: FSMContext
):
    await callback.answer("Обуна текшириляпти...")
    await state.clear()
    user_id = callback.from_user.id
    channels = get_channels()
    if not channels:
        await callback.message.answer(
            "Каналлар рўйхати бўш. Администраторга мурожаат қилинг."
        )
        await state.clear()
        return

    retry_channels, not_joined, check_errors = (
        await find_unsubscribed_channels(channels, user_id)
    )

    if retry_channels:
        details = []
        if not_joined:
            details.append(
                "Ҳали обуна бўлмаган каналлар: " + ", ".join(not_joined)
            )
        if check_errors:
            details.append(
                "Айрим каналларда обунани текшириб бўлмади:\n"
                + "\n".join(
                    f"• {title}: {error}" for title, error in check_errors
                )
            )
        await callback.message.answer(
            "❌ " + "\n".join(details)
            + "\n\nКаналларга обуна бўлиб, қайта текширинг:",
            reply_markup=subscription_keyboard(retry_channels)
        )
        return

    await state.clear()
    await state.update_data(seller_submission=True)
    await state.set_state(CarForm.brand)
    await callback.message.answer(
        "✅ Барча каналларга обунага аъзо эканингиз тасдиқланди.\n"
        "🚘 Машина моделини киритинг:"
    )


@dp.message(CarForm.brand)
async def get_brand(message: Message, state: FSMContext):
    await state.update_data(brand=message.text)
    await state.set_state(CarForm.position)
    await message.answer("🔢 Позициясини киритинг:")


@dp.message(CarForm.position)
async def get_position(message: Message, state: FSMContext):
    await state.update_data(position=message.text)
    await state.set_state(CarForm.paint)
    await message.answer("🔄 Краска ҳолатини киритинг:")


@dp.message(CarForm.paint)
async def get_paint(message: Message, state: FSMContext):
    await state.update_data(paint=message.text)
    await state.set_state(CarForm.color)
    await message.answer("♻️ Машина рангини киритинг:")


@dp.message(CarForm.color)
async def get_color(message: Message, state: FSMContext):
    await state.update_data(color=message.text)
    await state.set_state(CarForm.year)
    await message.answer("📅 Машина йилини киритинг:")


@dp.message(CarForm.year)
async def get_year(message: Message, state: FSMContext):
    await state.update_data(year=message.text)
    await state.set_state(CarForm.mileage)
    await message.answer("🛣 Пробегини киритинг:")


@dp.message(CarForm.mileage)
async def get_mileage(message: Message, state: FSMContext):
    await state.update_data(mileage=message.text)
    await state.set_state(CarForm.fuel)
    await message.answer("⛽ Ёқилғи турини киритинг:")


@dp.message(CarForm.fuel)
async def get_fuel(message: Message, state: FSMContext):
    await state.update_data(fuel=message.text)
    await state.set_state(CarForm.price)
    await message.answer("💰 Нархини киритинг:")


@dp.message(CarForm.price)
async def get_price(message: Message, state: FSMContext):
    await state.update_data(price=message.text)
    await state.set_state(CarForm.phone)
    await message.answer("📞 Телефон рақамини киритинг:")


@dp.message(CarForm.phone)
async def get_phone(message: Message, state: FSMContext):
    await state.update_data(phone=message.text)
    await state.set_state(CarForm.location)
    await message.answer("📍 Шаҳар ёки туманни киритинг:")


@dp.message(CarForm.location)
async def get_location(message: Message, state: FSMContext):
    await state.update_data(location=message.text, photos=[])
    await state.set_state(CarForm.photo)
    await message.answer(
        f"📸 Машина расмларини юборинг (1 тадан {MAX_PHOTOS} тагача).\n"
        "Расмларни тугатгач «Тайёр» деб ёзинг."
    )


@dp.message(CarForm.photo, F.photo)
async def get_photo(message: Message, state: FSMContext):
    data = await state.get_data()
    photos = data.get("photos", [])
    if len(photos) >= MAX_PHOTOS:
        await message.answer(f"❗ Кўпи билан {MAX_PHOTOS} та расм юбориш мумкин.")
        return
    photos.append(message.photo[-1].file_id)
    await state.update_data(photos=photos)
    await message.answer(
        f"✅ {len(photos)} та расм қабул қилинди. "
        "Яна расм юборинг ёки «Тайёр» деб ёзинг."
    )


@dp.message(CarForm.photo, F.text)
async def finish_photos(message: Message, state: FSMContext):
    if message.text.strip().lower() not in ("тайёр", "tayyor"):
        await message.answer("Расм юборинг ёки «Тайёр» деб ёзинг.")
        return

    data = await state.get_data()
    photos = data.get("photos", [])
    if not photos:
        await message.answer("❗ Аввал камида битта расм юборинг.")
        return

    seller_submission = data.get("seller_submission", False)
    seller_user_id = message.from_user.id if seller_submission else None
    car_id = save_car(
        data,
        photos,
        status="pending" if seller_submission else "published",
        seller_user_id=seller_user_id
    )
    car = get_car(car_id)

    try:
        if seller_submission:
            seller_caption = (
                f"{format_seller_info(message.from_user)}\n\n"
                f"{format_car(car)}"
            )
            if len(photos) == 1:
                await bot.send_photo(
                    ADMIN_ID, photos[0], caption=seller_caption
                )
            else:
                media = [
                    InputMediaPhoto(
                        media=photo,
                        caption=seller_caption if index == 0 else None
                    )
                    for index, photo in enumerate(photos)
                ]
                await bot.send_media_group(ADMIN_ID, media)
            await bot.send_message(
                ADMIN_ID,
                f"📥 Янги сотув эълонини тасдиқланг ёки рад этинг "
                f"(№{car_id}).",
                reply_markup=seller_review_keyboard(car_id)
            )
            await message.answer(
                "📋 Сиз киритган машина маълумотлари:\n\n"
                f"{format_car(car)}\n\n"
                "✅ Эълонингиз администраторга юборилди. "
                f"Тасдиқлангач каналга чиқади. Рақами: {car_id}",
                reply_markup=main_menu(message.from_user.id == ADMIN_ID)
            )
        else:
            channels = get_channels()
            sent_channels, errors = await publish_car_to_channels(car)
            if not channels:
                await message.answer(
                    "❌ Каналлар қўшилмаган. Администратор панелида "
                    "аввал каналларни киритинг."
                )
            elif errors:
                await message.answer(
                    f"⚠️ Эълон {len(sent_channels)}/{len(channels)} та каналга "
                    "жойланди.\n"
                    + "\n".join(f"• {title}: {error}" for title, error in errors)
                )
            else:
                await message.answer(
                    f"✅ Эълон {len(channels)} та каналга жойланди!\n"
                    f"Эълон рақами: {car_id}",
                    reply_markup=main_menu(message.from_user.id == ADMIN_ID)
                )
    except Exception as error:
        await message.answer(
            f"❌ Эълонни юборишда хатолик:\n{error}\n\n"
            "Бот администраторда /start босилганини ва каналга пост "
            "жойлаш ҳуқуқи борлигини текширинг.",
            reply_markup=main_menu(message.from_user.id == ADMIN_ID)
        )
    await state.clear()


@dp.message(F.text == "📋 Менинг эълонларим")
async def show_seller_listings(message: Message, state: FSMContext):
    await state.clear()
    cars = get_seller_cars(message.from_user.id)
    if not cars:
        await message.answer(
            "📋 Сиз ҳали машина эълони юбормадингиз.",
            reply_markup=main_menu(message.from_user.id == ADMIN_ID)
        )
        return

    await message.answer(f"📋 Сизнинг эълонларингиз: {len(cars)} та.")
    status_labels = {
        "pending": "⏳ Администратор кўриб чиқяпти",
        "published": "✅ Каналларга жойланган",
        "rejected": "❌ Рад этилган"
    }
    for car in cars:
        status = status_labels.get(car["status"], car["status"])
        text = f"📋 Эълон ҳолати: {status}\n\n{format_car(car)}"
        photos = json.loads(car["photos"] or "[]")
        if photos:
            await bot.send_photo(message.chat.id, photos[0], caption=text)
        else:
            await message.answer(text)

    inquiries = get_seller_inquiries(message.from_user.id)
    if inquiries:
        await message.answer(f"📩 Машиналарингиз бўйича мурожаатлар: {len(inquiries)} та.")
        for inquiry in inquiries:
            username = (
                f"@{inquiry['buyer_username']}"
                if inquiry["buyer_username"] else "Username йўқ"
            )
            await message.answer(
                f"🚘 {inquiry['brand']} эълони №{inquiry['car_id']}\n"
                f"👤 Харидор: {inquiry['buyer_name']} ({username})\n"
                f"🆔 Telegram ID: {inquiry['buyer_user_id']}\n"
                f"🕒 {inquiry['created_at']}\n"
                f"💬 {inquiry['message'][:700]}"
            )


# ================= ХАРИДОРНИНГ АДМИНГА ХАБАРИ =================
@dp.callback_query(F.data.startswith("contact:"))
async def contact_from_car(callback: CallbackQuery, state: FSMContext):
    try:
        car_id = int(callback.data.split(":", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Эълон рақами нотўғри.", show_alert=True)
        return

    car = get_car(car_id)
    if not car:
        await callback.answer("Бу эълон топилмади.", show_alert=True)
        return

    await state.clear()
    await state.update_data(car_id=car_id)
    await state.set_state(ContactForm.message)
    await callback.message.answer(
        f"✉️ {car['brand']} бўйича администраторга хабарингизни ёзинг."
    )
    await callback.answer()


@dp.message(F.text == "📞 Администраторга ёзиш")
async def contact_admin_general(message: Message, state: FSMContext):
    await state.clear()
    await state.update_data(car_id=None)
    await state.set_state(ContactForm.message)
    await message.answer(
        "✉️ Администраторга юбормоқчи бўлган хабарингизни ёзинг.\n"
        "Масалан: Салом, машина ҳақида маълумот керак."
    )


@dp.message(ContactForm.message)
async def send_buyer_message(message: Message, state: FSMContext):
    user = message.from_user
    if user is None:
        await message.answer("Фойдаланувчи маълумотини аниқлаб бўлмади.")
        return

    data = await state.get_data()
    car_id = data.get("car_id")
    car = get_car(car_id) if car_id else None

    await forward_buyer_message(message, user, car_id, car)


async def forward_buyer_message(message: Message, user, car_id=None, car=None):
    username = f"@{user.username}" if user.username else "Username йўқ"
    try:
        header = (
            "📩 ЯНГИ ХАРИДОР МУРОЖААТИ\n\n"
            f"👤 Исм: {user.full_name}\n"
            f"🔗 Username: {username}\n"
            f"🆔 Telegram ID: {user.id}\n"
        )
        if car:
            header += (
                f"\n🚘 Қўрилган машина эълони:\n"
                f"{format_car(car)}\n"
            )
        text_notification = (
            f"{header}\n💬 Хабар:\n{message.text}"
            if message.text is not None else None
        )
        caption_notification = (
            f"{header}\n💬 Хабар:\n{message.caption}"
            if message.caption is not None else None
        )
        if text_notification is not None and len(text_notification) <= 4096:
            admin_message = await bot.send_message(
                ADMIN_ID, text_notification
            )
            reply_message_ids = [admin_message.message_id]
        elif (
            caption_notification is not None
            and len(caption_notification) <= 1024
        ):
            copied = await bot.copy_message(
                chat_id=ADMIN_ID,
                from_chat_id=message.chat.id,
                message_id=message.message_id,
                caption=caption_notification
            )
            reply_message_ids = [copied.message_id]
        else:
            copied = await bot.copy_message(
                chat_id=ADMIN_ID,
                from_chat_id=message.chat.id,
                message_id=message.message_id
            )
            admin_header = await bot.send_message(
                ADMIN_ID,
                f"{header}\n📨 Харидор хабари ID: {copied.message_id}\n"
                "👇 Харидорга жавоб бериш учун ушбу хабарга ёки "
                "ундан юқоридаги кўчирилган хабарга Reply қилинг."
            )
            reply_message_ids = [copied.message_id, admin_header.message_id]
        for reply_message_id in reply_message_ids:
            save_admin_reply_link(reply_message_id, user.id)
        save_buyer_conversation(user.id)
        inquiry_id = None
        if car and car["seller_user_id"]:
            inquiry_id = save_buyer_inquiry(car, user, message)
            try:
                await bot.send_message(
                    car["seller_user_id"],
                    f"📩 Янги харидор мурожаати (№{inquiry_id})\n"
                    f"🚘 {car['brand']} эълони №{car['id']}\n"
                    f"👤 {user.full_name}\n"
                    f"🔗 {username}\n"
                    f"🆔 Telegram ID: {user.id}"
                )
                await bot.copy_message(
                    chat_id=car["seller_user_id"],
                    from_chat_id=message.chat.id,
                    message_id=message.message_id
                )
            except Exception as error:
                print(
                    f"SELLER INQUIRY DELIVERY ERROR: inquiry_id={inquiry_id}: "
                    f"{type(error).__name__}: {error}"
                )
        await message.answer(
            "✅ Хабарингиз администраторга ва сотувчининг мурожаатлар "
            "рўйхатига юборилди. Жавоб олиш учун шу ерда ёзишни давом эттиринг.\n"
            "Суҳбатни тугатиш учун "
            "/cancel ёки «cancel» ёзинг.",
            reply_markup=main_menu(message.from_user.id == ADMIN_ID)
        )
        print(
            f"BUYER MESSAGE OK: user_id={user.id}, "
            f"admin_message={reply_message_ids[0]}"
        )
    except Exception as error:
        print(f"BUYER MESSAGE ERROR: user_id={user.id}: {type(error).__name__}: {error}")
        await message.answer(
            "❌ Хабарни администраторга юбориб бўлмади. "
            "Администратор ботни очиб /start босганини текширинг.\n"
            f"Хатолик: {error}"
        )


@dp.callback_query(F.data == "admin:buyers")
async def admin_buyer_list(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()

    buyers = get_buyer_conversations()
    inquiries = get_recent_buyer_inquiries()
    if not buyers and not inquiries:
        await callback.message.answer("Ҳали харидорлардан мурожаат келмаган.")
        await callback.answer()
        return

    if inquiries:
        await callback.message.answer("📩 Сўнгги машина бўйича мурожаатлар:")
        for inquiry in inquiries:
            username = (
                f"@{inquiry['buyer_username']}"
                if inquiry["buyer_username"] else "Username йўқ"
            )
            text = (
                f"🚘 {inquiry['brand']} эълони №{inquiry['car_id']}\n"
                f"👤 {inquiry['buyer_name']} ({username})\n"
                f"🆔 Telegram ID: {inquiry['buyer_user_id']}\n"
                f"🕒 {inquiry['created_at']}\n"
                f"💬 {inquiry['message'][:700]}"
            )
            keyboard = None
            if has_buyer_conversation(inquiry["buyer_user_id"]):
                keyboard = InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(
                        text="✉️ Жавоб бериш",
                        callback_data=f"admin:chat:{inquiry['buyer_user_id']}"
                    )
                ]])
            await callback.message.answer(text, reply_markup=keyboard)

    if buyers:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(
                text=f"👤 Фойдаланувчи {buyer['user_id']}",
                callback_data=f"admin:chat:{buyer['user_id']}"
            )]
            for buyer in buyers
        ])
        await callback.message.answer(
            "Фаол суҳбатга жавоб бериш учун фойдаланувчини танланг:",
            reply_markup=keyboard
        )
    await callback.answer()


@dp.callback_query(F.data.startswith("admin:chat:"))
async def admin_select_buyer(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    try:
        user_id = int(callback.data.rsplit(":", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Фойдаланувчи ID нотўғри.", show_alert=True)
        return
    if not has_buyer_conversation(user_id):
        await callback.answer(
            "Бу фойдаланувчи билан суҳбат фаол эмас.", show_alert=True
        )
        return

    await state.clear()
    await state.update_data(admin_chat_user_id=user_id)
    await state.set_state(AdminChat.message)
    await callback.message.answer(
        f"✉️ {user_id} рақамли фойдаланувчига хабар ёзинг. "
        "Суҳбатни тугатиш учун /cancel юборинг."
    )
    await callback.answer()


@dp.message(AdminChat.message, F.from_user.id == ADMIN_ID)
async def admin_send_direct_message(message: Message, state: FSMContext):
    data = await state.get_data()
    user_id = data.get("admin_chat_user_id")
    if not user_id or not has_buyer_conversation(user_id):
        await state.clear()
        await message.answer(
            "❌ Фойдаланувчи билан фаол суҳбат топилмади. "
            "Администратор панелидан қайта танланг."
        )
        return

    try:
        await bot.copy_message(
            chat_id=user_id,
            from_chat_id=message.chat.id,
            message_id=message.message_id
        )
        save_admin_reply_link(message.message_id, user_id)
        await message.answer("✅ Хабар фойдаланувчига юборилди.")
    except Exception as error:
        print(
            f"ADMIN DIRECT MESSAGE ERROR: user_id={user_id}: "
            f"{type(error).__name__}: {error}"
        )
        await message.answer(
            f"❌ Хабар юборилмади: {error}\n"
            "Фойдаланувчи ботни блокламаганини текширинг."
        )


# ================= АДМИННИНГ ХАРИДОРГА ЖАВОБИ =================
@dp.message(F.from_user.id == ADMIN_ID, F.reply_to_message)
async def admin_reply_to_buyer(message: Message):
    user_id = get_admin_reply_user(message.reply_to_message.message_id)
    if not user_id:
        await message.answer(
            "❗ Харидорга жавоб бериш учун унинг ботга юборган хабарига "
            "ёки мурожаат маълумоти хабарига Reply қилинг."
        )
        return

    try:
        await bot.copy_message(
            chat_id=user_id,
            from_chat_id=message.chat.id,
            message_id=message.message_id
        )
        await message.answer("✅ Жавоб харидорга етказилди.")
    except Exception as error:
        print(f"ADMIN REPLY ERROR: user_id={user_id}: {type(error).__name__}: {error}")
        await message.answer(
            f"❌ Жавоб юборилмади: {error}\n"
            "Харидор ботни блоклаган бўлиши ёки аввал /start босмаган бўлиши мумкин."
        )


# ================= МАШИНА ҚИДИРИШ =================
@dp.message(F.text == "🔍 Машина қидириш")
async def search_start(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(SearchForm.query)
    await message.answer(
        "🔎 Қидирув учун машина моделини, йилини ёки шаҳарни ёзинг.\n"
        "Масалан: Cobalt, 2022 ёки Namangan."
    )


@dp.message(
    SearchForm.query,
    F.text,
    ~F.text.startswith("/"),
    ~F.text.in_({
        "🔍 Машина қидириш",
        "📢 Барча эълонлар",
        "📞 Администраторга ёзиш",
        "🚘 Машина сотиш",
        "📋 Менинг эълонларим",
        "⚙️ Администратор панели",
    }),
)
async def search_cars(message: Message, state: FSMContext):
    query = message.text.strip()
    with db() as conn:
        rows = conn.execute("""
            SELECT * FROM cars
                WHERE status = 'published'
                  AND (brand LIKE ? OR year LIKE ? OR location LIKE ?
               OR price LIKE ? OR color LIKE ?
                  )
            ORDER BY id DESC LIMIT 15
        """, tuple([f"%{query}%"] * 5)).fetchall()

    await state.clear()
    if not rows:
        with db() as conn:
            has_cars = conn.execute(
                "SELECT 1 FROM cars LIMIT 1"
            ).fetchone() is not None
        if has_cars:
            await message.answer("😔 Бу сўров бўйича машина топилмади.")
        else:
            await message.answer(
                "😔 Ҳозирча эълонлар базада йўқ. "
                "Администратор янги эълон қўшгандан кейин қидирув ишлайди."
            )
        return

    await message.answer(f"🔍 Топилди: {len(rows)} та эълон.")
    for car in rows:
        photos = json.loads(car["photos"] or "[]")
        text = format_car(car)
        keyboard = contact_keyboard(car["id"])
        try:
            if photos:
                await bot.send_photo(
                    message.chat.id, photos[0],
                    caption=text, reply_markup=keyboard
                )
            else:
                await message.answer(text, reply_markup=keyboard)
        except Exception:
            await message.answer(text, reply_markup=keyboard)


@dp.message(F.text == "📢 Барча эълонлар")
async def show_channel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("📢 Барча эълонлар: https://t.me/UZ_GM_onlayn")


@dp.callback_query(F.data.startswith("seller:approve:"))
async def approve_seller_listing(
    callback: CallbackQuery, state: FSMContext
):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    try:
        car_id = int(callback.data.rsplit(":", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Эълон рақами нотўғри.", show_alert=True)
        return

    car = get_car(car_id)
    if not car or car["status"] != "pending":
        await callback.answer("Бу эълон кўриб чиқилган ёки топилмади.", show_alert=True)
        return

    channels = get_channels()
    if not channels:
        await callback.answer(
            "Аввал администратор панелида канал қўшинг.", show_alert=True
        )
        return

    channel_names = "\n".join(f"• {channel['title']}" for channel in channels)
    await callback.message.answer(
        f"📣 Эълон №{car_id} ни ушбу {len(channels)} та каналга юборишни "
        f"тасдиқлайсизми?\n\n{channel_names}",
        reply_markup=seller_broadcast_keyboard(car_id)
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("seller:publish:"))
async def publish_seller_listing(
    callback: CallbackQuery, state: FSMContext
):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    try:
        car_id = int(callback.data.rsplit(":", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Эълон рақами нотўғри.", show_alert=True)
        return

    car = get_car(car_id)
    if not car or car["status"] != "pending":
        await callback.answer("Эълон топилмади ёки аллақачон чиқарилган.", show_alert=True)
        return

    channels = get_channels()
    if not channels:
        await callback.answer("Каналлар рўйхати бўш.", show_alert=True)
        return

    sent_channels, errors = await publish_car_to_channels(car)
    if errors:
        await callback.message.answer(
            f"⚠️ Ҳозирча {len(sent_channels)}/{len(channels)} та каналга "
            "жойланди. Хатолар:\n"
            + "\n".join(f"• {title}: {error}" for title, error in errors)
            + "\n\nТузатгандан кейин шу тугмани қайта босинг; "
            "аввал муваффақиятли жойланган каналларга такрорланмайди."
        )
        await callback.answer("Айрим каналларга жойлаш муваффақиятсиз.", show_alert=True)
        return

    update_car_status(car_id, "published")
    await callback.message.edit_reply_markup(reply_markup=None)
    if car["seller_user_id"]:
        try:
            await bot.send_message(
                car["seller_user_id"],
                f"✅ Эълонингиз администратор томонидан тасдиқланди ва "
                f"{len(channels)} та каналга жойланди. Эълон рақами: {car_id}"
            )
        except Exception as error:
            await callback.message.answer(
                f"Эълон каналларга чиқди, аммо сотувчига хабар етказилмади: "
                f"{error}"
            )
    await callback.answer("Эълон каналларга жойланди.")


@dp.callback_query(F.data.startswith("seller:cancelpublish:"))
async def cancel_seller_broadcast(
    callback: CallbackQuery, state: FSMContext
):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    try:
        car_id = int(callback.data.rsplit(":", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Эълон рақами нотўғри.", show_alert=True)
        return
    car = get_car(car_id)
    if not car or car["status"] != "pending":
        await callback.answer("Эълон топилмади.", show_alert=True)
        return
    await callback.message.edit_reply_markup(
        reply_markup=seller_review_keyboard(car_id)
    )
    await callback.answer("Тарқатиш бекор қилинди.")


@dp.callback_query(F.data.startswith("seller:reject:"))
async def reject_seller_listing(
    callback: CallbackQuery, state: FSMContext
):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    try:
        car_id = int(callback.data.rsplit(":", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Эълон рақами нотўғри.", show_alert=True)
        return

    car = get_car(car_id)
    if not car or car["status"] != "pending":
        await callback.answer("Бу эълон кўриб чиқилган ёки топилмади.", show_alert=True)
        return

    update_car_status(car_id, "rejected")
    await callback.message.edit_reply_markup(reply_markup=None)
    if car["seller_user_id"]:
        try:
            await bot.send_message(
                car["seller_user_id"],
                f"❌ Эълонингиз администратор томонидан рад этилди "
                f"(№{car_id})."
            )
        except Exception as error:
            await callback.message.answer(
                f"Эълон рад этилди, аммо сотувчига хабар етказилмади: {error}"
            )
    await callback.answer("Эълон рад этилди.")


# ================= АДМИН: ЭЪЛОНЛАР РЎЙХАТИ =================
@dp.callback_query(F.data == "admin:editlist")
async def admin_edit_list(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    cars = get_all_cars(20)
    if not cars:
        await callback.message.answer("Ҳозирча эълонлар йўқ.")
    for car in cars:
        status = {
            "pending": "кўриб чиқилмоқда",
            "published": "эълон қилинган",
            "rejected": "рад этилган"
        }.get(car["status"], car["status"])
        await callback.message.answer(
            f"✏️ Эълон №{car['id']} — {car['brand']} | "
            f"{car['year']} | {car['price']}\nҲолати: {status}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(
                    text="Таҳрирлаш",
                    callback_data=f"edit:{car['id']}"
                )]
            ])
        )
    await callback.answer()


@dp.callback_query(F.data.startswith("edit:"))
async def choose_edit_field(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    car_id = int(callback.data.split(":")[1])
    car = get_car(car_id)
    if not car:
        await callback.answer("Эълон топилмади.", show_alert=True)
        return

    fields = [
        ("brand", "Модель"), ("position", "Позиция"),
        ("paint", "Краска"), ("color", "Ранг"),
        ("year", "Йил"), ("mileage", "Пробег"),
        ("fuel", "Ёқилғи"), ("price", "Нарх"),
        ("phone", "Телефон"), ("location", "Манзил")
    ]
    buttons = [
        [InlineKeyboardButton(
            text=label, callback_data=f"editfield:{car_id}:{field}"
        )]
        for field, label in fields
    ]
    await callback.message.answer(
        f"Эълон №{car_id}. Қайси маълумотни ўзгартирасиз?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("editfield:"))
async def edit_field_prompt(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    _, car_id, field = callback.data.split(":")
    await state.clear()
    await state.update_data(edit_car_id=int(car_id), edit_field=field)
    await state.set_state(EditForm.value)
    await callback.message.answer("Янги қийматни ёзинг:")
    await callback.answer()


@dp.message(EditForm.value)
async def save_edited_field(message: Message, state: FSMContext):
    data = await state.get_data()
    car_id = data["edit_car_id"]
    field = data["edit_field"]
    car = get_car(car_id)
    if not car:
        await state.clear()
        await message.answer("❌ Эълон топилмади.")
        return

    update_car_field(car_id, field, message.text)
    car = get_car(car_id)
    if car["status"] != "published":
        await message.answer(
            f"✅ Эълон №{car_id} маълумоти янгиланди. "
            "У каналларга чиқарилмади; ҳолати ўзгаришсиз қолди."
        )
        await state.clear()
        return

    try:
        removal_errors = await delete_car_posts_from_channels(car_id)
        channels = get_channels()
        sent_channels, publish_errors = await publish_car_to_channels(car)
        errors = removal_errors + publish_errors
        if not channels:
            await message.answer(
                f"✅ Эълон №{car_id} базада таҳрирланди, аммо каналлар "
                "рўйхати бўш."
            )
        elif errors:
            details = [
                f"• {channel}: {error}" for channel, error in errors
            ]
            await message.answer(
                f"⚠️ Эълон базада таҳрирланди ва {len(sent_channels)}/"
                f"{len(channels)} та каналга қайта жойланди.\n"
                + "\n".join(details)
            )
        else:
            await message.answer(
                f"✅ Эълон №{car_id} таҳрирланди ва {len(channels)} та "
                "каналга янгиланди."
            )
    except Exception as error:
        await message.answer(
            f"Маълумот базага сақланди, лекин каналларни янгилашда "
            f"хатолик: {error}"
        )
    await state.clear()


# ================= АДМИН: ЭЪЛОН ЎЧИРИШ =================
@dp.callback_query(F.data == "admin:deletelist")
async def admin_delete_list(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    cars = get_all_cars(20)
    if not cars:
        await callback.message.answer("Ўчириш учун эълон йўқ.")
    for car in cars:
        status = {
            "pending": "кўриб чиқилмоқда",
            "published": "эълон қилинган",
            "rejected": "рад этилган"
        }.get(car["status"], car["status"])
        await callback.message.answer(
            f"🗑 Эълон №{car['id']} — {car['brand']} | "
            f"{car['year']} | {car['price']}\nҲолати: {status}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(
                    text="❌ Ўчириш",
                    callback_data=f"delete:{car['id']}"
                )]
            ])
        )
    await callback.answer()


@dp.callback_query(F.data.startswith("delete:"))
async def delete_car(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    car_id = int(callback.data.split(":")[1])
    car = get_car(car_id)
    if not car:
        await callback.answer("Эълон топилмади.", show_alert=True)
        return

    errors = await delete_car_posts_from_channels(car_id)
    delete_car_db(car_id)
    await callback.message.edit_text(
        f"✅ Эълон №{car_id} база маълумотидан ўчирилди."
    )
    if errors:
        await callback.message.answer(
            "⚠️ Айрим каналлардаги хабарларни ўчириш имкони бўлмади:\n"
            + "\n".join(f"• {channel}: {error}" for channel, error in errors)
        )
    await callback.answer()


# ================= СТАТИСТИКА =================
@dp.callback_query(F.data == "admin:stats")
async def admin_stats(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    with db() as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM cars WHERE status = 'published'"
        ).fetchone()[0]
        pending = conn.execute(
            "SELECT COUNT(*) FROM cars WHERE status = 'pending'"
        ).fetchone()[0]
        rejected = conn.execute(
            "SELECT COUNT(*) FROM cars WHERE status = 'rejected'"
        ).fetchone()[0]
        today = datetime.now().strftime("%Y-%m-%d")
        today_count = conn.execute(
            "SELECT COUNT(*) FROM cars "
            "WHERE status = 'published' AND created_at LIKE ?",
            (today + "%",)
        ).fetchone()[0]

    await callback.message.answer(
        "📊 AVTOON СТАТИСТИКАСИ\n\n"
        f"🚘 Жами эълонлар: {total}\n"
        f"📥 Кўриб чиқиш керак: {pending}\n"
        f"❌ Рад этилган: {rejected}\n"
        f"📅 Бугун қўшилган: {today_count}"
    )
    await callback.answer()


@dp.message(StateFilter(None), F.chat.type == "private", F.from_user.id != ADMIN_ID)
async def continue_buyer_conversation(message: Message):
    user = message.from_user
    if user is not None and has_buyer_conversation(user.id):
        await forward_buyer_message(message, user)


# ================= ИШГА ТУШИРИШ =================
async def main():
    init_db()
    print("AVTOON UZ BOT ISHLADI!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
