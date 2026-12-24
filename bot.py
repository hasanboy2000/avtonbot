import asyncio
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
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
SECONDARY_ADMIN_ID = 7765413677
ADMIN_IDS = (ADMIN_ID, SECONDARY_ADMIN_ID)


def is_admin(user_id):
    return user_id in ADMIN_IDS


CHANNEL_ID = "@UZ_GM_onlayn"
ADMIN_CONTACT_URL = "https://t.me/Xjdbsbdbsjdbdj"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.getenv("DB_PATH", "avtoon.db")
DB_NAME = DB_PATH if os.path.isabs(DB_PATH) else os.path.join(BASE_DIR, DB_PATH)
os.makedirs(os.path.dirname(DB_NAME), exist_ok=True)
MAX_PHOTOS = 5
PROMOTION_INTERVAL_DAYS = 3
INSTAGRAM_PROMOTION_INTERVAL_DAYS = 10
DEFAULT_APP_SETTINGS = {
    "instagram_page_url": "https://instagram.com/moshinabozorim",
    "price_placement_1": "30000",
    "price_placement_3": "70000",
    "price_placement_5_vip": "100000",
    "region_channel_url": "",
    "success_story_channel_url": (
        f"https://t.me/{CHANNEL_ID[1:]}"
        if CHANNEL_ID.startswith("@") else ""
    ),
    "payment_card_number": "",
    "payment_card_holder": ""
}

try:
    bot = Bot(token=TOKEN)
except TokenValidationError as error:
    raise RuntimeError(
        "BOT_TOKEN нотўғри. Railway Variables'даги BOT_TOKEN ни "
        "@BotFather берган амалдаги токенга алмаштиринг."
    ) from error
dp = Dispatcher(storage=MemoryStorage())
photo_album_tasks = {}
photo_collection_locks = {}
photo_form_generations = {}


async def notify_admins(text, reply_markup=None):
    failures = []
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(
                admin_id, text, reply_markup=reply_markup
            )
        except Exception as error:
            failures.append((admin_id, error))
            print(
                f"ADMIN NOTIFICATION ERROR: admin_id={admin_id}: "
                f"{type(error).__name__}: {error}"
            )
    return failures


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
                seller_user_id INTEGER,
                ad_package TEXT,
                payment_amount INTEGER NOT NULL DEFAULT 0,
                payment_status TEXT NOT NULL DEFAULT 'not_required',
                payment_receipt_file_id TEXT,
                payment_receipt_type TEXT,
                promotion_total INTEGER NOT NULL DEFAULT 1,
                promotion_count INTEGER NOT NULL DEFAULT 0,
                promotion_channel_ids TEXT NOT NULL DEFAULT '[]',
                promotion_next_at TEXT,
                promotion_skipped INTEGER NOT NULL DEFAULT 0,
                promotion_pending INTEGER NOT NULL DEFAULT 0,
                promotion_sending INTEGER NOT NULL DEFAULT 0,
                instagram_total INTEGER NOT NULL DEFAULT 0,
                instagram_count INTEGER NOT NULL DEFAULT 0,
                instagram_next_at TEXT,
                instagram_status TEXT NOT NULL DEFAULT 'not_required',
                additional_info TEXT NOT NULL DEFAULT ''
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
        car_column_defaults = {
            "ad_package": "TEXT",
            "payment_amount": "INTEGER NOT NULL DEFAULT 0",
            "payment_status": (
                "TEXT NOT NULL DEFAULT 'not_required'"
            ),
            "payment_receipt_file_id": "TEXT",
            "payment_receipt_type": "TEXT",
            "promotion_total": "INTEGER NOT NULL DEFAULT 1",
            "promotion_count": "INTEGER NOT NULL DEFAULT 0",
            "promotion_channel_ids": "TEXT NOT NULL DEFAULT '[]'",
            "promotion_next_at": "TEXT",
            "promotion_skipped": "INTEGER NOT NULL DEFAULT 0",
            "promotion_pending": "INTEGER NOT NULL DEFAULT 0",
            "promotion_sending": "INTEGER NOT NULL DEFAULT 0",
            "instagram_total": "INTEGER NOT NULL DEFAULT 0",
            "instagram_count": "INTEGER NOT NULL DEFAULT 0",
            "instagram_next_at": "TEXT",
            "instagram_status": (
                "TEXT NOT NULL DEFAULT 'not_required'"
            ),
            "additional_info": "TEXT NOT NULL DEFAULT ''"
        }
        for column, definition in car_column_defaults.items():
            if column not in car_columns:
                conn.execute(
                    f"ALTER TABLE cars ADD COLUMN {column} {definition}"
                )
        conn.execute(
            "UPDATE cars SET promotion_sending = 0 WHERE promotion_sending != 0"
        )
        conn.execute("""
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        for key, value in DEFAULT_APP_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO app_settings (key, value) "
                "VALUES (?, ?)", (key, value)
            )
        conn.execute(
            "DELETE FROM app_settings WHERE key IN (?, ?, ?, ?, ?, ?, ?)",
            (
                "telegram_page_url", "price_telegram_1",
                "price_instagram_1", "price_instagram_3", "price_combo_3",
                "price_combo_1", "price_telegram_3"
            )
        )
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
            CREATE TABLE IF NOT EXISTS promotion_posts (
                car_id INTEGER NOT NULL,
                occurrence INTEGER NOT NULL,
                channel_id TEXT NOT NULL,
                message_ids TEXT NOT NULL,
                posted_at TEXT NOT NULL,
                PRIMARY KEY (car_id, occurrence, channel_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS customer_success_posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                car_id INTEGER NOT NULL,
                photos TEXT NOT NULL,
                caption TEXT NOT NULL,
                destinations TEXT NOT NULL,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending'
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS customer_success_deliveries (
                post_id INTEGER NOT NULL,
                channel_id TEXT NOT NULL,
                message_ids TEXT NOT NULL,
                PRIMARY KEY (post_id, channel_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS admin_replies (
                admin_message_id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS admin_reply_links (
                admin_user_id INTEGER NOT NULL,
                admin_message_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                PRIMARY KEY (admin_user_id, admin_message_id)
            )
        """)
        conn.execute(
            "INSERT OR IGNORE INTO admin_reply_links "
            "(admin_user_id, admin_message_id, user_id) "
            "SELECT ?, admin_message_id, user_id FROM admin_replies",
            (ADMIN_ID,)
        )
        conn.execute("""
            CREATE TABLE IF NOT EXISTS buyer_conversations (
                user_id INTEGER PRIMARY KEY,
                last_message_at TEXT
            )
        """)
        buyer_conversation_columns = {
            row["name"] for row in conn.execute(
                "PRAGMA table_info(buyer_conversations)"
            )
        }
        if "last_message_at" not in buyer_conversation_columns:
            conn.execute(
                "ALTER TABLE buyer_conversations ADD COLUMN "
                "last_message_at TEXT"
            )
        if "last_message" not in buyer_conversation_columns:
            conn.execute(
                "ALTER TABLE buyer_conversations ADD COLUMN last_message TEXT"
            )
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


def get_setting(key):
    with db() as conn:
        row = conn.execute(
            "SELECT value FROM app_settings WHERE key = ?", (key,)
        ).fetchone()
    if row:
        return row["value"]
    return DEFAULT_APP_SETTINGS.get(key, "")


def set_setting(key, value):
    if key not in DEFAULT_APP_SETTINGS:
        raise ValueError(f"Unknown setting: {key}")
    with db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?)",
            (key, str(value))
        )


def get_public_cars(limit=20):
    with db() as conn:
        return conn.execute(
            "SELECT * FROM cars WHERE status = 'published' "
            "ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()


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


def get_pending_instagram_cars(limit=30):
    with db() as conn:
        return conn.execute(
            "SELECT * FROM cars WHERE instagram_status = 'awaiting_manual' "
            "AND instagram_count < instagram_total "
            "ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()


def get_seller_cars(user_id, limit=20):
    with db() as conn:
        return conn.execute(
            "SELECT * FROM cars WHERE seller_user_id = ? "
            "ORDER BY id DESC LIMIT ?", (user_id, limit)
        ).fetchall()


def has_previous_seller_ad(user_id):
    with db() as conn:
        return conn.execute(
            "SELECT 1 FROM cars WHERE seller_user_id = ? LIMIT 1",
            (user_id,)
        ).fetchone() is not None


def format_car(car):
    text = (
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
    )
    additional_info = (car["additional_info"] or "").strip()
    if additional_info:
        text += f"📝 Қўшимча маълумот:\n{additional_info}\n"
    text += (
        f"🆔 Эълон рақами: {car['id']}\n\n"
        "‼️ Машинани кўрмасдан туриб пул юборманг.\n"
        "Админ савдо учун жавобгар эмас."
    )
    return text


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
             status, seller_user_id, ad_package, payment_amount,
             payment_status, payment_receipt_file_id, payment_receipt_type,
             promotion_total, promotion_count, promotion_channel_ids,
             promotion_next_at, instagram_total, instagram_count,
             instagram_next_at, instagram_status, additional_info)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            data["brand"], data["position"], data["paint"], data["color"],
            data["year"], data["mileage"], data["fuel"], data["price"],
            data["phone"], data["location"], json.dumps(photos), "[]",
            datetime.now().strftime("%Y-%m-%d %H:%M"), status, seller_user_id,
            data.get("ad_package"), data.get("payment_amount", 0),
            data.get("payment_status", "not_required"),
            data.get("payment_receipt_file_id"),
            data.get("payment_receipt_type"),
            data.get("promotion_total", 1), data.get("promotion_count", 0),
            data.get("promotion_channel_ids", "[]"),
            data.get("promotion_next_at"), data.get("instagram_total", 0),
            data.get("instagram_count", 0), data.get("instagram_next_at"),
            data.get("instagram_status", "not_required"),
            data.get("additional_info", "").strip()
        ))
        return cur.lastrowid


def update_car_field(car_id, field, value):
    allowed = {
        "brand", "position", "paint", "color", "year",
        "mileage", "fuel", "price", "phone", "location", "additional_info"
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


def get_promotion_posts(car_id, occurrence):
    with db() as conn:
        rows = conn.execute(
            "SELECT channel_id, message_ids FROM promotion_posts "
            "WHERE car_id = ? AND occurrence = ?",
            (car_id, occurrence)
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


def save_promotion_post(car_id, occurrence, channel_id, message_ids):
    with db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO promotion_posts "
            "(car_id, occurrence, channel_id, message_ids, posted_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                car_id, occurrence, str(channel_id), json.dumps(message_ids),
                datetime.now().isoformat(timespec="seconds")
            )
        )


def create_customer_success_post(car_id, photos, caption, channels):
    destinations = [
        {
            "channel_id": str(channel["channel_id"]),
            "title": channel["title"]
        }
        for channel in channels
    ]
    with db() as conn:
        cursor = conn.execute(
            "INSERT INTO customer_success_posts "
            "(car_id, photos, caption, destinations, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                car_id, json.dumps(photos), caption,
                json.dumps(destinations),
                datetime.now().isoformat(timespec="seconds")
            )
        )
        return cursor.lastrowid


def get_customer_success_post(post_id):
    with db() as conn:
        return conn.execute(
            "SELECT * FROM customer_success_posts WHERE id = ?",
            (post_id,)
        ).fetchone()


def get_customer_success_deliveries(post_id):
    with db() as conn:
        rows = conn.execute(
            "SELECT channel_id, message_ids "
            "FROM customer_success_deliveries WHERE post_id = ?",
            (post_id,)
        ).fetchall()
    return {
        row["channel_id"]: json.loads(row["message_ids"])
        for row in rows
    }


def save_customer_success_delivery(post_id, channel_id, message_ids):
    with db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO customer_success_deliveries "
            "(post_id, channel_id, message_ids) VALUES (?, ?, ?)",
            (post_id, str(channel_id), json.dumps(message_ids))
        )


def update_customer_success_post_status(post_id, status):
    with db() as conn:
        conn.execute(
            "UPDATE customer_success_posts SET status = ? WHERE id = ?",
            (status, post_id)
        )


def get_due_promotions():
    now = datetime.now().isoformat(timespec="seconds")
    with db() as conn:
        return conn.execute(
            "SELECT * FROM cars WHERE status = 'published' "
            "AND promotion_total > promotion_count + promotion_skipped "
            "AND promotion_pending = 0 AND promotion_sending = 0 "
            "AND promotion_next_at IS NOT NULL AND promotion_next_at <= ? "
            "ORDER BY promotion_next_at",
            (now,)
        ).fetchall()


def get_pending_promotions():
    with db() as conn:
        return conn.execute(
            "SELECT * FROM cars WHERE status = 'published' "
            "AND promotion_pending = 1 AND promotion_sending = 0 "
            "ORDER BY promotion_next_at, id"
        ).fetchall()


def queue_due_promotion(car_id):
    now = datetime.now().isoformat(timespec="seconds")
    with db() as conn:
        result = conn.execute(
            "UPDATE cars SET promotion_pending = 1 "
            "WHERE id = ? AND status = 'published' "
            "AND promotion_total > promotion_count + promotion_skipped "
            "AND promotion_pending = 0 AND promotion_sending = 0 "
            "AND promotion_next_at IS NOT NULL AND promotion_next_at <= ?",
            (car_id, now)
        )
        return result.rowcount == 1


def claim_promotion_send(car_id):
    with db() as conn:
        result = conn.execute(
            "UPDATE cars SET promotion_sending = 1 "
            "WHERE id = ? AND status = 'published' "
            "AND promotion_pending = 1 AND promotion_sending = 0",
            (car_id,)
        )
        return result.rowcount == 1


