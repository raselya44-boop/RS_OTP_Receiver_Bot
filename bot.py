import os
import sqlite3
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = 8991164325
DB = "bot.db"

def init_db():
    with sqlite3.connect(DB) as c:
        c.execute("""CREATE TABLE IF NOT EXISTS numbers(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            country TEXT, flag TEXT, phone TEXT UNIQUE
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY,
            n1 INTEGER, n2 INTEGER
        )""")

def get_pair(uid, change=False):
    with sqlite3.connect(DB) as c:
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
            c.execute("""INSERT INTO users VALUES(?,?,?)
                ON CONFLICT(user_id) DO UPDATE SET
                n1=excluded.n1,n2=excluded.n2""",
                (uid, ids[0], ids[1]))

        result = c.execute(
            "SELECT country,flag,phone FROM numbers WHERE id IN (?,?)",
            ids
        ).fetchall()
        return result if len(result) == 2 else None

def show(pair):
    if not pair:
        return "⚠️ বর্তমানে দুটি নতুন নম্বর উপলব্ধ নেই।"

    a, b = pair
    return (
        "📱 *আপনার দুটি নম্বর*\n\n"
        f"1. {a[1]} *{a[0]}*\n`{a[2]}`\n\n"
        f"2. {b[1]} *{b[0]}*\n`{b[2]}`"
    )

def menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔄 Change Number", callback_data="change")],
        [InlineKeyboardButton("ℹ️ Help", callback_data="help")]
    ])

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    pair = get_pair(update.effective_user.id)
    await update.message.reply_text(
        show(pair), parse_mode="Markdown", reply_markup=menu()
    )

async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()

    if q.data == "change":
        pair = get_pair(q.from_user.id, True)
        await q.edit_message_text(
            show(pair), parse_mode="Markdown", reply_markup=menu()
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
            "/addnumber Bangladesh|🇧🇩|+8801XXXXXXXXX"
        )
        return

    try:
        with sqlite3.connect(DB) as c:
            c.execute(
                "INSERT INTO numbers(country,flag,phone) VALUES(?,?,?)",
                tuple(x.strip() for x in data)
            )
        await update.message.reply_text("✅ নম্বর যোগ হয়েছে।")
    except sqlite3.IntegrityError:
        await update.message.reply_text("এই নম্বর আগে যোগ করা হয়েছে।")

async def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN সেট করা নেই")

    init_db()
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("addnumber", addnumber))
    app.add_handler(CallbackQueryHandler(buttons))
    await app.initialize()
    await app.start()
    await app.updater.start_polling()
    await asyncio.Event().wait()

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
