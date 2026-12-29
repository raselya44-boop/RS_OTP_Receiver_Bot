
import os
import re
import html
import asyncio
import sqlite3
import secrets
import logging

import httpx
from fastapi import FastAPI, Request, HTTPException
from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    CopyTextButton,
)
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes,
)

# ================ CONFIG ================

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "8991164325"))
ARCHIVE_ID = int(os.getenv(
    "ADMIN_ARCHIVE_CHAT_ID", "-1005732576254"
))

DB = os.getenv("DB_PATH", "bot.db")
BASE_URL = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")
API_KEY = os.getenv("PROVIDER_API_KEY", "")

API_BASE = (
    "https://api.2oo9.cloud/MXS47FLFX0U/tness/@public/api"
)

LIVE_URL = API_BASE + "/liveaccess"
GETNUM_URL = API_BASE + "/getnum"
OTP_URL = API_BASE + "/success-otp"

if not TOKEN:
    raise RuntimeError("BOT_TOKEN missing")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("RS_OTP")

bot = Application.builder().token(TOKEN).build()
api = FastAPI()

poll_task = None


# ================ DATABASE ================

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
        )
        """)

        c.execute("""
        CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY,
            n1 INTEGER,
            n2 INTEGER
        )
        """)

        c.execute("""
        CREATE TABLE IF NOT EXISTS seen_otps(
            otp_id TEXT PRIMARY KEY
        )
        """)


def clean_number(value):
    return re.sub(r"\D", "", str(value or ""))


# ================ PROVIDER API ================

async def provider_get(url):
    if not API_KEY:
        raise RuntimeError("PROVIDER_API_KEY missing")

    async with httpx.AsyncClient(timeout=25) as client:
        response = await client.get(
            url,
            headers={"mauthapi": API_KEY}
        )
        response.raise_for_status()
        return response.json()


async def provider_post(url, payload):
    if not API_KEY:
        raise RuntimeError("PROVIDER_API_KEY missing")

    async with httpx.AsyncClient(timeout=25) as client:
        response = await client.post(
            url,
            headers={"mauthapi": API_KEY},
            json=payload
        )
        response.raise_for_status()
        return response.json()


async def get_ranges():
    result = await provider_get(LIVE_URL)

    if result.get("meta", {}).get("status") != "ok":
        raise RuntimeError(result.get("message", "Live Range error"))

    return result.get("data", {}).get("services", [])


async def get_number(rid):
    result = await provider_post(
        GETNUM_URL,
        {"rid": rid}
    )

    if result.get("meta", {}).get("status") != "ok":
        raise RuntimeError(result.get("message", "Number unavailable"))

    return result.get("data", {})


# ================ NUMBER MANAGEMENT ================

def add_provider_number(data):
    phone = data.get("full_number")

    if not phone:
        raise ValueError("Provider did not return full_number")

    country = data.get("country", "Unknown")

    with connect() as c:
        c.execute("""
        INSERT OR IGNORE INTO numbers(country,flag,phone)
        VALUES(?,?,?)
        """, (country, "🌐", phone))


def get_pair(uid, change=False):
    with connect() as c:
        old = c.execute(
            "SELECT n1,n2 FROM users WHERE user_id=?",
            (uid,)
        ).fetchone()

        if old and not change:
            ids = old
        else:
            available = c.execute("""
                SELECT id FROM numbers
                WHERE id NOT IN (
                    SELECT n1 FROM users
                    WHERE user_id != ? AND n1 IS NOT NULL
                    UNION
                    SELECT n2 FROM users
                    WHERE user_id != ? AND n2 IS NOT NULL
                )
                ORDER BY id
            """, (uid, uid)).fetchall()

            available = [
                row[0] for row in available
                if not old or row[0] not in old
            ]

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
            FROM numbers
            WHERE id IN (?,?)
            ORDER BY id
        """, ids).fetchall()

        return result if len(result) == 2 else None