def release_promotion_send(car_id):
    with db() as conn:
        conn.execute(
            "UPDATE cars SET promotion_sending = 0 "
            "WHERE id = ? AND promotion_pending = 1",
            (car_id,)
        )


def complete_promotion_send(car_id, count, next_at):
    with db() as conn:
        result = conn.execute(
            "UPDATE cars SET promotion_count = ?, promotion_next_at = ?, "
            "promotion_pending = 0, promotion_sending = 0 "
            "WHERE id = ? AND promotion_pending = 1 "
            "AND promotion_sending = 1",
            (count, next_at, car_id)
        )
        return result.rowcount == 1


def skip_pending_promotion(car_id):
    next_at = (
        datetime.now() + timedelta(days=PROMOTION_INTERVAL_DAYS)
    ).isoformat(timespec="seconds")
    with db() as conn:
        result = conn.execute(
            "UPDATE cars SET promotion_skipped = promotion_skipped + 1, "
            "promotion_pending = 0, "
            "promotion_next_at = CASE "
            "WHEN promotion_count + promotion_skipped + 1 < promotion_total "
            "THEN ? ELSE NULL END "
            "WHERE id = ? AND status = 'published' "
            "AND promotion_pending = 1 AND promotion_sending = 0 "
            "AND promotion_total > promotion_count + promotion_skipped",
            (next_at, car_id)
        )
        return result.rowcount == 1


def get_due_instagram_promotions():
    now = datetime.now().isoformat(timespec="seconds")
    with db() as conn:
        return conn.execute(
            "SELECT * FROM cars WHERE instagram_status = 'scheduled' "
            "AND instagram_total > instagram_count "
            "AND instagram_next_at IS NOT NULL AND instagram_next_at <= ? "
            "ORDER BY instagram_next_at",
            (now,)
        ).fetchall()


def update_promotion_progress(car_id, count, next_at):
    with db() as conn:
        conn.execute(
            "UPDATE cars SET promotion_count = ?, promotion_next_at = ?, "
            "promotion_skipped = 0, promotion_pending = 0, "
            "promotion_sending = 0 "
            "WHERE id = ?", (count, next_at, car_id)
        )


def save_promotion_selection(car_id, channel_ids, total, count, next_at):
    with db() as conn:
        conn.execute(
            "UPDATE cars SET promotion_channel_ids = ?, promotion_total = ?, "
            "promotion_count = ?, promotion_next_at = ?, "
            "promotion_skipped = 0, promotion_pending = 0, "
            "promotion_sending = 0 WHERE id = ?",
            (
                json.dumps([str(channel_id) for channel_id in channel_ids]),
                total, count, next_at, car_id
            )
        )


def update_instagram_progress(car_id, count, next_at, status):
    with db() as conn:
        conn.execute(
            "UPDATE cars SET instagram_count = ?, instagram_next_at = ?, "
            "instagram_status = ? WHERE id = ?",
            (count, next_at, status, car_id)
        )


def update_payment_status(car_id, status):
    with db() as conn:
        conn.execute(
            "UPDATE cars SET payment_status = ? WHERE id = ?",
            (status, car_id)
        )


def update_instagram_status(car_id, status):
    with db() as conn:
        conn.execute(
            "UPDATE cars SET instagram_status = ? WHERE id = ?",
            (status, car_id)
        )


def clear_car_channel_posts(car_id):
    with db() as conn:
        conn.execute(
            "DELETE FROM car_channel_posts WHERE car_id = ?", (car_id,)
        )
        conn.execute(
            "DELETE FROM promotion_posts WHERE car_id = ?", (car_id,)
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
        conn.execute(
            "DELETE FROM promotion_posts WHERE car_id = ?", (car_id,)
        )
        conn.execute("DELETE FROM cars WHERE id = ?", (car_id,))


def save_admin_reply_link(message_id, user_id, admin_user_id):
    with db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO admin_reply_links "
            "(admin_user_id, admin_message_id, user_id) VALUES (?, ?, ?)",
            (admin_user_id, message_id, user_id)
        )


def get_admin_reply_user(message_id, admin_user_id):
    with db() as conn:
        row = conn.execute(
            "SELECT user_id FROM admin_reply_links "
            "WHERE admin_message_id = ? AND admin_user_id = ?",
            (message_id, admin_user_id)
        ).fetchone()
        return row["user_id"] if row else None


def save_buyer_conversation(user_id, message):
    last_message = (
        message.text or message.caption or f"📎 {message.content_type}"
    )
    last_message_at = datetime.now().isoformat(timespec="microseconds")
    with db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO buyer_conversations "
            "(user_id, last_message_at, last_message) VALUES (?, ?, ?)",
            (user_id, last_message_at, last_message)
        )
        conn.execute(
            "UPDATE buyer_conversations "
            "SET last_message_at = ?, last_message = ? WHERE user_id = ?",
            (last_message_at, last_message, user_id)
        )


def has_buyer_conversation(user_id):
    if is_admin(user_id):
        return False
    with db() as conn:
        return conn.execute(
            "SELECT 1 FROM buyer_conversations WHERE user_id = ?",
            (user_id,)
        ).fetchone() is not None


def get_buyer_conversations(limit=30):
    with db() as conn:
        return conn.execute(
            "SELECT user_id, last_message, last_message_at "
            "FROM buyer_conversations "
            "WHERE user_id NOT IN (?, ?) "
            "ORDER BY last_message_at DESC, rowid DESC LIMIT ?",
            (*ADMIN_IDS, limit)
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
            reply_markup=channel_ad_keyboard()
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


async def publish_car_to_channels(car, channels=None, occurrence=1):
    channels = channels if channels is not None else get_channels()
    existing_posts = (
        get_car_channel_posts(car["id"])
        if occurrence == 1
        else get_promotion_posts(car["id"], occurrence)
    )
    sent_channels = []
    errors = []
    for channel in channels:
        channel_id = channel["channel_id"]
        if existing_posts.get(channel_id):
            continue
        try:
            message_ids = await send_car_to_channel(car, channel_id)
            if occurrence == 1:
                save_car_channel_posts(car["id"], channel_id, message_ids)
            else:
                save_promotion_post(
                    car["id"], occurrence, channel_id, message_ids
                )
            if occurrence == 1 and channel_id == CHANNEL_ID:
                save_channel_ids(car["id"], message_ids)
            sent_channels.append(channel["title"])
        except Exception as error:
            errors.append((channel["title"], str(error)))
    return sent_channels, errors


async def delete_car_posts_from_channels(car_id):
    errors = []
    posts = get_car_channel_posts(car_id)
    with db() as conn:
        repeated_posts = conn.execute(
            "SELECT channel_id, message_ids FROM promotion_posts "
            "WHERE car_id = ?", (car_id,)
        ).fetchall()
    for row in repeated_posts:
        posts.setdefault(row["channel_id"], []).extend(
            json.loads(row["message_ids"])
        )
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
    photo = State()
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
    additional_choice = State()
    additional_info = State()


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
    private_post = State()
    confirm = State()


class SellerSubscription(StatesGroup):
    channels = State()


class AdminBroadcast(StatesGroup):
    channels = State()


class SellerPackage(StatesGroup):
    choose = State()


class SellerPayment(StatesGroup):
    receipt = State()


class AdminSettings(StatesGroup):
    value = State()


class CustomerSuccessPost(StatesGroup):
    photos = State()
    outcome = State()
    payment = State()
    details = State()


# ================= КЛАВИАТУРАЛАР =================
def main_menu(is_admin=False, include_admin_entry=False):
    if is_admin:
        return admin_menu()
    else:
        rows = [
            [KeyboardButton(text="🔍 Машина қидириш")],
            [
                KeyboardButton(text="📢 Барча эълонлар"),
                KeyboardButton(text="📋 Менинг эълонларим")
            ],
            [KeyboardButton(text="🚘 Машина сотиш")],
            [KeyboardButton(text="📞 Администраторга ёзиш")]
        ]
        if include_admin_entry:
            rows.append([KeyboardButton(text="⚙️ Администратор панели")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def contact_prompt_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[[
            KeyboardButton(text="↩️ Орқага қайтиш")
        ]],
        resize_keyboard=True
    )


def admin_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📥 Сотувчилар юборган эълонлар")],
            [KeyboardButton(text="➕ Эълон қўшиш")],
            [KeyboardButton(text="➕ Канал қўшиш")],
            [KeyboardButton(text="📩 Харидор мурожаатлари")],
            [KeyboardButton(text="⏰ Қайта реклама навбатлари")],
            [
                KeyboardButton(text="💳 Реклама ва тўлов созламалари"),
                KeyboardButton(text="📊 Статистика")
            ],
            [KeyboardButton(text="📝 Мижозга машина анкетасини юбориш")],
            [KeyboardButton(text="💳 Мижозга тарифларни юбориш")]
        ],
        resize_keyboard=True
    )


def admin_back_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="↩️ Админ панелга қайтиш",
            callback_data="admin:home"
        )
    ]])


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
    rows.append(admin_back_keyboard().inline_keyboard[0])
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
    ], *admin_back_keyboard().inline_keyboard])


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


def additional_info_choice_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="✅ Ҳа, қўшимча маълумот киритаман",
            callback_data="car:additional:yes"
        ),
        InlineKeyboardButton(
            text="❌ Йўқ, керак эмас",
            callback_data="car:additional:no"
        )
    ]])


def channel_ad_keyboard():
    rows = []
    region_channel_url = get_setting("region_channel_url")
    if region_channel_url:
        rows.append([InlineKeyboardButton(
            text="📍 ВИЛОЯТЛАР",
            url=region_channel_url
        )])
    rows.append([InlineKeyboardButton(
        text="📩 ЭЪЛОН ЖОЙЛАШ",
        url=ADMIN_CONTACT_URL
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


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
        ],
        *admin_back_keyboard().inline_keyboard
    ])


def instagram_manual_keyboard(car_id):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="✅ Instagram’га жойладим",
            callback_data=f"seller:instagram:done:{car_id}"
        )
    ], *admin_back_keyboard().inline_keyboard])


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
        ],
        *admin_back_keyboard().inline_keyboard
    ])


AD_PACKAGE_DETAILS = {
    "telegram_1": ("Telegram", 1, "price_placement_1"),
    "telegram_3": ("Telegram", 3, "price_placement_3"),
    "telegram_5_vip": ("Telegram VIP", 5, "price_placement_5_vip")
}

AD_PACKAGE_LABELS = {
    "telegram_1": "1 марталик жойлаш",
    "telegram_3": "3 марталик жойлаш",
    "telegram_5_vip": "5 марталик VIP жойлаш"
}

SETTING_LABELS = {
    "price_placement_1": "1 марталик жойлаш нархи",
    "price_placement_3": "3 марталик жойлаш нархи",
    "price_placement_5_vip": "5 марталик VIP жойлаш нархи",
    "instagram_page_url": "Instagram саҳифа ҳаволаси",
    "region_channel_url": "Вилоятлар канали ҳаволаси",
    "success_story_channel_url": "Сотув постидаги Telegram канал ҳаволаси",
    "payment_card_number": "Тўлов картаси рақами",
    "payment_card_holder": "Карта эгаси"
}


def format_sum(value):
    return f"{int(value):,}".replace(",", " ") + " сўм"


def seller_package_keyboard():
    rows = []
    for package_id, (platform, count, price_key) in AD_PACKAGE_DETAILS.items():
        rows.append([InlineKeyboardButton(
            text=f"{AD_PACKAGE_LABELS[package_id]} — "
                 f"{format_sum(get_setting(price_key))}",
            callback_data=f"seller:package:{package_id}"
        )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_broadcast_keyboard(car_id, channels, selected):
    selected = {str(channel_id) for channel_id in selected}
    rows = [
        [InlineKeyboardButton(
            text=f"{'✅' if str(channel['channel_id']) in selected else '⬜'} "
                 f"{channel['title'][:35]}",
            callback_data=(
                f"admin:broadcast:toggle:{car_id}:{channel['channel_id']}"
            )
        )]
        for channel in channels
    ]
    rows.extend([
        [InlineKeyboardButton(
            text="☑️ Барча каналларни танлаш",
            callback_data=f"admin:broadcast:all:{car_id}"
        )],
        [InlineKeyboardButton(
            text="📣 Танланган каналларга тарқатиш",
            callback_data=f"admin:broadcast:send:{car_id}"
        )],
        [InlineKeyboardButton(
            text="❌ Бекор қилиш",
            callback_data=f"admin:broadcast:cancel:{car_id}"
        )],
        *admin_back_keyboard().inline_keyboard
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def customer_success_prompt_keyboard(car_id):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="✅ Ҳа, натижа пости тайёрлаш",
            callback_data=f"admin:success:start:{car_id}"
        ),
        InlineKeyboardButton(
            text="⏭ Йўқ",
            callback_data=f"admin:success:skip:{car_id}"
        )
    ]])


def customer_success_outcome_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="🚘 Машина сотилди",
            callback_data="admin:success:outcome:sold"
        )],
        [InlineKeyboardButton(
            text="🛒 Машина сотиб олинди",
            callback_data="admin:success:outcome:bought"
        )]
    ])


def customer_success_payment_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="💵 Нақдга",
            callback_data="admin:success:payment:cash"
        ),
        InlineKeyboardButton(
            text="🗓 Бўлиб тўлаш",
            callback_data="admin:success:payment:installments"
        )
    ]])


def customer_success_retry_keyboard(post_id):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="🔁 Хатоларни қайта уриниш",
            callback_data=f"admin:success:retry:{post_id}"
        )
    ]])


