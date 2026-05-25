import os
import sqlite3
import logging
from datetime import datetime, timedelta
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes

logging.basicConfig(level=logging.INFO)

TOKEN = os.environ.get("BOT_TOKEN")
DB_PATH = "finance.db"


def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id   INTEGER NOT NULL,
            type      TEXT NOT NULL,
            category  TEXT NOT NULL,
            amount    REAL NOT NULL,
            note      TEXT,
            created_at TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()


def add_transaction(user_id, type_, category, amount, note=""):
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        "INSERT INTO transactions (user_id, type, category, amount, note, created_at) VALUES (?,?,?,?,?,?)",
        (user_id, type_, category, amount, note, datetime.now().isoformat())
    )
    conn.commit()
    conn.close()


def get_transactions(user_id, days=None):
    conn = sqlite3.connect(DB_PATH)
    if days:
        since = (datetime.now() - timedelta(days=days)).isoformat()
        rows = conn.execute(
            "SELECT id, type, category, amount, note, created_at FROM transactions "
            "WHERE user_id=? AND created_at>=? ORDER BY created_at DESC",
            (user_id, since)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, type, category, amount, note, created_at FROM transactions "
            "WHERE user_id=? ORDER BY created_at DESC",
            (user_id,)
        ).fetchall()
    conn.close()
    return rows


def delete_transaction(user_id, tx_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.execute(
        "DELETE FROM transactions WHERE id=? AND user_id=?", (tx_id, user_id)
    )
    conn.commit()
    conn.close()
    return cur.rowcount > 0


def parse_amount(text):
    text = text.lower().replace(",", ".")
    if text.endswith("k") or text.endswith("к"):
        return float(text[:-1]) * 1000
    if text.endswith("m") or text.endswith("м"):
        return float(text[:-1]) * 1_000_000
    return float(text)


def format_amount(amount):
    if amount >= 1_000_000:
        return f"{amount/1_000_000:.1f}M"
    if amount >= 1000 and amount % 1000 == 0:
        return f"{amount/1000:.0f}k"
    return f"{amount:,.0f}"


def build_summary(rows, title):
    if not rows:
        return f"No records for: {title}"

    income = sum(r[3] for r in rows if r[1] == "income")
    expense = sum(r[3] for r in rows if r[1] == "expense")
    balance = income - expense

    lines = [f"📊 *{title}*\n"]
    if income:
        lines.append(f"💰 Income: *{format_amount(income)}*")
    if expense:
        lines.append(f"💸 Expense: *{format_amount(expense)}*")
    sign = "+" if balance >= 0 else ""
    lines.append(f"📈 Balance: *{sign}{format_amount(balance)}*")
    lines.append("\n─────────────────")

    for r in rows[:10]:
        tx_id, type_, cat, amt, note, created = r
        date = created[:10]
        icon = "💰" if type_ == "income" else "💸"
        note_str = f" ({note})" if note else ""
        lines.append(f"`#{tx_id}` {icon} {cat}{note_str} — *{format_amount(amt)}* [{date}]")

    if len(rows) > 10:
        lines.append(f"\n_...and {len(rows)-10} more_")

    return "\n".join(lines)


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = (
        "👋 *Привет! Я твой финансовый помощник.*\n\n"
        "Команды:\n\n"
        "💸 `/expense coffee 350` — расход\n"
        "💰 `/income salary 150k` — доход\n"
        "📅 `/week` — за 7 дней\n"
        "📆 `/month` — за 30 дней\n"
        "📊 `/stats` — вся история\n"
        "🗑 `/delete 5` — удалить запись #5\n\n"
        "Суммы: `35k`, `1.5m`, `500`"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


async def expense(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    args = ctx.args
    if len(args) < 2:
        await update.message.reply_text("❌ Example: `/expense coffee 350`", parse_mode="Markdown")
        return
    try:
        amount = parse_amount(args[-1])
        category = " ".join(args[:-1])
    except ValueError:
        await update.message.reply_text("❌ Bad amount. Example: `/expense coffee 350`", parse_mode="Markdown")
        return
    add_transaction(update.effective_user.id, "expense", category, amount)
    await update.message.reply_text(f"✅ Записано: *{category}* — *{format_amount(amount)}*", parse_mode="Markdown")


async def income(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    args = ctx.args
    if len(args) < 2:
        await update.message.reply_text("❌ Example: `/income salary 150k`", parse_mode="Markdown")
        return
    try:
        amount = parse_amount(args[-1])
        category = " ".join(args[:-1])
    except ValueError:
        await update.message.reply_text("❌ Bad amount. Example: `/income salary 150k`", parse_mode="Markdown")
        return
    add_transaction(update.effective_user.id, "income", category, amount)
    await update.message.reply_text(f"✅ Записано: *{category}* — *{format_amount(amount)}*", parse_mode="Markdown")


async def week(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    rows = get_transactions(update.effective_user.id, days=7)
    await update.message.reply_text(build_summary(rows, "Last 7 days"), parse_mode="Markdown")


async def month(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    rows = get_transactions(update.effective_user.id, days=30)
    await update.message.reply_text(build_summary(rows, "Last 30 days"), parse_mode="Markdown")


async def stats(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    rows = get_transactions(update.effective_user.id)
    await update.message.reply_text(build_summary(rows, "All time"), parse_mode="Markdown")


async def delete(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.args:
        await update.message.reply_text("❌ Example: `/delete 5`", parse_mode="Markdown")
        return
    try:
        tx_id = int(ctx.args[0])
    except ValueError:
        await update.message.reply_text("❌ Example: `/delete 5`", parse_mode="Markdown")
        return
    if delete_transaction(update.effective_user.id, tx_id):
        await update.message.reply_text(f"🗑 Record #{tx_id} deleted.")
    else:
        await update.message.reply_text(f"❌ Record #{tx_id} not found.")


def main():
    init_db()
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start",   start))
    app.add_handler(CommandHandler("expense", expense))
    app.add_handler(CommandHandler("income",  income))
    app.add_handler(CommandHandler("week",    week))
    app.add_handler(CommandHandler("month",   month))
    app.add_handler(CommandHandler("stats",   stats))
    app.add_handler(CommandHandler("delete",  delete))
    print("Bot started!")
    app.run_polling()


if __name__ == "__main__":
    main()