def show_pair(pair):
    if not pair:
        return "⚠️ দুটি নম্বর এখন উপলব্ধ নেই।"

    a, b = pair

    return (
        "📱 <b>আপনার দুটি নম্বর</b>\n\n"
        f"1. {html.escape(a[1])} "
        f"<b>{html.escape(a[0])}</b>\n"
        f"<code>{html.escape(a[2])}</code>\n\n"
        f"2. {html.escape(b[1])} "
        f"<b>{html.escape(b[0])}</b>\n"
        f"<code>{html.escape(b[2])}</code>"
    )


# ================ USER MENU ================

def user_menu():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "🔄 Change Number",
                callback_data="change"
            )
        ],
        [
            InlineKeyboardButton(
                "ℹ️ Help",
                callback_data="help"
            )
        ]
    ])


async def start(update, context):
    pair = get_pair(update.effective_user.id)

    await update.message.reply_text(
        show_pair(pair),
        parse_mode="HTML",
        reply_markup=user_menu()
    )


async def help_command(update, context):
    await update.message.reply_text(
        "📱 /start - দুটি নম্বর দেখুন\n"
        "🔄 Change Number - নম্বর পরিবর্তন করুন"
    )


# ================ ADMIN RANGE PANEL ================

async def ranges_command(update, context):
    if update.effective_user.id != ADMIN_ID:
        return

    try:
        services = await get_ranges()

        if not services:
            await update.message.reply_text(
                "কোনো Live Range পাওয়া যায়নি।"
            )
            return

        context.user_data["services"] = services

        buttons = []

        for index, service in enumerate(services):
            sid = service.get("sid", "Unknown")

            buttons.append([
                InlineKeyboardButton(
                    f"📡 {sid} ({len(service.get('ranges', []))})",
                    callback_data=f"svc:{index}"
                )
            ])

        await update.message.reply_text(
            "📡 <b>LIVE RANGE PANEL</b>\n"
            "একটি Service নির্বাচন করুন:",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(buttons)
        )

    except Exception as e:
        logger.exception("Range error")
        await update.message.reply_text(
            f"Range Error: {str(e)[:200]}"
        )


async def service_ranges(q, context, index):
    services = context.user_data.get("services", [])

    if index >= len(services):
        await q.edit_message_text(
            "Range তালিকা মেয়াদ শেষ হয়েছে। /ranges দিন।"
        )
        return

    service = services[index]
    ranges = service.get("ranges", [])

    buttons = []

    for range_index, value in enumerate(ranges):
        buttons.append([
            InlineKeyboardButton(
                value,
                callback_data=f"get:{index}:{range_index}"
            )
        ])

    await q.edit_message_text(
        f"📡 Service: {service.get('sid')}\n"
        f"Range নির্বাচন করুন:",
        reply_markup=InlineKeyboardMarkup(buttons)
    )


async def allocate_range(q, context, service_index, range_index):
    services = context.user_data.get("services", [])

    if service_index >= len(services):
        await q.edit_message_text(
            "Range মেয়াদ শেষ। আবার /ranges দিন।"
        )
        return

    service = services[service_index]
    ranges = service.get("ranges", [])

    if range_index >= len(ranges):
        await q.edit_message_text("Range পাওয়া যায়নি।")
        return

    selected = ranges[range_index]

    # Provider documentation:
    # rid = range digits WITHOUT trailing XXX
    rid = selected.removesuffix("XXX")

    if not rid.isdigit():
        await q.edit_message_text("ভুল Range ID।")
        return

    await q.edit_message_text(
        f"⏳ নম্বর নেওয়া হচ্ছে...\n"
        f"Service: {service.get('sid')}\n"
        f"Range: {selected}"
    )

    try:
        data = await get_number(rid)
        add_provider_number(data)

        phone = data.get("full_number", "Unknown")
        country = data.get("country", "Unknown")
        operator = data.get("operator", "Unknown")

        await bot.bot.send_message(
            chat_id=ARCHIVE_ID,
            text=(
                "📥 <b>নতুন নম্বর বরাদ্দ</b>\n\n"
                f"🌍 Country: {html.escape(country)}\n"
                f"📱 Number: <code>{html.escape(phone)}</code>\n"
                f"📡 Service: {html.escape(service.get('sid', ''))}\n"
                f"Operator: {html.escape(operator)}"
            ),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton(
                    "📋 Copy Number",
                    copy_text=CopyTextButton(text=phone)
                )
            ]])
        )

        await q.message.reply_text(
            "✅ নম্বর নেওয়া হয়েছে।\n\n"
            f"🌍 Country: {country}\n"
            f"📱 Number: {phone}\n"
            f"📡 Operator: {operator}"
        )

    except Exception as e:
        logger.exception("Get number error")
        await q.message.reply_text(
            f"❌ Number Error:\n{str(e)[:250]}"
        )


