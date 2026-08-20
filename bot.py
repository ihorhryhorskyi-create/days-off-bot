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


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    await update.message.reply_text(
        f"Привіт, {user.first_name}!\n\n"
        "Я бот для керування вихідними днями команди.\n\n"
        "Доступні команди:\n"
        "/start — запустити бота\n"
        "/help — допомога\n"
        "/today — сьогоднішня дата"
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Команди бота:\n\n"
        "/start — головне меню\n"
        "/help — список команд\n"
        "/today — показати сьогоднішню дату"
    )


async def today(update: Update, context: ContextTypes.DEFAULT_TYPE):
    today_date = datetime.now().strftime("%d.%m.%Y")

    await update.message.reply_text(
        f"Сьогодні: {today_date}"
    )


def main():
    application = Application.builder().token(TOKEN).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("today", today))

    print("Бот запущений...")

    application.run_polling()


if __name__ == "__main__":
    main()