def promotion_review_keyboard(car_id):
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="📣 Ҳозир юбориш",
                callback_data=f"admin:promotion:send:{car_id}"
            ),
            InlineKeyboardButton(
                text="⏭ Бу сафар юбормаслик",
                callback_data=f"admin:promotion:skip:{car_id}"
            )
        ],
        *admin_back_keyboard().inline_keyboard
    ])


def admin_settings_keyboard():
    rows = [
        [InlineKeyboardButton(
            text=f"✏️ {SETTING_LABELS[key]}",
            callback_data=f"admin:setting:{key}"
        )]
        for key in SETTING_LABELS
    ]
    rows.extend(admin_back_keyboard().inline_keyboard)
    return InlineKeyboardMarkup(inline_keyboard=rows)


MENU_ACTIONS = {
    "🔍 Машина қидириш",
    "📢 Барча эълонлар",
    "📞 Администраторга ёзиш",
    "🚘 Машина сотиш",
    "📋 Менинг эълонларим",
    "⚙️ Администратор панели"
}

ADMIN_MENU_ACTIONS = {
    "📥 Сотувчилар юборган эълонлар",
    "➕ Эълон қўшиш",
    "➕ Канал қўшиш",
    "📩 Харидор мурожаатлари",
    "⏰ Қайта реклама навбатлари",
    "💳 Реклама ва тўлов созламалари",
    "📊 Статистика",
    "📝 Мижозга машина анкетасини юбориш",
    "💳 Мижозга тарифларни юбориш"
}


@dp.message(F.text.in_(MENU_ACTIONS | ADMIN_MENU_ACTIONS))
async def route_menu_action(message: Message, state: FSMContext):
    current_state = await state.get_state()
    if (
        is_admin(message.from_user.id)
        and current_state in {
            CustomerSuccessPost.photos.state,
            CustomerSuccessPost.outcome.state,
            CustomerSuccessPost.payment.state,
            CustomerSuccessPost.details.state
        }
    ):
        await message.answer(
            "⚠️ Аввал натижа постини якунланг ёки бекор қилиш учун "
            "/cancel юборинг."
        )
        return

    if message.text in ADMIN_MENU_ACTIONS:
        if is_admin(message.from_user.id):
            if current_state in {
                ChannelForm.identifier.state,
                ChannelForm.invite_link.state,
                ChannelForm.private_post.state,
                ChannelForm.confirm.state
            }:
                await message.answer(
                    "⚠️ Канал ҳали уланмаган. Жорий қадамни тугатинг; "
                    "ёпиқ канал бўлса, постни ботга forward қилиб, "
                    "кейин тасдиқланг. Бекор қилиш учун /cancel юборинг."
                )
                return
            await route_admin_menu_action(message, state)
        return
    if (
        is_admin(message.from_user.id)
        and message.text in {"📞 Администраторга ёзиш", "🚘 Машина сотиш"}
    ):
        await open_admin_panel(message, state)
        return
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


async def route_admin_menu_action(message: Message, state: FSMContext):
    if message.text == "📝 Мижозга машина анкетасини юбориш":
        await send_admin_text_to_selected_buyer(
            message,
            state,
            customer_car_request_text(),
            "Машина анкетаси юборилди.",
            "Мижоз жавоблари сизга келади. Маълумотларни "
            "«➕ Эълон қўшиш» орқали киритиб, канал ва гуруҳларни танланг."
        )
        return
    if message.text == "💳 Мижозга тарифларни юбориш":
        card_message = payment_card_message_text()
        if not card_message:
            await message.answer(
                "❗ Аввал «Реклама ва тўлов созламалари»да карта рақами "
                "ва карта эгасини сақланг."
            )
            return
        await send_admin_text_to_selected_buyer(
            message,
            state,
            ad_offer_text(),
            "Тарифлар юборилди.",
            "",
            followup_message=card_message
        )
        return

    handlers = {
        "📥 Сотувчилар юборган эълонлар": show_admin_pending,
        "➕ Эълон қўшиш": start_admin_car,
        "➕ Канал қўшиш": start_admin_channel,
        "📩 Харидор мурожаатлари": show_admin_buyers,
        "⏰ Қайта реклама навбатлари": show_pending_promotions,
        "💳 Реклама ва тўлов созламалари": show_admin_settings,
        "📊 Статистика": show_admin_stats
    }
    await handlers[message.text](message, state)


async def send_admin_text_to_selected_buyer(
    message: Message, state: FSMContext, text: str,
    success_text: str, followup_text: str, followup_message=None
):
    data = await state.get_data()
    user_id = data.get("admin_chat_user_id")
    if not user_id or not has_buyer_conversation(user_id):
        await message.answer(
            "❗ Аввал «📩 Харидор мурожаатлари»дан мижозни танланг."
        )
        return

    try:
        await bot.send_message(user_id, text)
    except Exception as error:
        print(
            f"ADMIN CUSTOMER MESSAGE ERROR: user_id={user_id}: "
            f"{type(error).__name__}: {error}"
        )
        await message.answer(
            f"❌ Хабар мижозга юборилмади: {error}"
        )
        return

    if followup_message:
        try:
            await bot.send_message(user_id, followup_message)
        except Exception as error:
            print(
                f"ADMIN CUSTOMER FOLLOWUP ERROR: user_id={user_id}: "
                f"{type(error).__name__}: {error}"
            )
            await message.answer(
                f"⚠️ Тарифлар {user_id} рақамли мижозга юборилди, "
                f"аммо карта хабари юборилмади: {error}"
            )
            return

    confirmation = f"✅ {success_text} {user_id} рақамли мижозга."
    if followup_text:
        confirmation += f" {followup_text}"
    await message.answer(confirmation)


# ================= УМУМИЙ БУЙРУҚЛАР =================
@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    if is_admin(message.from_user.id):
        await send_admin_panel(message, state)
        return
    await state.clear()
    await message.answer(
        "🚘 AVTOON UZ — автомобиль савдо ботига хуш келибсиз!\n\n"
        "Машина қидиринг ёки администраторга мурожаат қилинг.",
        reply_markup=main_menu(is_admin(message.from_user.id))
    )


@dp.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    data_state = await state.get_state()
    if not is_admin(message.from_user.id):
        delete_buyer_conversation(message.from_user.id)
    await state.clear()
    if is_admin(message.from_user.id) and data_state == "AdminChat:message":
        await send_admin_panel(message, state)
        return
    await message.answer("❎ Амал бекор қилинди.", reply_markup=main_menu(
        is_admin(message.from_user.id)
    ))


@dp.message(
    F.text,
    F.text.lower().in_((
        "cancel", "cane", "stop", "tugatish", "toxtatish",
        "бекор", "бекор қилиш", "суҳбатни тугатиш"
    ))
)
async def cancel_by_text(message: Message, state: FSMContext):
    data_state = await state.get_state()
    if not is_admin(message.from_user.id):
        delete_buyer_conversation(message.from_user.id)
    await state.clear()
    if is_admin(message.from_user.id) and data_state == "AdminChat:message":
        await send_admin_panel(message, state)
        return
    await message.answer(
        "❎ Суҳбат тугатилди.",
        reply_markup=main_menu(is_admin(message.from_user.id))
    )


@dp.message(F.text == "↩️ Орқага қайтиш", F.from_user.id.in_(ADMIN_IDS))
async def admin_back_to_admin_menu(message: Message, state: FSMContext):
    await send_admin_panel(message, state)


@dp.message(Command("admin"))
async def admin_command(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ Администратор панелига рухсат йўқ.")
        return
    await send_admin_panel(message, state)


# ================= ЭЪЛОН ҚЎШИШ =================
async def send_admin_panel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "⚙️ Администратор панели: бўлимни танланг.",
        reply_markup=admin_menu()
    )


