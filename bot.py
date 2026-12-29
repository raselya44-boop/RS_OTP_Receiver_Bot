import os
import sqlite3
import secrets
from html import escape

from fastapi import FastAPI, Request, HTTPException
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler,
    CallbackQueryHandler, ContextTypes
)

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "8991164325"))
DB = os.getenv("DB_PATH", "bot.db")
BASE_URL = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")

if not TOKEN:
    raise RuntimeError("BOT_TOKEN is missing")

bot = Application.builder().token(TOKEN).build()
api = FastAPI()


def connect():
    return sqlite3.connect(DB)


def init_db():
    with connect() as c:
        c.execute("""
        CREATE TABLE IF NOT EXISTS numbers(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            country TEXT NOT NULL,
            flag TEXT NOT NULL,
            phone TEXT UNIQUE NOT NULL
        )""")
        c.execute("""
        CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY,
            n1 INTEGER,
            n2 INTEGER
        )""")


def get_pair(uid, change=False):
    with connect() as c:
        old = c.execute(
            "SELECT n1,n2 FROM users WHERE user_id=?", (uid,)
        ).fetchone()

        if old and not change:
            ids = old
        else:
            rows = c.execute(
                "SELECT id FROM numbers ORDER BY id"
            ).fetchall()

            available = [r[0] for r in rows]

            if old:
                available = [x for x in available if x not in old]

            if len(available) < 2:
                return None

            ids = available[:2]

            c.execute("""
                INSERT INTO users(user_id,n1,n2)
                VALUES(?,?,?)
                ON CONFLICT(user_id)
                DO UPDATE SET n1=excluded.n1,n2=excluded.n2
            """, (uid, ids[0], ids[1]))

        result = c.execute("""
            SELECT country,flag,phone
            FROM numbers WHERE id IN (?,?)
            ORDER BY id
        """, ids).fetchall()

        return result if len(result) == 2 else None


def show(pair):
    if not pair:
        return "⚠️ দুটি নতুন নম্বর এখন উপলব্ধ নেই।"

    a, b = pair

    return (
        "📱 <b>আপনার দুটি নম্বর</b>\n\n"
        f"1. {escape(a[1])} <b>{escape(a[0])}</b>\n"
        f"<code>{escape(a[2])}</code>\n\n"
        f"2. {escape(b[1])} <b>{escape(b[0])}</b>\n"
        f"<code>{escape(b[2])}</code>"
    )


def menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(
            "🔄 Change Number", callback_data="change"
        )],
        [InlineKeyboardButton(
            "ℹ️ Help", callback_data="help"
        )]
    ])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    pair = get_pair(update.effective_user.id)
    await update.message.reply_text(
        show(pair), parse_mode="HTML", reply_markup=menu()
    )


async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()

    if q.data == "change":
        pair = get_pair(q.from_user.id, True)
        await q.edit_message_text(
            show(pair), parse_mode="HTML", reply_markup=menu()
        )

    elif q.data == "help":
        await q.edit_message_text(
            "Change Number চাপলে দুটি নম্বর একসঙ্গে পরিবর্তন হবে।",
            reply_markup=menu()
        )


async def addnumber(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    data = " ".join(context.args).split("|")

    if len(data) != 3:
        await update.message.reply_text(
            "ব্যবহার:\n/addnumber Bangladesh|🇧🇩|+8801XXXXXXXXX"
        )
        return

    try:
        with connect() as c:
            c.execute(
                "INSERT INTO numbers(country,flag,phone) VALUES(?,?,?)",
                tuple(x.strip() for x in data)
            )
        await update.message.reply_text("✅ নম্বর যোগ হয়েছে।")

    except sqlite3.IntegrityError:
        await update.message.reply_text("নম্বরটি আগে যোগ করা হয়েছে।")


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "দুটি নম্বর দেখতে /start চাপুন।"
    )


bot.add_handler(CommandHandler("start", start))
bot.add_handler(CommandHandler("help", help_command))
bot.add_handler(CommandHandler("addnumber", addnumber))
bot.add_handler(CallbackQueryHandler(buttons))


@api.on_event("startup")
async def startup():
    init_db()
    await bot.initialize()
    await bot.start()

    if not BASE_URL:
        raise RuntimeError("RENDER_EXTERNAL_URL missing")

    await bot.bot.set_webhook(
        url=f"{BASE_URL}/telegram/webhook",
        secret_token=WEBHOOK_SECRET or None,
        drop_pending_updates=True
    )


@api.on_event("shutdown")
async def shutdown():
    await bot.stop()
    await bot.shutdown()


@api.get("/")
async def home():
    return {"status": "ok", "bot": "RS_OTP_Receiver_Bot"}


@api.post("/telegram/webhook")
async def telegram_webhook(request: Request):
    if WEBHOOK_SECRET:
        received = request.headers.get(
            "X-Telegram-Bot-Api-Secret-Token", ""
        )
        if not secrets.compare_digest(received, WEBHOOK_SECRET):
            raise HTTPException(status_code=403)

    data = await request.json()
    update = Update.de_json(data, bot.bot)
    await bot.process_update(update)

    return {"ok": True}
async def chatid(update, context):
    if update.effective_user.id == ADMIN_ID:
        await update.message.reply_text(
            f"Group Chat ID: {update.effective_chat.id}"
        )

bot.add_handler(CommandHandler("chatid", chatid))
