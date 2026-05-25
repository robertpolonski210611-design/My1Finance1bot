import os
import sqlite3
import logging
from datetime import datetime, timedelta
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes

logging.basicConfig(level=logging.INFO)

TOKEN = os.environ.get("BOT_TOKEN")
DB_PATH = "finance.db"


# ─── База данных ───────────────────────────────────────────────

def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id   INTEGER NOT NULL,
            type      TEXT NOT NULL,   -- 'expense' или 'income'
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


# ─── Хелперы ───────────────────────────────────────────────────

def parse_amount(text):
    """Конвертирует '35к', '1.5m', '500' → число"""
    text = text.lower().replace(",", ".")
    if text.endswith("к") or text.endswith("k"):
        return float(text[:-1]) * 1000
    if text.endswith("m") or text.endswith("м"):
        return float(text[:-1]) * 1_000_000
    return float(text)


def format_amount(amount):
    if amount >= 1_000_000:
        return f"{amount/1_000_000:.1f}М"
    if amount >= 1000:
        return f"{amount/1000:.0f}к" if amount % 1000 == 0 else f"{amount:,.0f}"
    return f"{amount:,.0f}"


def build_summary(rows, title):
    if not rows:
        return f"📭 {title}\n\nЗаписей нет."

    income = sum(r[3] for r in rows if r[1] == "income")
    expense = sum(r[3] for r in rows if r[1] == "expense")
    balance = income - expense

    lines = [f"📊 *{title}*\n"]

    if income:
        lines.append(f"💰 Доходы: *{format_amount(income)}*")
    if expense:
        lines.append(f"💸 Расходы: *{format_amount(expense)}*")

    sign = "+" if balance >= 0 else ""
    lines.append(f"📈 Баланс: *{sign}{format_amount(balance)}*")

    lines.append("\n─────────────────")

    # Последние 10 записей
    for r in rows[:10]:
        tx_id, type_, cat, amt, note, created = r
        date = created[:10]
        icon = "💰" if type_ == "income" else "💸"
        note_str = f" ({note})" if note else ""
        lines.append(f"`#{tx_id}` {icon} {cat}{note_str} — *{format_amount(amt)}* [{date}]")

    if len(rows) > 10:
        lines.append(f"\n_...и ещё {len(rows)-10} записей_")

    return "\n".join(lines)


# ─── Команды ───────────────────────────────────────────────────

async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = (
        "👋 *Привет! Я твой финансовый помощник.*\n\n"
        "Записывай доходы и расходы прямо в чат:\n\n"
        "💸 `/расход кофе 350` — добавить расход\n"
        "💰 `/доход зарплата 150к` — добавить доход\n"
        "📅 `/неделя` — расходы за 7 дней\n"
        "📆 `/месяц` — расходы за 30 дней\n"
        "📊 `/статистика` — всё за всё время\n"
        "🗑️ `/удалить 5` — удалить запись #5\n\n"
        "Суммы можно писать как `35к`, `1.5m`, `500`"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


async def expense(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    args = ctx.args
    if len(args) < 2:
        await update.message.reply_text("❌ Использование: `/расход кофе 350`", parse_mode="Markdown")
        return
    try:
        amount = parse_amount(args[-1])
        category = " ".join(args[:-1])
        note = ""
    except ValueError:
        await update.message.reply_text("❌ Не могу распознать сумму. Пример: `/расход кофе 350`", parse_mode="Markdown")
        return

    add_transaction(update.effective_user.id, "expense", category, amount, note)
    await update.message.reply_text(
        f"✅ Записано: *{category}* — *{format_amount(amount)}*", parse_mode="Markdown"
    )


async def income(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    args = ctx.args
    if len(args) < 2:
        await update.message.reply_text("❌ Использование: `/доход зарплата 150к`", parse_mode="Markdown")
        return
    try:
        amount = parse_amount(args[-1])
        category = " ".join(args[:-1])
    except ValueError:
        await update.message.reply_text("❌ Не могу распознать сумму. Пример: `/доход зарплата 150к`", parse_mode="Markdown")
        return

    add_transaction(update.effective_user.id, "income", category, amount)
    await update.message.reply_text(
        f"✅ Записано: *{category}* — *{format_amount(amount)}*", parse_mode="Markdown"
    )


async def week(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    rows = get_transactions(update.effective_user.id, days=7)
    await update.message.reply_text(build_summary(rows, "За последние 7 дней"), parse_mode="Markdown")


async def month(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    rows = get_transactions(update.effective_user.id, days=30)
    await update.message.reply_text(build_summary(rows, "За последние 30 дней"), parse_mode="Markdown")


async def stats(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    rows = get_transactions(update.effective_user.id)
    await update.message.reply_text(build_summary(rows, "Вся история"), parse_mode="Markdown")


async def delete(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.args:
        await update.message.reply_text("❌ Использование: `/удалить 5`", parse_mode="Markdown")
        return
    try:
        tx_id = int(ctx.args[0])
    except ValueError:
        await update.message.reply_text("❌ Укажи номер записи, например `/удалить 5`", parse_mode="Markdown")
        return

    if delete_transaction(update.effective_user.id, tx_id):
        await update.message.reply_text(f"🗑️ Запись #{tx_id} удалена.")
    else:
        await update.message.reply_text(f"❌ Запись #{tx_id} не найдена.")


# ─── Запуск ────────────────────────────────────────────────────

def main():
    init_db()
    app = ApplicationBuilder().token(TOKEN).build()

    app.add_handler(CommandHandler("start",       start))
    app.add_handler(CommandHandler("расход",      expense))
    app.add_handler(CommandHandler("доход",       income))
    app.add_handler(CommandHandler("неделя",      week))
    app.add_handler(CommandHandler("месяц",       month))
    app.add_handler(CommandHandler("статистика",  stats))
    app.add_handler(CommandHandler("удалить",     delete))

    print("Бот запущен!")
    app.run_polling()


if __name__ == "__main__":
    main()