@dp.message(F.text == "⚙️ Администратор панели")
async def open_admin_panel(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await send_admin_panel(message, state)


@dp.callback_query(F.data == "admin:home")
async def admin_home(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await callback.message.edit_reply_markup(reply_markup=None)
    await send_admin_panel(callback.message, state)
    await callback.answer()


@dp.callback_query(F.data == "admin:settings")
async def admin_ad_settings(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await show_admin_settings(callback.message, state)
    await callback.answer()


async def show_admin_settings(message: Message, state: FSMContext):
    await state.clear()
    card_number = get_setting("payment_card_number")
    card_state = (
        f"**** {card_number[-4:]}" if card_number else "созланмаган"
    )
    text = (
        "💳 РЕКЛАМА ВА ТЎЛОВ СОЗЛАМАЛАРИ\n\n"
        "Ҳар бир Telegram фойдаланувчисига биринчи эълон бепул; "
        "кейингилари танланган тариф бўйича пуллик.\n"
        f"Instagram: {get_setting('instagram_page_url')}\n"
        f"Вилоятлар канали: "
        f"{get_setting('region_channel_url') or 'созланмаган'}\n"
        f"Сотув пости канали: "
        f"{get_setting('success_story_channel_url') or 'созланмаган'}\n"
        f"Карта: {card_state}\n"
        f"Карта эгаси: {get_setting('payment_card_holder') or 'созланмаган'}\n\n"
        + "\n".join(
            f"{SETTING_LABELS[key]}: {format_sum(get_setting(key))}"
            for key in (
                "price_placement_1",
                "price_placement_3",
                "price_placement_5_vip"
            )
        )
    )
    await message.answer(text, reply_markup=admin_settings_keyboard())


@dp.callback_query(F.data.startswith("admin:setting:"))
async def admin_edit_setting(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    key = callback.data.rsplit(":", 1)[1]
    if key not in SETTING_LABELS:
        await callback.answer("Созлама топилмади.", show_alert=True)
        return
    await state.clear()
    await state.update_data(setting_key=key)
    await state.set_state(AdminSettings.value)
    if key == "region_channel_url":
        prompt = (
            "“Машина савдо бозори” Telegram канали ҳаволасини юборинг "
            "(масалан https://t.me/kanal):"
        )
    elif key == "success_story_channel_url":
        prompt = (
            "Сотув натижаси пости остида кўрсатиладиган Telegram "
            "канали ҳаволасини юборинг (масалан https://t.me/kanal):"
        )
    elif key.startswith("price_"):
        prompt = (
            f"✏️ Янги нархни сўмда, фақат рақамлар билан киритинг: "
            f"{SETTING_LABELS[key]}"
        )
    else:
        prompt = f"✏️ Янги қийматни юборинг: {SETTING_LABELS[key]}"
    await callback.message.answer(
        prompt,
        reply_markup=admin_back_keyboard()
    )
    await callback.answer()


@dp.message(AdminSettings.value, F.from_user.id.in_(ADMIN_IDS), F.text)
async def save_admin_setting(message: Message, state: FSMContext):
    data = await state.get_data()
    key = data.get("setting_key")
    if key not in SETTING_LABELS:
        await state.clear()
        await message.answer("❌ Созлама топилмади. Панелдан қайта танланг.")
        return

    value = message.text.strip()
    if key in {
        "price_placement_1", "price_placement_3", "price_placement_5_vip"
    }:
        if not value.isdigit() or int(value) < 1:
            await message.answer("❗ 0 дан катта бутун сон киритинг.")
            return
        value = str(int(value))
    elif key in {
        "instagram_page_url", "region_channel_url",
        "success_story_channel_url"
    }:
        url = value if "://" in value else f"https://{value}"
        parsed = urlparse(url)
        expected_host = (
            {"t.me", "www.t.me", "telegram.me", "www.telegram.me"}
            if key in {"region_channel_url", "success_story_channel_url"}
            else {"instagram.com", "www.instagram.com"}
        )
        if parsed.scheme != "https" or parsed.netloc.lower() not in expected_host:
            await message.answer(
                "❗ Telegram каналлари учун https://t.me/... ёки "
                "Instagram учун https://instagram.com/... ҳаволасини юборинг."
            )
            return
        value = url
    elif key == "payment_card_number":
        digits = "".join(character for character in value if character.isdigit())
        if len(digits) != 16:
            await message.answer("❗ 16 хонали карта рақамини киритинг.")
            return
        value = " ".join(
            digits[index:index + 4] for index in range(0, len(digits), 4)
        )
    elif key == "payment_card_holder":
        if not value or len(value) > 100:
            await message.answer("❗ Карта эгасининг исмини киритинг.")
            return

    set_setting(key, value)
    if get_setting(key) != value:
        await message.answer(
            f"❌ {SETTING_LABELS[key]} базага сақланмади. "
            "DB_PATH ва маълумотлар базаси рухсатларини текширинг."
        )
        return
    displayed_value = value
    if key == "payment_card_number":
        displayed_value = f"**** **** **** {value[-4:]}"
    elif key.startswith("price_"):
        displayed_value = format_sum(value)
    await state.clear()
    await message.answer(
        f"✅ {SETTING_LABELS[key]} базага сақланди: {displayed_value}",
        reply_markup=admin_menu()
    )


@dp.callback_query(F.data == "admin:pending")
async def admin_pending_list(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await show_admin_pending(callback.message, state)
    await callback.answer()


async def show_admin_pending(message: Message, state: FSMContext):
    await state.clear()

    cars = get_pending_cars()
    instagram_cars = get_pending_instagram_cars()
    if not cars and not instagram_cars:
        await message.answer(
            "📥 Кўриб чиқиш учун янги эълон йўқ.",
            reply_markup=admin_back_keyboard()
        )
        return

    await message.answer(
        f"📥 Тўлов/эълон текшируви: {len(cars)} та; "
        f"Instagram’да жойлаш керак: {len(instagram_cars)} та."
    )
    for car in cars:
        seller_id = car["seller_user_id"] or "номаълум"
        package = AD_PACKAGE_DETAILS.get(car["ad_package"])
        package_info = ""
        if package:
            platform, count, _ = package
            package_info = (
                f"\n📦 {platform}, {count} марта — "
                f"{format_sum(car['payment_amount'])}"
            )
        caption = (
            f"📥 Янги сотув эълони №{car['id']}\n"
            f"👤 Сотувчи ID: {seller_id}"
            f"{package_info}\n"
            f"💳 Тўлов: {car['payment_status']}\n\n"
            f"{format_car(car)}"
        )
        photos = json.loads(car["photos"] or "[]")
        if photos:
            await bot.send_photo(
                message.chat.id,
                photos[0],
                caption=caption,
                reply_markup=seller_review_keyboard(car["id"])
            )
        else:
            await message.answer(
                caption, reply_markup=seller_review_keyboard(car["id"])
            )
        if car["payment_receipt_file_id"]:
            receipt_caption = (
                f"🧾 Эълон №{car['id']} учун тўлов чеки — "
                f"{format_sum(car['payment_amount'])}"
            )
            if car["payment_receipt_type"] == "photo":
                await bot.send_photo(
                    message.chat.id,
                    car["payment_receipt_file_id"],
                    caption=receipt_caption
                )
            else:
                await bot.send_document(
                    message.chat.id,
                    car["payment_receipt_file_id"],
                    caption=receipt_caption
                )
    for car in instagram_cars:
        package = AD_PACKAGE_DETAILS.get(car["ad_package"])
        platform, total, _ = package or ("Instagram", 1, "")
        await message.answer(
            f"📸 Instagram’да жойлаш керак: эълон №{car['id']}\n"
            f"Тариф: {platform}, {total} марта\n\n"
            f"{format_car(car)}",
            reply_markup=instagram_manual_keyboard(car["id"])
        )


async def show_pending_promotions(message: Message, state: FSMContext):
    await state.clear()
    cars = get_pending_promotions()
    if not cars:
        await message.answer(
            "⏰ Ҳозирча админ тасдиғини кутаётган реклама йўқ.",
            reply_markup=admin_back_keyboard()
        )
        return

    await message.answer("⏰ Қайта жойлаш навбатидаги эълонлар:")
    for car in cars:
        occurrence = (
            car["promotion_count"] + car["promotion_skipped"] + 1
        )
        text = (
            f"⏰ Эълон №{car['id']} — {occurrence}/"
            f"{car['promotion_total']}-жойлаш навбати.\n\n"
            f"{format_car(car)}"
        )
        keyboard = promotion_review_keyboard(car["id"])
        photos = json.loads(car["photos"] or "[]")
        if photos:
            await bot.send_photo(message.chat.id, photos[0])
        await message.answer(text, reply_markup=keyboard)


@dp.callback_query(F.data == "admin:channels")
async def admin_manage_channels(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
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
    if not is_admin(callback.from_user.id):
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await start_admin_channel(callback.message, state)
    await callback.answer()


async def start_admin_channel(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(ChannelForm.identifier)
    await message.answer(
        "Обуначилар сонига чеклов йўқ.\n"
        "Очиқ канал ёки гуруҳ ҳаволасини (https://t.me/kanal) ёки ёпиқ "
        "канал/гуруҳ таклиф ҳаволасини (https://t.me/+...) юборинг.\n"
        "ID ва @username қабул қилинмайди. Ёпиқ канал/гуруҳ учун ботни "
        "администратор қилинг ва ундан бирор постни ботга forward қилинг. "
        "Ботда хабар юбориш ҳуқуқи бўлиши шарт.",
        reply_markup=admin_back_keyboard()
    )


def parse_private_channel_invite_link(value):
    url = value if "://" in value else f"https://{value}"
    parsed = urlparse(url)
    if parsed.netloc.lower() not in {
        "t.me", "www.t.me", "telegram.me", "www.telegram.me"
    }:
        return None
    parts = [part for part in parsed.path.split("/") if part]
    if parts and (
        parts[0].startswith("+")
        or (parts[0] == "joinchat" and len(parts) > 1)
    ):
        return url
    return None


def parse_channel_identifier(value):
    value = value.strip()
    if value.startswith("@") or (
        value.startswith("-100") and value[1:].isdigit()
    ):
        return None, "Фақат очиқ канал ҳаволасини киритинг (https://t.me/kanal)."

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
            "Ёпиқ канал invite ҳаволаси қабул қилинмайди. "
            "Очиқ канал ҳаволасини киритинг."
        )
    if parts[0] == "s" and len(parts) > 1:
        parts.pop(0)
    if parts[0] == "c" and len(parts) > 1 and parts[1].isdigit():
        return None, "Ёпиқ канал ҳаволаси қабул қилинмайди."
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


async def prepare_channel_preview(
    message: Message, state: FSMContext, chat, invite_link, identifier
):
    chat_type = getattr(chat.type, "value", chat.type)
    if chat_type not in {"channel", "group", "supergroup"}:
        await message.answer(
            "❌ Бу ҳавола Telegram канали ёки гуруҳига тегишли эмас."
        )
        return

    bot_user = await bot.get_me()
    membership = await bot.get_chat_member(chat.id, bot_user.id)
    can_post = (
        chat_type != "channel"
        or getattr(membership, "can_post_messages", False)
    )
    if membership.status not in ("administrator", "creator") or not can_post:
        target = "каналга" if chat_type == "channel" else "гуруҳга"
        permission = (
            "пост ёзиш ҳуқуқини" if chat_type == "channel"
            else "хабар юбориш ҳуқуқини"
        )
        await message.answer(
            f"❌ Бот бу {target} хабар юбора олмайди. "
            f"Уни {target} администратор қилиб қўшинг ва "
            f"{permission} беринг."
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

    await state.update_data(
        pending_channel_id=channel_id,
        pending_channel_title=title,
        pending_channel_description=getattr(chat, "description", None),
        pending_channel_photo_id=(
            chat.photo.big_file_id if chat.photo else None
        ),
        pending_channel_invite_link=invite_link
    )
    await show_channel_preview(message, state, await state.get_data())


@dp.message(ChannelForm.identifier, F.from_user.id.in_(ADMIN_IDS), F.text)
async def save_channel(message: Message, state: FSMContext):
    identifier = message.text.strip()
    private_invite_link = parse_private_channel_invite_link(identifier)
    if private_invite_link:
        await state.update_data(
            pending_channel_invite_link=private_invite_link
        )
        await state.set_state(ChannelForm.private_post)
        await message.answer(
            "🔗 Ёпиқ канал ҳаволаси қабул қилинди, лекин канал ҳали "
            "уланмади ва эълон тарқатиш рўйхатида кўринмайди.\n"
            "1) Ботни каналга пост ёзиш ҳуқуқи билан администратор қилинг.\n"
            "2) Ёпиқ каналдан бирор постни шу ботга forward қилинг.\n"
            "3) Канал маълумотларини текшириб, «Канални қўшиш»ни босинг."
        )
        return

    chat_id, parse_error = parse_channel_identifier(identifier)
    if parse_error:
        await message.answer(f"❗ {parse_error}")
        return

    try:
        chat = await bot.get_chat(chat_id)
        public_link = (
            f"https://t.me/{chat.username}" if chat.username else None
        )
        await prepare_channel_preview(
            message,
            state,
            chat,
            public_link or getattr(chat, "invite_link", None),
            identifier
        )
    except Exception as error:
        await message.answer(
            f"❌ Канални қўшиб бўлмади: {error}\n"
            "Ҳаволани текширинг ва ботни каналга администратор қилинг."
        )


@dp.message(ChannelForm.private_post, F.from_user.id.in_(ADMIN_IDS))
async def save_private_channel_post(message: Message, state: FSMContext):
    origin = message.forward_origin
    origin_type = getattr(origin, "type", None)
    origin_type = getattr(origin_type, "value", origin_type)
    chat = getattr(origin, "chat", None)
    if origin_type not in {"channel", "chat"} or not chat:
        await message.answer(
            "❗ Ёпиқ канал ёки гуруҳдан бирор постни forward қилинг. "
            "Матн ёки invite ҳаволасининг ўзи етарли эмас."
        )
        return

    data = await state.get_data()
    invite_link = data.get("pending_channel_invite_link")
    if not invite_link:
        await state.clear()
        await message.answer(
            "❌ Таклиф ҳаволаси топилмади. Канал қўшишни қайта бошланг."
        )
        return

    try:
        await prepare_channel_preview(
            message, state, chat, invite_link, chat.title or "Ёпиқ канал"
        )
    except Exception as error:
        await message.answer(
            f"❌ Канални текшириб бўлмади: {error}\n"
            "Бот каналга администратор қилиб қўшилганини текширинг."
        )


@dp.message(ChannelForm.invite_link, F.from_user.id.in_(ADMIN_IDS), F.text)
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
    if not is_admin(callback.from_user.id):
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

    add_channel(channel_id, title, invite_link)
    await state.clear()
    notification_error = None
    try:
        await bot.send_message(
            channel_id,
            "✅ AVTOON UZ боти ушбу каналга уланди."
        )
    except Exception as error:
        notification_error = str(error)

    channels = get_channels()
    await callback.message.edit_reply_markup(reply_markup=None)
    confirmation = (
        f"✅ {title} канали сақланди. Жами: {len(channels)} та канал."
    )
    if notification_error:
        confirmation += (
            "\n⚠️ Каналга уланиш хабари юборилмади: "
            f"{notification_error}"
        )
    await callback.message.answer(
        confirmation,
        reply_markup=channel_menu(channels)
    )
    await callback.answer("Канал сақланди.")


@dp.callback_query(F.data == "admin:channel:cancel")
async def cancel_channel_add(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(
        "Канал қўшиш бекор қилинди.",
        reply_markup=channel_menu(get_channels())
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("admin:channel:remove:"))
async def admin_remove_channel(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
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
    if not is_admin(callback.from_user.id):
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await start_admin_car(callback.message, state)
    await callback.answer()


async def start_admin_car(message: Message, state: FSMContext):
    await state.clear()
    await state.update_data(seller_submission=False)
    await start_car_form(
        message,
        state,
        reply_markup=admin_back_keyboard()
    )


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


def ad_offer_text():
    channels = get_channels()
    channel_lines = []
    for index, channel in enumerate(channels, 1):
        channel_id = str(channel["channel_id"])
        channel_link = channel["invite_link"]
        channel_name = (
            channel_id
            if channel_id.startswith("@")
            else channel_link or channel["title"]
        )
        channel_lines.append(f"{index} {channel_name}")
    channel_list = "\n".join(channel_lines) or "Ҳозирча канал қўшилмаган."

    return (
        f"❗ ЭЪЛОНИНГИЗ {len(channels)} ТА КАНАЛ ВА ГУРУҲГА "
        f"ЖОЙЛАНАДИ!\n\n{channel_list}\n\n"
        "📌 Эълон бериш нархлари:\n\n"
        "✅ 1 марталик жойлаш — "
        f"{format_sum(get_setting('price_placement_1'))}\n"
        "🔹 (1 марта жойланади)\n\n"
        "✅ 3 марталик жойлаш — "
        f"{format_sum(get_setting('price_placement_3'))}\n"
        "🔹 (3 марта, 3 кун оралатиб)\n\n"
        "✅ 5 марталик VIP жойлаш — "
        f"{format_sum(get_setting('price_placement_5_vip'))}\n"
        "🔹 (5 марта, 3 кун оралатиб)\n\n"
        "📊 Каналларимизда кўриниш жуда яхши!"
    )


def payment_card_message_text():
    card_number = get_setting("payment_card_number")
    card_holder = get_setting("payment_card_holder")
    if not card_number or not card_holder:
        return None
    return (
        "💳 ТЎЛОВ УЧУН КАРТА:\n\n"
        f"{card_number}\n"
        f"{card_holder}\n\n"
        "⚡ Илтимос, тўловни амалга оширгандан кейин чек "
        "скриншотини албатта юборинг! Бу эълонингизни тезкор "
        "жойлашимиз учун керак."
    )


def car_form_checklist():
    return (
        "Машина сотиш учун маълумотларни қуйидаги тартибда юборинг:\n"
        f"✅ Расм (1 тадан {MAX_PHOTOS} тагача)\n"
        "✅ Модель\n✅ Позиция\n✅ Краска\n✅ Ранги\n✅ Йили\n"
        "✅ Пробег\n✅ Ёқилғи\n✅ Нархи\n✅ Телефон\n✅ Вилоят\n"
        "✅ Қўшимча маълумот (ихтиёрий)"
    )


def customer_car_request_text():
    return (
        f"{car_form_checklist()}\n\n"
        "📸 1-қадам: 1–5 та расмни битта альбом қилиб юборинг.\n"
        "📝 Қолган маълумотларни шу тартибда, алоҳида хабарларда "
        "ёки битта хабарда юборинг. Администратор маълумотларни "
        "текшириб, эълон тайёрлайди."
    )


async def start_car_form(message: Message, state: FSMContext, intro="",
                         reply_markup=None):
    chat_id = message.chat.id
    photo_form_generations[chat_id] = (
        photo_form_generations.get(chat_id, 0) + 1
    )
    pending_task = photo_album_tasks.pop(chat_id, None)
    if pending_task:
        pending_task.cancel()
    await state.update_data(photos=[])
    await state.set_state(CarForm.photo)
    text = (intro + "\n\n" if intro else "") + car_form_checklist()
    text += (
        "\n\n📸 1-қадам: 1–5 та расмни битта альбом қилиб юборинг. "
        "Альбомдан кейин бот автоматик давом этади."
    )
    await message.answer(text, reply_markup=reply_markup)


async def begin_seller_form(message: Message, state: FSMContext):
    await state.clear()
    requires_payment = has_previous_seller_ad(message.from_user.id)
    await state.update_data(
        seller_submission=True, payment_required=requires_payment
    )
    if requires_payment:
        if not get_setting("payment_card_number") or not get_setting(
            "payment_card_holder"
        ):
            await state.clear()
            await message.answer(
                "❌ Тўлов картаси ҳали администратор томонидан "
                "созланмаган. Кейинроқ қайта уриниб кўринг."
            )
            return
        await state.set_state(SellerPackage.choose)
        await message.answer(
            ad_offer_text()
            + "\n\nБу Telegram ID учун биринчи эълон бепул бўлган. "
            "Янги эълон учун пакетни танланг ва маълумотлардан кейин "
            "тўлов чекини юборинг:",
            reply_markup=seller_package_keyboard()
        )
        return

    await start_car_form(message, state)


@dp.message(F.text == "🚘 Машина сотиш")
async def start_seller_listing(message: Message, state: FSMContext):
    if is_admin(message.from_user.id):
        await open_admin_panel(message, state)
        return
    channels = get_channels()
    if not channels:
        await message.answer(
            "Ҳозирча эълон қабул қилинадиган каналлар белгиланмаган. "
            "Администраторга мурожаат қилинг.",
            reply_markup=main_menu(is_admin(message.from_user.id))
        )
        return

    retry_channels, not_joined, check_errors = (
        await find_unsubscribed_channels(channels, message.from_user.id)
    )
    if not retry_channels:
        await begin_seller_form(message, state)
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

    await begin_seller_form(callback.message, state)


@dp.callback_query(F.data.startswith("seller:package:"))
async def choose_seller_package(
    callback: CallbackQuery, state: FSMContext
):
    package_id = callback.data.rsplit(":", 1)[1]
    package = AD_PACKAGE_DETAILS.get(package_id)
    if not package or await state.get_state() != SellerPackage.choose.state:
        await callback.answer("Тариф танлаш вақти ўтган.", show_alert=True)
        return
    if not get_setting("payment_card_number") or not get_setting(
        "payment_card_holder"
    ):
        await state.clear()
        await callback.message.answer(
            "❌ Тўлов маълумотлари созланмаган. Администраторга мурожаат қилинг."
        )
        await callback.answer()
        return

    platform, count, price_key = package
    includes_telegram = platform.startswith("Telegram")
    includes_instagram = platform == "Telegram + Instagram"
    await state.update_data(
        ad_package=package_id,
        payment_amount=int(get_setting(price_key)),
        payment_status="pending",
        promotion_total=count if includes_telegram else 0,
        promotion_count=0,
        promotion_channel_ids="[]",
        instagram_total=count if includes_instagram else 0,
        instagram_count=0,
        instagram_status=(
            "awaiting_manual" if includes_instagram else "not_required"
        )
    )
    await start_car_form(
        callback.message,
        state,
        intro=(
            f"💳 Танланган тариф: {platform}, {count} марта — "
            f"{format_sum(get_setting(price_key))}.\n"
            "Барча маълумотлардан кейин тўлов чекини юборинг."
        )
    )
    await callback.answer()


@dp.message(CarForm.brand, F.text)
async def get_brand(message: Message, state: FSMContext):
    await state.update_data(brand=message.text)
    await state.set_state(CarForm.position)
    await message.answer("3️⃣ Позициясини киритинг:")


@dp.message(CarForm.position, F.text)
async def get_position(message: Message, state: FSMContext):
    await state.update_data(position=message.text)
    await state.set_state(CarForm.paint)
    await message.answer("4️⃣ Краска ҳолатини киритинг:")


@dp.message(CarForm.paint, F.text)
async def get_paint(message: Message, state: FSMContext):
    await state.update_data(paint=message.text)
    await state.set_state(CarForm.color)
    await message.answer("5️⃣ Машина рангини киритинг:")


@dp.message(CarForm.color, F.text)
async def get_color(message: Message, state: FSMContext):
    await state.update_data(color=message.text)
    await state.set_state(CarForm.year)
    await message.answer("6️⃣ Машина йилини киритинг:")


@dp.message(CarForm.year, F.text)
async def get_year(message: Message, state: FSMContext):
    await state.update_data(year=message.text)
    await state.set_state(CarForm.mileage)
    await message.answer("7️⃣ Пробегини киритинг:")


@dp.message(CarForm.mileage, F.text)
async def get_mileage(message: Message, state: FSMContext):
    await state.update_data(mileage=message.text)
    await state.set_state(CarForm.fuel)
    await message.answer("8️⃣ Ёқилғи турини киритинг:")


@dp.message(CarForm.fuel, F.text)
async def get_fuel(message: Message, state: FSMContext):
    await state.update_data(fuel=message.text)
    await state.set_state(CarForm.price)
    await message.answer("9️⃣ Нархини киритинг:")


@dp.message(CarForm.price, F.text)
async def get_price(message: Message, state: FSMContext):
    await state.update_data(price=message.text)
    await state.set_state(CarForm.phone)
    await message.answer("🔟 Телефон рақамини киритинг:")


@dp.message(CarForm.phone, F.text)
async def get_phone(message: Message, state: FSMContext):
    await state.update_data(phone=message.text)
    await state.set_state(CarForm.location)
    await message.answer("1️⃣1️⃣ Вилоят ва туманни киритинг:")


async def finish_car_details(message: Message, state: FSMContext, data):
    if data.get("payment_required"):
        await state.set_state(SellerPayment.receipt)
        amount = format_sum(data["payment_amount"])
        await message.answer(
            "💳 Тўловни қуйидаги картага амалга оширинг:\n"
            f"Карта: {get_setting('payment_card_number')}\n"
            f"Карта эгаси: {get_setting('payment_card_holder')}\n"
            f"Сумма: {amount}\n\n"
            "✅ Тўлов чекининг расмини юборинг. Чексиз эълон қабул қилинмайди."
        )
        return
    await save_and_submit_car(message, state, data)


@dp.message(CarForm.location, F.text)
async def get_location(message: Message, state: FSMContext):
    await state.update_data(location=message.text, additional_info="")
    await state.set_state(CarForm.additional_choice)
    await message.answer(
        "📝 Эълонга қўшимча маълумот қўшасизми?",
        reply_markup=additional_info_choice_keyboard()
    )


@dp.callback_query(F.data == "car:additional:yes")
async def choose_additional_info(callback: CallbackQuery, state: FSMContext):
    if await state.get_state() != CarForm.additional_choice.state:
        await callback.answer("Қўшимча маълумот қўшиш вақти ўтган.", show_alert=True)
        return
    await state.set_state(CarForm.additional_info)
    await callback.message.answer(
        "📝 Қўшимча маълумотни ёзинг:"
    )
    await callback.answer()


@dp.callback_query(F.data == "car:additional:no")
async def skip_additional_info(callback: CallbackQuery, state: FSMContext):
    if await state.get_state() != CarForm.additional_choice.state:
        await callback.answer("Қўшимча маълумот қўшиш вақти ўтган.", show_alert=True)
        return
    await state.update_data(additional_info="")
    await callback.answer()
    await finish_car_details(
        callback.message,
        state,
        await state.get_data()
    )


@dp.message(CarForm.additional_info, F.text)
async def get_additional_info(message: Message, state: FSMContext):
    additional_info = message.text.strip()
    if not additional_info:
        await message.answer("Илтимос, қўшимча маълумотни ёзинг:")
        return
    await state.update_data(additional_info=additional_info)
    await finish_car_details(
        message,
        state,
        await state.get_data()
    )


async def continue_car_form_after_photos(message, state, photo_count):
    await state.set_state(CarForm.brand)
    await message.answer(
        f"✅ {photo_count} та расм қабул қилинди.\n"
        "2️⃣ Машина моделини киритинг:"
    )


async def finish_photo_album(message, state, chat_id, generation):
    task = asyncio.current_task()
    try:
        await asyncio.sleep(1)
        lock = photo_collection_locks[chat_id]
        async with lock:
            if (
                photo_form_generations.get(chat_id) != generation
                or await state.get_state() != CarForm.photo.state
            ):
                return
            data = await state.get_data()
            photo_count = len(data.get("photos", []))
            await state.set_state(CarForm.brand)
        await continue_car_form_after_photos(message, state, photo_count)
    except asyncio.CancelledError:
        return
    finally:
        if photo_album_tasks.get(chat_id) is task:
            photo_album_tasks.pop(chat_id, None)


@dp.message(CarForm.photo, F.photo)
async def get_photo(message: Message, state: FSMContext):
    chat_id = message.chat.id
    lock = photo_collection_locks.setdefault(chat_id, asyncio.Lock())
    async with lock:
        if await state.get_state() != CarForm.photo.state:
            return
        data = await state.get_data()
        photos = list(data.get("photos", []))
        if len(photos) >= MAX_PHOTOS:
            await message.answer(
                f"❗ Кўпи билан {MAX_PHOTOS} та расм юбориш мумкин."
            )
            return
        photos.append(message.photo[-1].file_id)
        await state.update_data(photos=photos)
        pending_task = photo_album_tasks.get(chat_id)
        if pending_task:
            pending_task.cancel()

        if message.media_group_id:
            generation = photo_form_generations.get(chat_id, 0)
            photo_album_tasks[chat_id] = asyncio.create_task(
                finish_photo_album(message, state, chat_id, generation)
            )
            return

        photo_album_tasks.pop(chat_id, None)
    await continue_car_form_after_photos(message, state, len(photos))


async def save_and_submit_car(
    message: Message, state: FSMContext, data, receipt_message=None
):
    seller_submission = data.get("seller_submission", False)
    if receipt_message:
        receipt_photo = (
            receipt_message.photo[-1].file_id
            if receipt_message.photo else None
        )
        receipt_document = (
            receipt_message.document.file_id
            if receipt_message.document else None
        )
        data["payment_receipt_file_id"] = receipt_photo or receipt_document
        data["payment_receipt_type"] = (
            "photo" if receipt_photo else "document"
        )
        data["payment_status"] = "pending"

    seller_user_id = message.from_user.id if seller_submission else None
    car_id = save_car(
        data,
        data.get("photos", []),
        status="pending" if seller_submission else "draft",
        seller_user_id=seller_user_id
    )
    car = get_car(car_id)

    try:
        if seller_submission:
            package_id = car["ad_package"]
            package = AD_PACKAGE_DETAILS.get(package_id)
            package_label = ""
            if package:
                platform, count, _ = package
                package_label = (
                    f"\n📦 Тариф: {platform}, {count} марта\n"
                    f"💳 Тўлов: {format_sum(car['payment_amount'])}\n"
                    f"🧾 Чек: {'бор' if car['payment_receipt_file_id'] else 'талаб қилинмаган'}\n"
                )
            seller_caption = (
                f"{format_seller_info(message.from_user)}\n"
                f"{package_label}\n{format_car(car)}"
            )
            photos = data.get("photos", [])
            delivery_failures = []
            delivered = 0
            for admin_id in ADMIN_IDS:
                try:
                    if len(photos) == 1:
                        await bot.send_photo(
                            admin_id, photos[0], caption=seller_caption
                        )
                    else:
                        media = [
                            InputMediaPhoto(
                                media=photo,
                                caption=seller_caption if index == 0 else None
                            )
                            for index, photo in enumerate(photos)
                        ]
                        await bot.send_media_group(admin_id, media)
                    if receipt_message:
                        await bot.copy_message(
                            admin_id,
                            from_chat_id=message.chat.id,
                            message_id=receipt_message.message_id
                        )
                    await bot.send_message(
                        admin_id,
                        f"📥 Янги сотув эълони №{car_id}. "
                        "Тўловни текшириб, тасдиқланг ёки рад этинг.",
                        reply_markup=seller_review_keyboard(car_id)
                    )
                    delivered += 1
                except Exception as error:
                    delivery_failures.append((admin_id, error))
                    print(
                        f"SELLER ADMIN NOTICE ERROR: admin_id={admin_id}, "
                        f"car_id={car_id}: {type(error).__name__}: {error}"
                    )
            if not delivered:
                raise RuntimeError(
                    "Эълон ҳеч бир администраторга етказилмади: "
                    + "; ".join(
                        f"{admin_id}: {error}"
                        for admin_id, error in delivery_failures
                    )
                )
            await message.answer(
                f"✅ Эълонингиз администраторга юборилди. "
                f"Текширувдан кейин жойланади. Рақами: {car_id}",
                reply_markup=main_menu(is_admin(message.from_user.id))
            )
            if delivery_failures:
                await message.answer(
                    "⚠️ Айрим администраторларга хабар етказилмади."
                )
            await state.clear()
        else:
            await state.clear()
            await show_admin_broadcast_selector(message, state, car_id)
    except Exception as error:
        await state.clear()
        await message.answer(
            f"❌ Эълонни юборишда хатолик:\n{error}\n\n"
            "Маълумот сақланган бўлиши мумкин; администратор панелидан "
            "эълон ҳолатини текширинг.",
            reply_markup=main_menu(is_admin(message.from_user.id))
        )


async def show_admin_broadcast_selector(
    message: Message, state: FSMContext, car_id: int
):
    channels = get_channels()
    if not channels:
        await state.clear()
        await message.answer(
            f"✅ Эълон №{car_id} сақланди, аммо уланган канал йўқ. "
            "Канал қўшгандан кейин админ панелидан тарқатиш мумкин."
        )
        return
    car = get_car(car_id)
    try:
        selected = json.loads(car["promotion_channel_ids"] or "[]")
    except json.JSONDecodeError:
        selected = []
    await state.clear()
    await state.update_data(
        broadcast_car_id=car_id,
        selected_channel_ids=[str(channel_id) for channel_id in selected]
    )
    await state.set_state(AdminBroadcast.channels)
    await message.answer(
        f"📣 Эълон №{car_id} учун каналларни танланг:",
        reply_markup=admin_broadcast_keyboard(car_id, channels, selected)
    )


@dp.callback_query(F.data.startswith("admin:broadcast:"))
async def admin_broadcast_action(
    callback: CallbackQuery, state: FSMContext
):
    if not is_admin(callback.from_user.id):
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    parts = callback.data.split(":", 4)
    if len(parts) < 4:
        await callback.answer("Тарқатиш маълумоти нотўғри.", show_alert=True)
        return
    action = parts[2]
    try:
        car_id = int(parts[3])
    except ValueError:
        await callback.answer("Эълон рақами нотўғри.", show_alert=True)
        return

    if action == "open":
        car = get_car(car_id)
        if not car or car["status"] != "draft":
            await callback.answer("Тарқатилмаган эълон топилмади.", show_alert=True)
            return
        await show_admin_broadcast_selector(
            callback.message, state, car_id
        )
        await callback.answer()
        return

    data = await state.get_data()
    if (
        await state.get_state() != AdminBroadcast.channels.state
        or data.get("broadcast_car_id") != car_id
    ):
        await callback.answer(
            "Тарқатиш сессияси топилмади. Эълонни админ панелидан қайта очинг.",
            show_alert=True
        )
        return

    channels = get_channels()
    selected = [str(value) for value in data.get("selected_channel_ids", [])]
    available = {str(channel["channel_id"]) for channel in channels}
    if action == "all":
        selected = (
            [] if set(selected) == available else
            [str(channel["channel_id"]) for channel in channels]
        )
    elif action == "toggle" and len(parts) == 5:
        channel_id = parts[4]
        if channel_id not in available:
            await callback.answer("Канал рўйхатда йўқ.", show_alert=True)
            return
        if channel_id in selected:
            selected.remove(channel_id)
        else:
            selected.append(channel_id)
    elif action == "cancel":
        await state.clear()
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer(
            "Тарқатиш бекор қилинди.",
            reply_markup=admin_menu()
        )
        await callback.answer()
        return
    elif action == "send":
        if not selected:
            await callback.answer(
                "Аввал камида битта канални танланг.", show_alert=True
            )
            return
        selected_channels = [
            channel for channel in channels
            if str(channel["channel_id"]) in selected
        ]
        car = get_car(car_id)
        if not car or car["status"] != "draft":
            await callback.answer(
                "Эълон топилмади ёки аллақачон тарқатилган.",
                show_alert=True
            )
            return

        save_promotion_selection(
            car_id, selected, total=1, count=0, next_at=None
        )
        car = get_car(car_id)
        sent_channels, errors = await publish_car_to_channels(
            car, channels=selected_channels
        )
        if errors:
            await callback.message.answer(
                f"⚠️ {len(sent_channels)}/{len(selected_channels)} та каналга "
                "юборилди. Қолганларини тугмани қайта босиб урининг:\n"
                + "\n".join(f"• {title}: {error}" for title, error in errors)
            )
            await callback.answer(
                "Айрим каналларга жойлаш муваффақиятсиз.",
                show_alert=True
            )
            return

        update_car_status(car_id, "published")
        save_promotion_selection(
            car_id, selected, total=1, count=1, next_at=None
        )
        await state.clear()
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer(
            f"✅ Эълон №{car_id} {len(selected_channels)} та танланган каналга "
            "тарқатилди.\n\n"
            "Мижоз билан битим якунландими? Қўшимча сотув/харид "
            "натижаси пости тайёрлаймизми?",
            reply_markup=customer_success_prompt_keyboard(car_id)
        )
        await callback.answer("Эълон тарқатилди.")
        return
    else:
        await callback.answer("Амал нотўғри.", show_alert=True)
        return

    await state.update_data(selected_channel_ids=selected)
    await callback.message.edit_reply_markup(
        reply_markup=admin_broadcast_keyboard(car_id, channels, selected)
    )
    await callback.answer("Танлов янгиланди.")


async def publish_customer_success_post(post_id: int, report_message: Message):
    post = get_customer_success_post(post_id)
    if not post:
        await report_message.answer("❌ Натижа пости топилмади.")
        return

    try:
        photos = json.loads(post["photos"])
        destinations = json.loads(post["destinations"])
        delivered = get_customer_success_deliveries(post_id)
    except (TypeError, json.JSONDecodeError) as error:
        update_customer_success_post_status(post_id, "failed")
        await report_message.answer(
            f"❌ Натижа пости маълумотини ўқиб бўлмади: {error}"
        )
        return

    if not 1 <= len(photos) <= 5 or not destinations:
        update_customer_success_post_status(post_id, "failed")
        await report_message.answer(
            "❌ Натижа постида расм ёки юбориш учун каналлар йўқ."
        )
        return

    failures = []
    for destination in destinations:
        channel_id = destination["channel_id"]
        if channel_id in delivered:
            continue
        try:
            if len(photos) == 1:
                result = await bot.send_photo(
                    chat_id=channel_id,
                    photo=photos[0],
                    caption=post["caption"]
                )
                message_ids = [result.message_id]
            else:
                media = [
                    InputMediaPhoto(
                        media=file_id,
                        caption=post["caption"] if index == 0 else None
                    )
                    for index, file_id in enumerate(photos)
                ]
                result = await bot.send_media_group(
                    chat_id=channel_id, media=media
                )
                message_ids = [item.message_id for item in result]
            save_customer_success_delivery(
                post_id, channel_id, message_ids
            )
            delivered[channel_id] = message_ids
        except Exception as error:
            failures.append((destination["title"], str(error)))

    if failures:
        update_customer_success_post_status(post_id, "partial")
        await report_message.answer(
            f"⚠️ Натижа пости {len(delivered)}/{len(destinations)} та "
            "каналга юборилди. Хатолар:\n"
            + "\n".join(
                f"• {title}: {error}" for title, error in failures
            ),
            reply_markup=customer_success_retry_keyboard(post_id)
        )
        return

    update_customer_success_post_status(post_id, "published")
    await report_message.answer(
        f"✅ Натижа пости барча {len(destinations)} та уланган "
        "канал ва гуруҳга юборилди."
    )


async def finish_customer_success_post(
    message: Message, state: FSMContext, details: str
):
    data = await state.get_data()
    car_id = data.get("success_story_car_id")
    photos = data.get("success_story_photos", [])
    outcome = data.get("success_story_outcome")
    payment = data.get("success_story_payment")
    car = get_car(car_id) if car_id else None
    if not car or car["status"] != "published":
        await state.clear()
        await message.answer(
            "❌ Асосий эълон топилмади. Натижа пости яратилмади."
        )
        return
    if (
        not 1 <= len(photos) <= 5
        or outcome not in {"sold", "bought"}
        or payment not in {"cash", "installments"}
    ):
        await message.answer(
            "❌ Расмлар ёки натижа маълумоти тўлиқ эмас. "
            "Илтимос, администратор панели орқали қайта бошланг."
        )
        await state.clear()
        return

    channels = get_channels()
    if not channels:
        await message.answer(
            "❌ Уланган канал ёки гуруҳ йўқ. Натижа пости яратилмади."
        )
        await state.clear()
        return

    channel_url = (get_setting("success_story_channel_url") or "").strip()
    if not channel_url:
        await message.answer(
            "❌ Сотув постидаги Telegram канал ҳаволаси созланмаган. "
            "Администратор панелида ҳаволани киритинг."
        )
        await state.clear()
        return

    outcome_text = (
        "машина сотилди" if outcome == "sold" else "машина сотиб олинди"
    )
    payment_text = (
        "Нақдга" if payment == "cash" else "Бўлиб тўлаш"
    )
    caption = (
        f"🎉 Яна бир {outcome_text}!\n\n"
        f"🚘 Модель: {car['brand']}\n"
        f"📅 Йили: {car['year']}\n"
        f"💰 Нарх: {car['price']}\n"
        f"💳 Тўлов: {payment_text}\n"
        f"📍 Манзил: {car['location']}"
    )
    details = details.strip()
    if details:
        caption += f"\n\nℹ️ Қўшимча маълумот: {details}"
    caption += f"\n\n📢 Каналимиз: {channel_url}"
    if len(caption) > 1024:
        await message.answer(
            "❌ Матн расм билан юбориш учун жуда узун. "
            "Қисқароқ маълумот киритинг."
        )
        return

    post_id = create_customer_success_post(
        car_id, photos, caption, channels
    )
    await state.clear()
    await message.answer("⏳ Натижа пости каналларга юборилмоқда…")
    await publish_customer_success_post(post_id, message)


@dp.callback_query(F.data.startswith("admin:success:"))
async def customer_success_action(
    callback: CallbackQuery, state: FSMContext
):
    if not is_admin(callback.from_user.id):
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return

    parts = callback.data.split(":")
    if len(parts) < 4:
        await callback.answer("Амал маълумоти нотўғри.", show_alert=True)
        return

    action = parts[2]
    if action in {"start", "skip"}:
        try:
            car_id = int(parts[3])
        except ValueError:
            await callback.answer("Эълон рақами нотўғри.", show_alert=True)
            return
        if action == "skip":
            await callback.message.edit_reply_markup(reply_markup=None)
            await callback.answer("Натижа пости ўтказиб юборилди.")
            return

        car = get_car(car_id)
        if not car or car["status"] != "published":
            await callback.answer(
                "Эълон топилмади ёки ҳали тарқатилмаган.",
                show_alert=True
            )
            return
        await state.clear()
        await state.update_data(
            success_story_car_id=car_id,
            success_story_photos=[]
        )
        await state.set_state(CustomerSuccessPost.photos)
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer(
            f"📸 Эълон №{car_id} учун натижа постидаги 1–5 та расмни "
            "юборинг. Барча расмларни юборгач /done босинг. "
            "Бекор қилиш учун /cancel."
        )
        await callback.answer()
        return

    if action == "outcome":
        if await state.get_state() != CustomerSuccessPost.outcome.state:
            await callback.answer(
                "Натижа пости сессияси топилмади.", show_alert=True
            )
            return
        outcome = parts[3]
        if outcome not in {"sold", "bought"}:
            await callback.answer("Танлов нотўғри.", show_alert=True)
            return
        await state.update_data(success_story_outcome=outcome)
        await state.set_state(CustomerSuccessPost.payment)
        await callback.message.answer(
            "💳 Тўлов турини танланг:",
            reply_markup=customer_success_payment_keyboard()
        )
        await callback.answer()
        return

    if action == "payment":
        if await state.get_state() != CustomerSuccessPost.payment.state:
            await callback.answer(
                "Натижа пости сессияси топилмади.", show_alert=True
            )
            return
        payment = parts[3]
        if payment not in {"cash", "installments"}:
            await callback.answer("Танлов нотўғри.", show_alert=True)
            return
        await state.update_data(success_story_payment=payment)
        await state.set_state(CustomerSuccessPost.details)
        await callback.message.answer(
            "✍️ Харидор/сотув ҳақида қўшимча маълумот киритинг. "
            "Керак бўлмаса /skip юборинг."
        )
        await callback.answer()
        return

    if action == "retry":
        try:
            post_id = int(parts[3])
        except ValueError:
            await callback.answer("Пост рақами нотўғри.", show_alert=True)
            return
        await callback.answer("Юбориш қайта бошланди.")
        await publish_customer_success_post(post_id, callback.message)
        return

    await callback.answer("Амал топилмади.", show_alert=True)


@dp.message(
    CustomerSuccessPost.photos,
    Command("done"),
    F.from_user.id.in_(ADMIN_IDS)
)
async def finish_customer_success_photos(
    message: Message, state: FSMContext
):
    chat_id = message.chat.id
    lock = photo_collection_locks.setdefault(chat_id, asyncio.Lock())
    async with lock:
        data = await state.get_data()
        photos = data.get("success_story_photos", [])
        if not photos:
            await message.answer("❌ Аввал камида битта расм юборинг.")
            return
        await state.set_state(CustomerSuccessPost.outcome)
    await message.answer(
        "Натижани танланг:",
        reply_markup=customer_success_outcome_keyboard()
    )


@dp.message(
    CustomerSuccessPost.photos,
    F.photo,
    F.from_user.id.in_(ADMIN_IDS)
)
async def collect_customer_success_photo(
    message: Message, state: FSMContext
):
    chat_id = message.chat.id
    lock = photo_collection_locks.setdefault(chat_id, asyncio.Lock())
    async with lock:
        if await state.get_state() != CustomerSuccessPost.photos.state:
            return
        data = await state.get_data()
        photos = data.get("success_story_photos", [])
        if len(photos) >= 5:
            await message.answer(
                "ℹ️ Энг кўпи билан 5 та расм юбориш мумкин. "
                "Якунлаш учун /done босинг."
            )
            return
        photos.append(message.photo[-1].file_id)
        await state.update_data(success_story_photos=photos)
        count = len(photos)
    await message.answer(
        f"✅ Расм қабул қилинди ({count}/5). "
        "Якунлаш учун /done юборинг."
    )


@dp.message(
    CustomerSuccessPost.details,
    Command("skip"),
    F.from_user.id.in_(ADMIN_IDS)
)
async def skip_customer_success_details(
    message: Message, state: FSMContext
):
    await finish_customer_success_post(message, state, "")


@dp.message(
    CustomerSuccessPost.details,
    F.text,
    F.from_user.id.in_(ADMIN_IDS)
)
async def receive_customer_success_details(
    message: Message, state: FSMContext
):
    details = message.text.strip()
    if len(details) > 500:
        await message.answer(
            "ℹ️ Қўшимча маълумот 500 белгидан ошмасин. "
            "Қисқартириб қайта юборинг ёки /skip босинг."
        )
        return
    await finish_customer_success_post(message, state, details)


@dp.message(SellerPayment.receipt, F.photo)
async def receive_payment_receipt_photo(
    message: Message, state: FSMContext
):
    data = await state.get_data()
    if not data.get("payment_required"):
        await state.clear()
        await message.answer("❌ Тўлов маълумоти топилмади. Қайта бошланг.")
        return
    await save_and_submit_car(message, state, data, message)


@dp.message(SellerPayment.receipt, F.document)
async def receive_payment_receipt_document(
    message: Message, state: FSMContext
):
    data = await state.get_data()
    if not data.get("payment_required"):
        await state.clear()
        await message.answer("❌ Тўлов маълумоти топилмади. Қайта бошланг.")
        return
    await save_and_submit_car(message, state, data, message)


@dp.message(SellerPayment.receipt)
async def require_payment_receipt(message: Message):
    await message.answer(
        "❗ Тўлов чекининг расми ёки ҳужжатини юборинг. "
        "Чексиз эълон қабул қилинмайди."
    )


@dp.message(F.text == "📋 Менинг эълонларим")
async def show_seller_listings(message: Message, state: FSMContext):
    await state.clear()
    cars = get_seller_cars(message.from_user.id)
    if not cars:
        await message.answer(
            "📋 Сиз ҳали машина эълони юбормадингиз.",
            reply_markup=main_menu(is_admin(message.from_user.id))
        )
        return

    await message.answer(f"📋 Сизнинг эълонларингиз: {len(cars)} та.")
    status_labels = {
        "pending": "⏳ Администратор кўриб чиқяпти",
        "published": "✅ Каналларга жойланган",
        "rejected": "❌ Рад этилган",
        "draft": "📝 Каналларга тарқатилмаган",
        "instagram_pending": "📸 Instagram’да жойлаш кутиляпти"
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
    if is_admin(callback.from_user.id):
        await callback.answer(
            "Сиз администраторсиз; бу тугма харидорлар учун.",
            show_alert=True
        )
        return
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
        f"✉️ {car['brand']} бўйича администраторга хабарингизни ёзинг.",
        reply_markup=contact_prompt_keyboard()
    )
    await callback.answer()


@dp.message(F.text == "📞 Администраторга ёзиш")
async def contact_admin_general(message: Message, state: FSMContext):
    if is_admin(message.from_user.id):
        await open_admin_panel(message, state)
        return
    await state.clear()
    await state.update_data(car_id=None)
    await state.set_state(ContactForm.message)
    await message.answer(
        "✉️ Администраторга юбормоқчи бўлган хабарингизни ёзинг.\n"
        "Масалан: Салом, машина ҳақида маълумот керак.",
        reply_markup=contact_prompt_keyboard()
    )


@dp.message(ContactForm.message, F.text == "↩️ Орқага қайтиш")
async def leave_contact_form(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "↩️ Асосий менюга қайтдингиз.",
        reply_markup=main_menu(is_admin(message.from_user.id))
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
        reply_message_ids = []
        delivery_failures = []
        for admin_id in ADMIN_IDS:
            try:
                if text_notification is not None and len(text_notification) <= 4096:
                    admin_message = await bot.send_message(
                        admin_id, text_notification
                    )
                    admin_reply_ids = [admin_message.message_id]
                elif (
                    caption_notification is not None
                    and len(caption_notification) <= 1024
                ):
                    copied = await bot.copy_message(
                        chat_id=admin_id,
                        from_chat_id=message.chat.id,
                        message_id=message.message_id,
                        caption=caption_notification
                    )
                    admin_reply_ids = [copied.message_id]
                else:
                    copied = await bot.copy_message(
                        chat_id=admin_id,
                        from_chat_id=message.chat.id,
                        message_id=message.message_id
                    )
                    admin_header = await bot.send_message(
                        admin_id,
                        f"{header}\n📨 Харидор хабари ID: {copied.message_id}\n"
                        "👇 Харидорга жавоб бериш учун ушбу хабарга ёки "
                        "ундан юқоридаги кўчирилган хабарга Reply қилинг."
                    )
                    admin_reply_ids = [
                        copied.message_id, admin_header.message_id
                    ]
                for reply_message_id in admin_reply_ids:
                    save_admin_reply_link(
                        reply_message_id, user.id, admin_id
                    )
                reply_message_ids.extend(admin_reply_ids)
            except Exception as error:
                delivery_failures.append((admin_id, error))
                print(
                    f"BUYER ADMIN DELIVERY ERROR: admin_id={admin_id}, "
                    f"user_id={user.id}: {type(error).__name__}: {error}"
                )
        save_buyer_conversation(user.id, message)
        if not reply_message_ids:
            raise RuntimeError(
                "Хабар ҳеч бир администраторга етказилмади: "
                + "; ".join(
                    f"{admin_id}: {error}"
                    for admin_id, error in delivery_failures
                )
            )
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
            reply_markup=main_menu(is_admin(message.from_user.id))
        )
        if delivery_failures:
            await message.answer(
                "⚠️ Айрим администраторларга хабар етказилмади."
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
    if not is_admin(callback.from_user.id):
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await show_admin_buyers(callback.message, state)
    await callback.answer()


async def show_admin_buyers(message: Message, state: FSMContext):
    await state.clear()

    buyers = get_buyer_conversations()
    inquiries = get_recent_buyer_inquiries()
    if not buyers and not inquiries:
        await message.answer(
            "Ҳали харидорлардан мурожаат келмаган.",
            reply_markup=admin_back_keyboard()
        )
        return

    if buyers:
        await message.answer(
            "📩 Фойдаланувчиларнинг сўнгги хабарлари "
            "(янгиси юқорида):"
        )
        for buyer in buyers:
            last_message = buyer["last_message"] or "Хабар матни сақланмаган."
            text = (
                f"🆔 Telegram ID: {buyer['user_id']}\n"
                f"🕒 {buyer['last_message_at'] or 'Вақт номаълум'}\n"
                f"💬 {last_message[:700]}"
            )
            await message.answer(
                text,
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(
                        text=f"🆔 {buyer['user_id']} билан ёзишиш",
                        callback_data=f"admin:chat:{buyer['user_id']}"
                    )
                ]])
            )

    if inquiries:
        await message.answer("📩 Сўнгги машина бўйича мурожаатлар:")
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
            await message.answer(text, reply_markup=keyboard)

    await message.answer(
        "Мурожаатлар панели:",
        reply_markup=admin_back_keyboard()
    )


@dp.callback_query(F.data.startswith("admin:chat:"))
async def admin_select_buyer(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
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
        "Суҳбатни тугатиш учун /cancel юборинг.",
        reply_markup=admin_back_keyboard()
    )
    await callback.answer()


@dp.message(AdminChat.message, F.from_user.id.in_(ADMIN_IDS))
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
        save_admin_reply_link(
            message.message_id, user_id, message.from_user.id
        )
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
@dp.message(F.from_user.id.in_(ADMIN_IDS), F.reply_to_message)
async def admin_reply_to_buyer(message: Message):
    user_id = get_admin_reply_user(
        message.reply_to_message.message_id, message.from_user.id
    )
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
        keyboard = (
            admin_back_keyboard()
            if is_admin(message.from_user.id)
            else contact_keyboard(car["id"])
        )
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
    if is_admin(message.from_user.id):
        await send_admin_catalog(message)
        return

    cars = get_public_cars()
    if not cars:
        await message.answer("Ҳозирча эълон қилинган машиналар йўқ.")
        return

    await message.answer(f"📢 Эълон қилинган машиналар: {len(cars)} та.")
    for car in cars:
        photos = json.loads(car["photos"] or "[]")
        text = format_car(car)
        keyboard = contact_keyboard(car["id"])
        if photos:
            await bot.send_photo(
                message.chat.id, photos[0],
                caption=text, reply_markup=keyboard
            )
        else:
            await message.answer(text, reply_markup=keyboard)


async def send_admin_catalog(message: Message):
    cars = [
        car for car in get_all_cars(100)
        if car["status"] in {
            "published", "pending", "draft", "instagram_pending"
        }
    ]
    if not cars:
        await message.answer(
            "Ҳозирча гуруҳга жойланган ёки кўриб чиқиш керак бўлган "
            "машина эълонлари йўқ.",
            reply_markup=admin_back_keyboard()
        )
        return

    await message.answer(
        f"🚘 Машина эълонлари: {len(cars)} та "
        "(гуруҳга жойланган ва фойдаланувчилар юборган)."
    )
    status_labels = {
        "published": "✅ Гуруҳ/каналларга жойланган",
        "pending": "📥 Фойдаланувчи юборган — тасдиқ кутяпти",
        "draft": "📝 Каналга тарқатиш кутяпти",
        "instagram_pending": "📸 Instagram’га жойлаш кутяпти"
    }
    for car in cars:
        text = (
            f"📌 Ҳолати: {status_labels[car['status']]}\n"
            f"{format_car(car)}"
        )
        if car["seller_user_id"]:
            text += f"\n👤 Сотувчи ID: {car['seller_user_id']}"
        if car["status"] == "pending":
            keyboard = seller_review_keyboard(car["id"])
        elif car["status"] == "draft":
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(
                    text="📣 Каналларга тарқатиш",
                    callback_data=f"admin:broadcast:open:{car['id']}"
                )],
                *admin_back_keyboard().inline_keyboard
            ])
        elif (
            car["status"] == "instagram_pending"
            and car["instagram_status"] == "awaiting_manual"
        ):
            keyboard = instagram_manual_keyboard(car["id"])
        else:
            keyboard = admin_back_keyboard()
        photos = json.loads(car["photos"] or "[]")
        if photos:
            await bot.send_photo(
                message.chat.id,
                photos[0],
                caption=text,
                reply_markup=keyboard
            )
        else:
            await message.answer(text, reply_markup=keyboard)


@dp.callback_query(F.data == "admin:catalog")
async def admin_catalog(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    await send_admin_catalog(callback.message)
    await callback.answer()


@dp.callback_query(F.data.startswith("seller:approve:"))
async def approve_seller_listing(
    callback: CallbackQuery, state: FSMContext
):
    if not is_admin(callback.from_user.id):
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

    if car["payment_amount"] > 0:
        if not car["payment_receipt_file_id"]:
            await callback.answer(
                "Тўлов чеки йўқ. Чек келмагунча қабул қилиб бўлмайди.",
                show_alert=True
            )
            return
        update_payment_status(car_id, "approved")

    if car["promotion_total"] == 0 and car["instagram_total"] > 0:
        update_car_status(car_id, "instagram_pending")
        update_instagram_status(car_id, "awaiting_manual")
        await callback.message.answer(
            f"💳 Эълон №{car_id} тўлови тасдиқланди. Instagram’га қўлда "
            "жойланг, кейин тугмани босинг:",
            reply_markup=instagram_manual_keyboard(car_id)
        )
        await callback.answer("Instagram эълони админга берилди.")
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
        f"тасдиқлайсизми?\n\n{channel_names}"
        + (
            "\n\nInstagram ҳам танланган. Telegram’га жойлангандан кейин "
            "Instagram’ни админ қўлда жойлайди."
            if car["instagram_total"] > 0 else ""
        ),
        reply_markup=seller_broadcast_keyboard(car_id)
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("seller:publish:"))
async def publish_seller_listing(
    callback: CallbackQuery, state: FSMContext
):
    if not is_admin(callback.from_user.id):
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

    channel_ids = [str(channel["channel_id"]) for channel in channels]
    post_total = max(1, car["promotion_total"])
    save_promotion_selection(
        car_id, channel_ids, post_total, count=0, next_at=None
    )
    car = get_car(car_id)
    sent_channels, errors = await publish_car_to_channels(
        car, channels=channels
    )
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
    next_at = (
        (datetime.now() + timedelta(days=PROMOTION_INTERVAL_DAYS)).isoformat(
            timespec="seconds"
        )
        if post_total > 1 else None
    )
    update_promotion_progress(car_id, count=1, next_at=next_at)
    await callback.message.edit_reply_markup(reply_markup=None)
    if car["instagram_total"] > car["instagram_count"]:
        update_instagram_status(car_id, "awaiting_manual")
        await notify_admins(
            f"📸 Эълон №{car_id} ни Instagram’га қўлда жойланг, "
            "кейин тугмани босинг:",
            reply_markup=instagram_manual_keyboard(car_id)
        )
    if car["seller_user_id"]:
        try:
            instagram_note = (
                " Instagram жойлашини администратор қўлда бажаради."
                if car["instagram_total"] > 0 else ""
            )
            await bot.send_message(
                car["seller_user_id"],
                f"✅ Эълонингиз администратор томонидан тасдиқланди ва "
                f"{len(channels)} та каналга жойланди."
                f"{instagram_note} Эълон рақами: {car_id}"
            )
        except Exception as error:
            await callback.message.answer(
                f"Эълон каналларга чиқди, аммо сотувчига хабар етказилмади: "
                f"{error}"
            )
    await callback.answer("Эълон каналларга жойланди.")


@dp.callback_query(F.data.startswith("admin:promotion:"))
async def admin_review_promotion(
    callback: CallbackQuery, state: FSMContext
):
    if not is_admin(callback.from_user.id):
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    parts = callback.data.split(":")
    if len(parts) != 4 or parts[2] not in {"send", "skip"}:
        await callback.answer("Реклама амали нотўғри.", show_alert=True)
        return
    try:
        car_id = int(parts[3])
    except ValueError:
        await callback.answer("Эълон рақами нотўғри.", show_alert=True)
        return

    await state.clear()
    car = get_car(car_id)
    if (
        not car
        or car["status"] != "published"
        or not car["promotion_pending"]
    ):
        await callback.answer(
            "Бу реклама навбати аллақачон якунланган ёки топилмади.",
            show_alert=True
        )
        return

    if parts[2] == "skip":
        if not skip_pending_promotion(car_id):
            await callback.answer(
                "Реклама юбориляпти ёки навбат ўзгарган.",
                show_alert=True
            )
            return
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer(
            f"⏭ Эълон №{car_id} нинг шу сафарги жойланиши ўтказиб юборилди. "
            "Қолган навбат белгиланган муддатда яна админ тасдиғига келади."
        )
        await callback.answer("Бу сафар жойланмайди.")
        return

    if not claim_promotion_send(car_id):
        await callback.answer(
            "Реклама бошқа администратор томонидан ишланяпти.",
            show_alert=True
        )
        return

    await callback.answer("Реклама каналларга юбориляпти...")
    try:
        car = get_car(car_id)
        channel_ids = {
            str(channel_id)
            for channel_id in json.loads(
                car["promotion_channel_ids"] or "[]"
            )
        }
        channels = [
            channel for channel in get_channels()
            if str(channel["channel_id"]) in channel_ids
        ]
        if not channels:
            release_promotion_send(car_id)
            await callback.message.answer(
                f"❌ Эълон №{car_id} учун уланган канал топилмади. "
                "Канални улаб, навбатни админ панелидан қайта текширинг."
            )
            return

        occurrence = (
            car["promotion_count"] + car["promotion_skipped"] + 1
        )
        sent_channels, errors = await publish_car_to_channels(
            car, channels=channels, occurrence=occurrence
        )
        if errors:
            release_promotion_send(car_id)
            await callback.message.answer(
                f"⚠️ Эълон №{car_id} ҳозирча "
                f"{len(sent_channels)}/{len(channels)} та каналга жойланди. "
                "Навбат админ тасдиғи учун очиқ қолди:\n"
                + "\n".join(f"• {title}: {error}" for title, error in errors)
            )
            return

        count = car["promotion_count"] + 1
        next_at = (
            (datetime.now() + timedelta(days=PROMOTION_INTERVAL_DAYS)).isoformat(
                timespec="seconds"
            )
            if count + car["promotion_skipped"] < car["promotion_total"]
            else None
        )
        if not complete_promotion_send(car_id, count, next_at):
            raise RuntimeError(
                f"Эълон №{car_id} учун реклама навбати ҳолатини якунлаб бўлмади."
            )
        await callback.message.edit_reply_markup(reply_markup=None)
        if car["seller_user_id"]:
            try:
                seller_notice = (
                    f"✅ Эълонингиз Telegram каналларга жойланди. "
                    f"Жами жойлангани: {count} марта."
                )
                if car["promotion_skipped"]:
                    seller_notice += (
                        f" Администратор {car['promotion_skipped']} "
                        "та навбатни ўтказиб юборган."
                    )
                await bot.send_message(
                    car["seller_user_id"], seller_notice
                )
            except Exception as error:
                print(
                    f"PROMOTION SELLER NOTICE ERROR: "
                    f"car_id={car_id}: {error}"
                )
        await callback.message.answer(
            f"✅ Эълон №{car_id} {len(channels)} та каналга жойланди."
        )
    except Exception:
        release_promotion_send(car_id)
        raise


@dp.callback_query(F.data.startswith("seller:cancelpublish:"))
async def cancel_seller_broadcast(
    callback: CallbackQuery, state: FSMContext
):
    if not is_admin(callback.from_user.id):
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
    if not is_admin(callback.from_user.id):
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
    if car["payment_amount"] > 0:
        update_payment_status(car_id, "rejected")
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


@dp.callback_query(F.data.startswith("seller:instagram:done:"))
async def confirm_instagram_publication(
    callback: CallbackQuery, state: FSMContext
):
    if not is_admin(callback.from_user.id):
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    try:
        car_id = int(callback.data.rsplit(":", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Эълон рақами нотўғри.", show_alert=True)
        return

    car = get_car(car_id)
    if (
        not car
        or car["instagram_status"] != "awaiting_manual"
        or car["instagram_count"] >= car["instagram_total"]
    ):
        await callback.answer(
            "Ҳозир Instagram’да жойлаш керак бўлган эълон йўқ.",
            show_alert=True
        )
        return

    count = car["instagram_count"] + 1
    next_at = (
        (datetime.now() + timedelta(days=INSTAGRAM_PROMOTION_INTERVAL_DAYS)).isoformat(
            timespec="seconds"
        )
        if count < car["instagram_total"] else None
    )
    next_status = "scheduled" if next_at else "published"
    update_instagram_progress(car_id, count, next_at, next_status)
    await callback.message.edit_reply_markup(reply_markup=None)

    if next_at:
        await callback.message.answer(
            f"✅ Instagram нашри {count}/{car['instagram_total']} деб белгилади. "
            f"Кейинги нашр {INSTAGRAM_PROMOTION_INTERVAL_DAYS} кундан кейин админга "
            "эслатилади."
        )
    else:
        if car["promotion_total"] == 0:
            update_car_status(car_id, "published")
        if car["seller_user_id"]:
            await bot.send_message(
                car["seller_user_id"],
                f"✅ Instagram’даги барча нашрлар бажарилди. "
                f"Эълон рақами: {car_id}"
            )
        await callback.message.answer(
            f"✅ Instagram нашрлари якунланди: {count}/{car['instagram_total']}."
        )
    await callback.answer()


# ================= АДМИН: ЭЪЛОНЛАР РЎЙХАТИ =================
@dp.callback_query(F.data == "admin:editlist")
async def admin_edit_list(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    cars = get_all_cars(20)
    if not cars:
        await callback.message.answer(
            "Ҳозирча эълонлар йўқ.",
            reply_markup=admin_back_keyboard()
        )
    for car in cars:
        status = {
            "pending": "кўриб чиқилмоқда",
            "published": "эълон қилинган",
            "rejected": "рад этилган",
            "instagram_pending": "Instagram’да жойлаш кутиляпти",
            "draft": "каналларга тарқатилмаган"
        }.get(car["status"], car["status"])
        buttons = [[InlineKeyboardButton(
            text="Таҳрирлаш",
            callback_data=f"edit:{car['id']}"
        )]]
        if car["status"] == "draft":
            buttons.append([InlineKeyboardButton(
                text="📣 Каналларга тарқатиш",
                callback_data=f"admin:broadcast:open:{car['id']}"
            )])
        buttons.extend(admin_back_keyboard().inline_keyboard)
        await callback.message.answer(
            f"✏️ Эълон №{car['id']} — {car['brand']} | "
            f"{car['year']} | {car['price']}\nҲолати: {status}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
        )
    await callback.answer()


@dp.callback_query(F.data.startswith("edit:"))
async def choose_edit_field(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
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
        ("phone", "Телефон"), ("location", "Манзил"),
        ("additional_info", "Қўшимча маълумот")
    ]
    buttons = [
        [InlineKeyboardButton(
            text=label, callback_data=f"editfield:{car_id}:{field}"
        )]
        for field, label in fields
    ]
    await callback.message.answer(
        f"Эълон №{car_id}. Қайси маълумотни ўзгартирасиз?",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=buttons + admin_back_keyboard().inline_keyboard
        )
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("editfield:"))
async def edit_field_prompt(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    _, car_id, field = callback.data.split(":")
    await state.clear()
    await state.update_data(edit_car_id=int(car_id), edit_field=field)
    await state.set_state(EditForm.value)
    await callback.message.answer(
        "Янги қийматни ёзинг:",
        reply_markup=admin_back_keyboard()
    )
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
        if car["promotion_total"] == 0:
            await message.answer(
                f"✅ Эълон №{car_id} маълумоти янгиланди. Instagram’даги "
                "мавжуд постни администратор қўлда янгилаши керак."
            )
            await state.clear()
            return

        removal_errors = await delete_car_posts_from_channels(car_id)
        try:
            selected_ids = set(
                json.loads(car["promotion_channel_ids"] or "[]")
            )
        except json.JSONDecodeError:
            selected_ids = set()
        all_channels = get_channels()
        channels = (
            [
                channel for channel in all_channels
                if str(channel["channel_id"]) in selected_ids
            ]
            if selected_ids else all_channels
        )
        sent_channels, publish_errors = await publish_car_to_channels(
            car, channels=channels
        )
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
        if not publish_errors and channels:
            next_at = (
                (datetime.now() + timedelta(days=PROMOTION_INTERVAL_DAYS)).isoformat(
                    timespec="seconds"
                )
                if car["promotion_total"] > 1 else None
            )
            update_promotion_progress(car_id, 1, next_at)
            if car["instagram_total"] > 0:
                update_instagram_status(car_id, "awaiting_manual")
                await notify_admins(
                    f"📸 Эълон №{car_id} маълумоти янгиланди. "
                    "Instagram’даги постни ҳам қўлда янгиланг:",
                    reply_markup=instagram_manual_keyboard(car_id)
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
    if not is_admin(callback.from_user.id):
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await state.clear()
    cars = get_all_cars(20)
    if not cars:
        await callback.message.answer(
            "Ўчириш учун эълон йўқ.",
            reply_markup=admin_back_keyboard()
        )
    for car in cars:
        status = {
            "pending": "кўриб чиқилмоқда",
            "published": "эълон қилинган",
            "rejected": "рад этилган",
            "draft": "каналларга тарқатилмаган",
            "instagram_pending": "Instagram’да жойлаш кутиляпти"
        }.get(car["status"], car["status"])
        await callback.message.answer(
            f"🗑 Эълон №{car['id']} — {car['brand']} | "
            f"{car['year']} | {car['price']}\nҲолати: {status}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(
                    text="❌ Ўчириш",
                    callback_data=f"delete:{car['id']}"
                )],
                *admin_back_keyboard().inline_keyboard
            ])
        )
    await callback.answer()


@dp.callback_query(F.data.startswith("delete:"))
async def delete_car(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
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
    if not is_admin(callback.from_user.id):
        await callback.answer("Рухсат йўқ.", show_alert=True)
        return
    await show_admin_stats(callback.message, state)
    await callback.answer()


async def show_admin_stats(message: Message, state: FSMContext):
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
        drafts = conn.execute(
            "SELECT COUNT(*) FROM cars WHERE status = 'draft'"
        ).fetchone()[0]
        instagram_pending = conn.execute(
            "SELECT COUNT(*) FROM cars WHERE status = 'instagram_pending'"
        ).fetchone()[0]
        today = datetime.now().strftime("%Y-%m-%d")
        today_count = conn.execute(
            "SELECT COUNT(*) FROM cars "
            "WHERE status = 'published' AND created_at LIKE ?",
            (today + "%",)
        ).fetchone()[0]

    await message.answer(
        "📊 AVTOON СТАТИСТИКАСИ\n\n"
        f"🚘 Жами эълонлар: {total}\n"
        f"📥 Кўриб чиқиш керак: {pending}\n"
        f"❌ Рад этилган: {rejected}\n"
        f"📝 Тарқатилмаган: {drafts}\n"
        f"📸 Instagram нашри кутиляпти: {instagram_pending}\n"
        f"📅 Бугун қўшилган: {today_count}",
        reply_markup=admin_back_keyboard()
    )


@dp.message(
    StateFilter(None), F.chat.type == "private", ~F.from_user.id.in_(ADMIN_IDS)
)
async def continue_buyer_conversation(message: Message):
    user = message.from_user
    if user is not None and has_buyer_conversation(user.id):
        await forward_buyer_message(message, user)


async def promotion_scheduler():
    while True:
        for due_car in get_due_promotions():
            try:
                if not queue_due_promotion(due_car["id"]):
                    continue
                car = get_car(due_car["id"])
                occurrence = (
                    car["promotion_count"] + car["promotion_skipped"] + 1
                )
                await notify_admins(
                    f"⏰ Эълон №{car['id']} {occurrence}/"
                    f"{car['promotion_total']}-жойлаш навбатига келди. "
                    "Юбориш ёки шу сафар ўтказиб юборишни танланг.\n\n"
                    f"{format_car(car)}",
                    reply_markup=promotion_review_keyboard(car["id"])
                )
            except Exception as error:
                print(
                    f"PROMOTION SCHEDULER ERROR: car_id={due_car['id']}: "
                    f"{type(error).__name__}: {error}"
                )

        for car in get_due_instagram_promotions():
            try:
                await notify_admins(
                    f"📸 Эълон №{car['id']} ни Instagram’да "
                    f"{car['instagram_count'] + 1}/"
                    f"{car['instagram_total']}-нашр қилинг:",
                    reply_markup=instagram_manual_keyboard(car["id"])
                )
                update_instagram_progress(
                    car["id"], car["instagram_count"], None,
                    "awaiting_manual"
                )
            except Exception as error:
                print(
                    f"INSTAGRAM REMINDER ERROR: car_id={car['id']}: "
                    f"{type(error).__name__}: {error}"
                )
        await asyncio.sleep(60)


# ================= ИШГА ТУШИРИШ =================
async def main():
    init_db()
    print("AVTOON UZ BOT ISHLADI!")
    scheduler_task = asyncio.create_task(promotion_scheduler())
    try:
        await dp.start_polling(bot)
    finally:
        scheduler_task.cancel()
        try:
            await scheduler_task
        except asyncio.CancelledError:
            pass


if __name__ == "__main__":
    asyncio.run(main())
