import logging
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton, InputMediaPhoto
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes, ConversationHandler
from datetime import datetime, timedelta
import os
import sqlite3

# --- Константы ---
ADMIN_ID = 1096343848
TOKEN = "8247884576:AAH9toKuJIc8V33vJ4Z304RmlEEGgPrrhaA"

# --- Состояния FSM ---
TEXT, PHOTO = range(2)

# --- Настройка БД ---
conn = sqlite3.connect("homework.db", check_same_thread=False)
c = conn.cursor()
c.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT, role TEXT)")
c.execute("""
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    description TEXT,
    level INTEGER,
    timestamp DATETIME,
    completed INTEGER DEFAULT 0,
    report_text TEXT,
    report_photo TEXT
)
""")
conn.commit()

# --- Логгирование ---
logging.basicConfig(level=logging.INFO)

# --- Старт ---
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    role = 'admin' if user.id == ADMIN_ID else 'child'
    c.execute("INSERT OR IGNORE INTO users (id, name, role) VALUES (?, ?, ?)", (user.id, user.full_name, role))
    conn.commit()

    if role == 'admin':
        buttons = [["\u2795 Добавить задание", "\ud83d\udcca Отчёты"]]
    else:
        buttons = [["\ud83d\udce5 Получить задание", "\ud83d\udcdd Отправить отчёт"], ["\ud83e\udd6e Мои баллы"]]

    reply_markup = ReplyKeyboardMarkup(buttons, resize_keyboard=True)
    await update.message.reply_text(f"Привет, {user.full_name}!", reply_markup=reply_markup)

# --- Добавить задание ---
async def add_task_prompt(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    await update.message.reply_text("Пришли ID пользователя, описание и уровень сложности (1-5) через |.\nПример: 123456789|Убрать игрушки|2")

async def add_task(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    try:
        parts = update.message.text.split("|")
        user_id, description, level = int(parts[0]), parts[1], int(parts[2])
        timestamp = datetime.now()
        c.execute("INSERT INTO tasks (user_id, description, level, timestamp) VALUES (?, ?, ?, ?)",
                  (user_id, description, level, timestamp))
        conn.commit()
        await update.message.reply_text("Задание добавлено.")
        try:
            await context.bot.send_message(user_id, f"\ud83d\udccc Новое задание: {description}\nСложность: {level}\nУ тебя есть 6 часов на выполнение!")
        except:
            await update.message.reply_text("Не удалось отправить задание пользователю.")
    except:
        await update.message.reply_text("Неверный формат. Пример: 123456789|Убрать игрушки|2")

# --- Получить задание ---
async def get_task(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    c.execute("SELECT description, level, timestamp FROM tasks WHERE user_id = ? AND completed = 0", (user_id,))
    row = c.fetchone()
    if not row:
        await update.message.reply_text("\ud83d\udced Заданий пока нет.")
        return
    description, level, timestamp = row
    deadline = datetime.fromisoformat(timestamp) + timedelta(hours=6)
    await update.message.reply_text(f"\ud83d\udccc Твоё задание:\n{description}\nСложность: {level}\nСдать до: {deadline.strftime('%H:%M %d.%m.%Y')}")

# --- Отправка отчёта ---
async def start_report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    c.execute("SELECT id FROM tasks WHERE user_id = ? AND completed = 0", (user_id,))
    task = c.fetchone()
    if not task:
        await update.message.reply_text("Нет активных заданий для отчёта.")
        return ConversationHandler.END
    await update.message.reply_text("Пришли текстовый отчёт")
    return TEXT

async def get_report_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['report_text'] = update.message.text
    await update.message.reply_text("Теперь пришли фото")
    return PHOTO

async def get_report_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    photo_id = update.message.photo[-1].file_id
    user_id = update.effective_user.id
    report_text = context.user_data['report_text']
    c.execute("UPDATE tasks SET completed = 1, report_text = ?, report_photo = ? WHERE user_id = ? AND completed = 0",
              (report_text, photo_id, user_id))
    conn.commit()
    await update.message.reply_text("Отчёт принят! Ожидай оценки.")
    await context.bot.send_message(ADMIN_ID, f"\ud83d\udce5 Отчёт от {update.effective_user.full_name} ({user_id})\nТекст: {report_text}")
    return ConversationHandler.END

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Отчёт отменён.")
    return ConversationHandler.END

# --- Баллы ---
async def my_points(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    c.execute("SELECT level FROM tasks WHERE user_id = ? AND completed = 1", (user_id,))
    levels = c.fetchall()
    points = sum({1: 5, 2: 10, 3: 20, 4: 30, 5: 100}[lvl[0]] for lvl in levels)
    await update.message.reply_text(f"\ud83c\udfc5 У тебя {points} баллов")

# --- Проверка просроченных заданий ---
async def check_deadlines(context: ContextTypes.DEFAULT_TYPE):
    now = datetime.now()
    c.execute("SELECT id, user_id, description, timestamp FROM tasks WHERE completed = 0")
    for row in c.fetchall():
        task_id, user_id, description, timestamp = row
        deadline = datetime.fromisoformat(timestamp) + timedelta(hours=6)
        if now > deadline:
            await context.bot.send_message(user_id, f"\u23f0 Время на задание истекло: {description}")
            await context.bot.send_message(ADMIN_ID, f"\u26a0\ufe0f Пользователь {user_id} просрочил задание: {description}")
            c.execute("UPDATE tasks SET completed = 1 WHERE id = ?", (task_id,))
            conn.commit()

# --- Основной запуск ---
def main():
    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.Regex("^\u2795 Добавить задание$"), add_task_prompt))
    app.add_handler(MessageHandler(filters.Regex("^\\d+\|.+\|[1-5]$"), add_task))
    app.add_handler(MessageHandler(filters.Regex("^\ud83d\udce5 Получить задание$"), get_task))
    app.add_handler(MessageHandler(filters.Regex("^\ud83e\udd6e Мои баллы$"), my_points))

    conv_handler = ConversationHandler(
        entry_points=[MessageHandler(filters.Regex("^\ud83d\udcdd Отправить отчёт$"), start_report)],
        states={
            TEXT: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_report_text)],
            PHOTO: [MessageHandler(filters.PHOTO, get_report_photo)],
        },
        fallbacks=[CommandHandler("cancel", cancel)]
    )
    app.add_handler(conv_handler)

    app.job_queue.run_repeating(check_deadlines, interval=60)
    app.run_polling()

if __name__ == '__main__':
    main()