# ================ ADMIN NUMBER LIST ================

async def numbers_command(update, context):
    if update.effective_user.id != ADMIN_ID:
        return

    with connect() as c:
        rows = c.execute("""
            SELECT id,country,phone
            FROM numbers ORDER BY id DESC
        """).fetchall()

    if not rows:
        await update.message.reply_text("কোনো নম্বর নেই।")
        return

    await update.message.reply_text(
        f"📋 মোট নম্বর: {len(rows)}"
    )

    for number_id, country, phone in rows:
        await update.message.reply_text(
            f"ID: {number_id}\n"
            f"🌍 {country}\n"
            f"📱 <code>{html.escape(phone)}</code>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton(
                    "📋 Copy Number",
                    copy_text=CopyTextButton(text=phone)
                )
            ]])
        )


async def addnumber(update, context):
    if update.effective_user.id != ADMIN_ID:
        return

    data = " ".join(context.args).split("|")

    if len(data) != 3:
        await update.message.reply_text(
            "/addnumber Country|Flag|Phone"
        )
        return

    try:
        with connect() as c:
            c.execute(
                "INSERT INTO numbers(country,flag,phone) "
                "VALUES(?,?,?)",
                tuple(x.strip() for x in data)
            )

        await update.message.reply_text("✅ নম্বর যোগ হয়েছে।")

    except sqlite3.IntegrityError:
        await update.message.reply_text("নম্বরটি আগে যোগ করা হয়েছে।")


async def delnumber(update, context):
    if update.effective_user.id != ADMIN_ID:
        return

    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text(
            "ব্যবহার: /delnumber 12"
        )
        return

    number_id = int(context.args[0])

    with connect() as c:
        c.execute("DELETE FROM numbers WHERE id=?", (number_id,))
        c.execute(
            "UPDATE users SET n1=NULL WHERE n1=?",
            (number_id,)
        )
        c.execute(
            "UPDATE users SET n2=NULL WHERE n2=?",
            (number_id,)
        )

    await update.message.reply_text("নম্বর মুছে ফেলা হয়েছে।")


# ================ OTP ARCHIVE ================

def extract_otp(message):
    match = re.search(
        r"(?<!\d)(\d{4,8})(?!\d)",
        str(message or "")
    )
    return match.group(1) if match else ""


def saved_numbers():
    with connect() as c:
        rows = c.execute(
            "SELECT phone FROM numbers"
        ).fetchall()

    return {clean_number(row[0]) for row in rows}


