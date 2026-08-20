import os
import logging
from datetime import datetime

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)

TOKEN = os.getenv("BOT_TOKEN")

if not TOKEN:
    raise ValueError("BOT_TOKEN не знайдено")

# ID адміністратора
ADMIN_ID = 1050723278


# Список працівників
employees = []


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    await update.message.reply_text(
        f"Привіт, {user.first_name}!\n\n"
        "Я бот для керування вихідними днями команди.\n\n"
        "Доступні команди:\n"
        "/start — запустити бота\n"
        "/help — допомога\n"
        "/today — сьогоднішня дата\n"
        "/add Ім'я — додати працівника\n"
        "/people — список працівників"
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Команди бота:\n\n"
        "/start — запуск бота\n"
        "/help — допомога\n"
        "/today — сьогоднішня дата\n"
        "/add Ім'я — додати працівника\n"
        "/people — список працівників"
    )


async def today(update: Update, context: ContextTypes.DEFAULT_TYPE):
    today_date = datetime.now().strftime("%d.%m.%Y")

    await update.message.reply_text(
        f"Сьогодні: {today_date}"
    )


async def add_employee(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text(
            "Вкажи Telegram username працівника.\n\n"
            "Наприклад:\n"
            "/add @ivan123"
        )
        return

    username = context.args[0]

    if not username.startswith("@"):
        username = "@" + username

    if username in employees:
        await update.message.reply_text(
            f"{username} вже є у списку."
        )
        return

    employees.append(username)

    await update.message.reply_text(
        f"Працівника {username} додано."
    )

async def people(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not employees:
        await update.message.reply_text(
            "Список працівників поки порожній."
        )
        return

    text = "Працівники команди:\n\n"

    for number, name in enumerate(employees, start=1):
        text += f"{number}. {name}\n"

    await update.message.reply_text(text)


def main():
    application = Application.builder().token(TOKEN).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("today", today))
    application.add_handler(CommandHandler("add", add_employee))
    application.add_handler(CommandHandler("people", people))

    print("Бот запущений...")

    application.run_polling()


if __name__ == "__main__":
    main()