async def poll_otps():
    if not API_KEY:
        logger.warning("OTP polling disabled: API key missing")
        return

    while True:
        try:
            result = await provider_get(OTP_URL)

            if result.get("meta", {}).get("status") != "ok":
                logger.warning("OTP API returned non-ok status")
                await asyncio.sleep(10)
                continue

            otps = result.get("data", {}).get("otps", [])
            owned = saved_numbers()

            for item in otps:
                number = str(item.get("number", ""))
                if clean_number(number) not in owned:
                    continue

                otp_id = str(item.get("otp_id", ""))
                if not otp_id:
                    continue

                with connect() as c:
                    exists = c.execute(
                        "SELECT 1 FROM seen_otps WHERE otp_id=?",
                        (otp_id,)
                    ).fetchone()

                if exists:
                    continue

                message = str(item.get("message", ""))
                otp = extract_otp(message)
                sid = str(item.get("sid", ""))
                sms_time = str(item.get("time", ""))

                text = (
                    "🔐 <b>নতুন SMS / OTP</b>\n\n"
                    f"📱 Number: <code>{html.escape(number)}</code>\n"
                    f"📡 Service: {html.escape(sid)}\n"
                    f"🕒 Time: {html.escape(sms_time)}\n\n"
                    f"🔑 OTP: <code>{html.escape(otp or 'Not detected')}</code>\n\n"
                    f"📩 <b>Full Message</b>\n"
                    f"<pre>{html.escape(message)}</pre>"
                )

                buttons = []

                if otp:
                    buttons.append(
                        InlineKeyboardButton(
                            "📋 Copy OTP",
                            copy_text=CopyTextButton(text=otp)
                        )
                    )

                if len(number) <= 256:
                    buttons.append(
                        InlineKeyboardButton(
                            "📱 Copy Number",
                            copy_text=CopyTextButton(text=number)
                        )
                    )

                if len(message) <= 256:
                    buttons.append(
                        InlineKeyboardButton(
                            "📄 Copy Full Message",
                            copy_text=CopyTextButton(text=message)
                        )
                    )

                await bot.bot.send_message(
                    chat_id=ARCHIVE_ID,
                    text=text,
                    parse_mode="HTML",
                    reply_markup=(
                        InlineKeyboardMarkup([buttons])
                        if buttons else None
                    )
                )

                with connect() as c:
                    c.execute(
                        "INSERT OR IGNORE INTO seen_otps(otp_id) VALUES(?)",
                        (otp_id,)
                    )

        except asyncio.CancelledError:
            raise

        except Exception:
            logger.exception("OTP polling failed")

        await asyncio.sleep(10)


# ================ CALLBACKS ================

async def callbacks(update, context):
    q = update.callback_query
    await q.answer()

    data = q.data

    if data == "change":
        pair = get_pair(q.from_user.id, True)

        await q.edit_message_text(
            show_pair(pair),
            parse_mode="HTML",
            reply_markup=user_menu()
        )
        return

    if data == "help":
        await q.edit_message_text(
            "Change Number চাপলে নম্বর পরিবর্তন হবে।",
            reply_markup=user_menu()
        )
        return

    if q.from_user.id != ADMIN_ID:
        return

    if data.startswith("svc:"):
        index = int(data.split(":")[1])
        await service_ranges(q, context, index)
        return

    if data.startswith("get:"):
        _, si, ri = data.split(":")
        await allocate_range(q, context, int(si), int(ri))
        return


# ================ CHAT ID ================

async def chatid(update, context):
    if update.effective_user.id != ADMIN_ID:
        return

    await update.message.reply_text(
        f"Group Chat ID: {update.effective_chat.id}"
    )


# ================ HANDLERS ================

bot.add_handler(CommandHandler("start", start))
bot.add_handler(CommandHandler("help", help_command))
bot.add_handler(CommandHandler("ranges", ranges_command))
bot.add_handler(CommandHandler("numbers", numbers_command))
bot.add_handler(CommandHandler("addnumber", addnumber))
bot.add_handler(CommandHandler("delnumber", delnumber))
bot.add_handler(CommandHandler("chatid", chatid))
bot.add_handler(CallbackQueryHandler(callbacks))


# ================ FASTAPI ================

@api.on_event("startup")
async def startup():
    global poll_task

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

    poll_task = asyncio.create_task(poll_otps())


@api.on_event("shutdown")
async def shutdown():
    global poll_task

    if poll_task:
        poll_task.cancel()
        try:
            await poll_task
        except asyncio.CancelledError:
            pass

    await bot.stop()
    await bot.shutdown()


@api.get("/")
async def home():
    return {
        "status": "ok",
        "bot": "RS_OTP_Receiver_Bot",
        "version": "3.0"
    }


@api.post("/telegram/webhook")
async def telegram_webhook(request: Request):
    if WEBHOOK_SECRET:
        received = request.headers.get(
            "X-Telegram-Bot-Api-Secret-Token", ""
        )

        if not secrets.compare_digest(
            received, WEBHOOK_SECRET
        ):
            raise HTTPException(status_code=403)

    data = await request.json()
    update = Update.de_json(data, bot.bot)
    await bot.process_update(update)

    return {"ok": True}
