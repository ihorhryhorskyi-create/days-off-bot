import os
import json
import logging
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

# =========================================================
# НАЛАШТУВАННЯ
# =========================================================

TOKEN = os.getenv("BOT_TOKEN")

if not TOKEN:
    raise ValueError("BOT_TOKEN не знайдено")

# ID адміністратора
ADMIN_ID = 1050723278

# Часовий пояс України
TIMEZONE = ZoneInfo("Europe/Kyiv")

# Файл для збереження працівників і вихідних
DATA_FILE = "data.json"

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)

logger = logging.getLogger(__name__)


# =========================================================
# РОБОТА З ДАНИМИ
# =========================================================

def load_data():
    """Завантажує дані з data.json."""

    if not os.path.exists(DATA_FILE):
        return {
            "employees": [],
            "days_off": {}
        }

    try:
        with open(DATA_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)

        if "employees" not in data:
            data["employees"] = []

        if "days_off" not in data:
            data["days_off"] = {}

        return data

    except Exception as e:
        logger.error(f"Помилка завантаження data.json: {e}")

        return {
            "employees": [],
            "days_off": {}
        }


def save_data():
    """Зберігає дані у data.json."""

    try:
        with open(DATA_FILE, "w", encoding="utf-8") as file:
            json.dump(
                data,
                file,
                ensure_ascii=False,
                indent=2
            )

    except Exception as e:
        logger.error(f"Помилка збереження data.json: {e}")


data = load_data()

employees = data["employees"]
days_off = data["days_off"]


# =========================================================
# ДОПОМІЖНІ ФУНКЦІЇ
# =========================================================

def is_admin(update: Update) -> bool:
    """Перевіряє, чи є користувач адміністратором."""

    if not update.effective_user:
        return False

    return update.effective_user.id == ADMIN_ID


def normalize_username(username: str) -> str:
    """Приводить username до формату @username."""

    username = username.strip()

    if not username.startswith("@"):
        username = "@" + username

    return username


def today():
    """Повертає сьогоднішню дату за Києвом."""

    return datetime.now(TIMEZONE).date()


def date_from_string(value: str):
    """Перетворює YYYY-MM-DD у date."""

    try:
        return datetime.strptime(
            value,
            "%Y-%m-%d"
        ).date()

    except ValueError:
        return None


def format_date(value: date) -> str:
    """Формат дати для Telegram."""

    return value.strftime("%d.%m.%Y")


def get_username(update: Update):
    """Отримує username користувача."""

    user = update.effective_user

    if not user:
        return None

    if not user.username:
        return None

    return normalize_username(user.username)


def employee_exists(username: str) -> bool:
    return username in employees


def get_off_users(target_date: date):
    """Повертає працівників, які мають вихідний."""

    date_key = target_date.isoformat()

    return days_off.get(date_key, [])


def get_work_users(target_date: date):
    """Повертає працівників, які працюють."""

    off_users = set(get_off_users(target_date))

    return [
        employee
        for employee in employees
        if employee not in off_users
    ]


def cleanup_days_off():
    """
    Видаляє старі записи про вихідні.
    Залишаємо тільки сьогодні і майбутні дати.
    """

    current_date = today()

    old_keys = []

    for date_key in days_off:
        parsed = date_from_string(date_key)

        if parsed is None:
            old_keys.append(date_key)
            continue

        if parsed < current_date:
            old_keys.append(date_key)

    for key in old_keys:
        del days_off[key]

    save_data()


def remove_employee_days_off(username: str):
    """Видаляє всі вихідні конкретного працівника."""

    for date_key in list(days_off.keys()):

        if username in days_off[date_key]:

            days_off[date_key].remove(username)

            if not days_off[date_key]:
                del days_off[date_key]


# =========================================================
# /start
# =========================================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):

    username = get_username(update)

    if is_admin(update):

        await update.message.reply_text(
            "Привіт, адміністраторе!\n\n"
            "Команди адміністратора:\n\n"

            "/add @username — додати працівника\n"
            "/remove @username — видалити працівника\n"
            "/people — список працівників\n"
            "/schedule — розклад на завтра\n"
            "/today — розклад на сьогодні\n"
            "/adminoff @username YYYY-MM-DD — "
            "дати вихідний працівнику\n"
            "/admincancel @username YYYY-MM-DD — "
            "скасувати вихідний\n\n"

            "Працівники:\n\n"
            "/off YYYY-MM-DD — забронювати вихідний\n"
            "/cancel YYYY-MM-DD — скасувати вихідний\n"
            "/mydays — мої вихідні\n"
            "/schedule — розклад на завтра\n"
            "/help — допомога"
        )

        return

    if username and employee_exists(username):

        await update.message.reply_text(
            f"Привіт, {username}!\n\n"
            "Ти є у списку працівників.\n\n"
            "Команди:\n\n"
            "/off YYYY-MM-DD — забронювати вихідний\n"
            "/cancel YYYY-MM-DD — скасувати вихідний\n"
            "/mydays — мої вихідні\n"
            "/schedule — розклад на завтра\n"
            "/help — допомога"
        )

        return

    await update.message.reply_text(
        "Ти поки не доданий до списку працівників.\n\n"
        "Звернися до адміністратора."
    )


# =========================================================
# /help
# =========================================================

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if is_admin(update):

        await update.message.reply_text(
            "АДМІНІСТРАТОР\n\n"

            "/add @username\n"
            "Додати працівника.\n\n"

            "/remove @username\n"
            "Видалити працівника.\n\n"

            "/people\n"
            "Показати всіх працівників.\n\n"

            "/schedule\n"
            "Показати розклад на завтра.\n\n"

            "/today\n"
            "Показати розклад на сьогодні.\n\n"

            "/adminoff @username YYYY-MM-DD\n"
            "Дати вихідний працівнику.\n\n"

            "/admincancel @username YYYY-MM-DD\n"
            "Скасувати вихідний працівника."
        )

        return

    await update.message.reply_text(
        "КОМАНДИ ПРАЦІВНИКА\n\n"

        "/off YYYY-MM-DD\n"
        "Забронювати вихідний.\n\n"

        "/cancel YYYY-MM-DD\n"
        "Скасувати свій вихідний.\n\n"

        "/mydays\n"
        "Переглянути свої вихідні.\n\n"

        "/schedule\n"
        "Переглянути розклад на завтра."
    )


# =========================================================
# /add
# =========================================================

async def add_employee(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not is_admin(update):

        await update.message.reply_text(
            "У вас немає прав для цієї команди."
        )

        return

    if not context.args:

        await update.message.reply_text(
            "Вкажи Telegram username працівника.\n\n"
            "Наприклад:\n"
            "/add @ivan123"
        )

        return

    username = normalize_username(context.args[0])

    if employee_exists(username):

        await update.message.reply_text(
            f"{username} вже є у списку працівників."
        )

        return

    employees.append(username)

    save_data()

    await update.message.reply_text(
        f"Працівника {username} додано."
    )


# =========================================================
# /remove
# =========================================================

async def remove_employee(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not is_admin(update):

        await update.message.reply_text(
            "У вас немає прав для цієї команди."
        )

        return

    if not context.args:

        await update.message.reply_text(
            "Вкажи Telegram username працівника.\n\n"
            "Наприклад:\n"
            "/remove @ivan123"
        )

        return

    username = normalize_username(context.args[0])

    if not employee_exists(username):

        await update.message.reply_text(
            f"{username} немає у списку працівників."
        )

        return

    # Видаляємо працівника
    employees.remove(username)

    # Видаляємо всі його майбутні вихідні
    remove_employee_days_off(username)

    save_data()

    await update.message.reply_text(
        f"Працівника {username} видалено.\n\n"
        "Його майбутні вихідні також видалені."
    )


# =========================================================
# /people
# =========================================================

async def people(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not is_admin(update):

        await update.message.reply_text(
            "У вас немає прав для цієї команди."
        )

        return

    if not employees:

        await update.message.reply_text(
            "Список працівників поки порожній."
        )

        return

    text = "ПРАЦІВНИКИ КОМАНДИ:\n\n"

    for number, username in enumerate(
        employees,
        start=1
    ):

        text += f"{number}. {username}\n"

    await update.message.reply_text(text)


# =========================================================
# /off
# =========================================================

async def book_day_off(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    username = get_username(update)

    if not username:

        await update.message.reply_text(
            "У тебе не встановлений Telegram username.\n\n"
            "Спочатку встанови username у налаштуваннях Telegram."
        )

        return

    if not employee_exists(username):

        await update.message.reply_text(
            "Ти не знаходишся у списку працівників."
        )

        return

    if not context.args:

        await update.message.reply_text(
            "Вкажи дату вихідного.\n\n"
            "Наприклад:\n"
            "/off 25.08.2026"
        )

        return

    # Підтримуємо 25.08.2026
    try:

        requested_date = datetime.strptime(
            context.args[0],
            "%d.%m.%Y"
        ).date()

    except ValueError:

        # Також підтримуємо 2026-08-25
        requested_date = date_from_string(
            context.args[0]
        )

    if requested_date is None:

        await update.message.reply_text(
            "Неправильний формат дати.\n\n"
            "Використовуй:\n"
            "/off 25.08.2026"
        )

        return

    if requested_date < today():

        await update.message.reply_text(
            "Не можна забронювати вихідний на минулу дату."
        )

        return

    date_key = requested_date.isoformat()

    if date_key not in days_off:
        days_off[date_key] = []

    if username in days_off[date_key]:

        await update.message.reply_text(
            f"У тебе вже заброньований вихідний "
            f"на {format_date(requested_date)}."
        )

        return

    days_off[date_key].append(username)

    save_data()

    await update.message.reply_text(
        f"Вихідний заброньовано.\n\n"
        f"Працівник: {username}\n"
        f"Дата: {format_date(requested_date)}"
    )


# =========================================================
# /cancel
# =========================================================

async def cancel_day_off(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    username = get_username(update)

    if not username or not employee_exists(username):

        await update.message.reply_text(
            "Ти не знаходишся у списку працівників."
        )

        return

    if not context.args:

        await update.message.reply_text(
            "Вкажи дату.\n\n"
            "Наприклад:\n"
            "/cancel 25.08.2026"
        )

        return

    try:

        requested_date = datetime.strptime(
            context.args[0],
            "%d.%m.%Y"
        ).date()

    except ValueError:

        requested_date = date_from_string(
            context.args[0]
        )

    if requested_date is None:

        await update.message.reply_text(
            "Неправильний формат дати.\n\n"
            "Використовуй:\n"
            "/cancel 25.08.2026"
        )

        return

    date_key = requested_date.isoformat()

    if date_key not in days_off:

        await update.message.reply_text(
            "На цю дату у тебе немає заброньованого вихідного."
        )

        return

    if username not in days_off[date_key]:

        await update.message.reply_text(
            "На цю дату у тебе немає заброньованого вихідного."
        )

        return

    days_off[date_key].remove(username)

    if not days_off[date_key]:
        del days_off[date_key]

    save_data()

    await update.message.reply_text(
        f"Вихідний {format_date(requested_date)} скасовано."
    )


# =========================================================
# /mydays
# =========================================================

async def my_days(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    username = get_username(update)

    if not username or not employee_exists(username):

        await update.message.reply_text(
            "Ти не знаходишся у списку працівників."
        )

        return

    cleanup_days_off()

    current_date = today()

    result = []

    for date_key, users in days_off.items():

        parsed_date = date_from_string(date_key)

        if not parsed_date:
            continue

        if parsed_date < current_date:
            continue

        if username in users:
            result.append(parsed_date)

    result.sort()

    if not result:

        await update.message.reply_text(
            "У тебе поки немає заброньованих вихідних."
        )

        return

    text = "ТВОЇ ВИХІДНІ:\n\n"

    for item in result:

        text += f"• {format_date(item)}\n"

    await update.message.reply_text(text)


# =========================================================
# ФОРМУВАННЯ РОЗКЛАДУ
# =========================================================

def build_schedule(target_date: date):

    off_users = get_off_users(target_date)
    work_users = get_work_users(target_date)

    text = (
        f"РОЗКЛАД НА {format_date(target_date)}\n"
        f"━━━━━━━━━━━━━━━━\n\n"
    )

    text += "ВИХІДНИЙ:\n"

    if off_users:

        for username in off_users:
            text += f"• {username}\n"

    else:

        text += "• Ніхто\n"

    text += "\n"

    text += "ПРАЦЮЮТЬ:\n"

    if work_users:

        for username in work_users:
            text += f"• {username}\n"

    else:

        text += "• Ніхто\n"

    return text


# =========================================================
# /schedule
# =========================================================

async def schedule(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    username = get_username(update)

    # Адміну можна завжди
    if not is_admin(update):

        if not username or not employee_exists(username):

            await update.message.reply_text(
                "Ти не знаходишся у списку працівників."
            )

            return

    tomorrow = today() + timedelta(days=1)

    await update.message.reply_text(
        build_schedule(tomorrow)
    )


# =========================================================
# /today
# =========================================================

async def today_schedule(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not is_admin(update):

        await update.message.reply_text(
            "Ця команда доступна тільки адміністратору."
        )

        return

    await update.message.reply_text(
        build_schedule(today())
    )


# =========================================================
# /adminoff
# =========================================================

async def admin_day_off(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not is_admin(update):

        await update.message.reply_text(
            "У вас немає прав для цієї команди."
        )

        return

    if len(context.args) < 2:

        await update.message.reply_text(
            "Формат:\n\n"
            "/adminoff @username 25.08.2026"
        )

        return

    username = normalize_username(context.args[0])

    if not employee_exists(username):

        await update.message.reply_text(
            f"{username} немає у списку працівників."
        )

        return

    try:

        requested_date = datetime.strptime(
            context.args[1],
            "%d.%m.%Y"
        ).date()

    except ValueError:

        requested_date = date_from_string(
            context.args[1]
        )

    if requested_date is None:

        await update.message.reply_text(
            "Неправильний формат дати.\n\n"
            "Наприклад:\n"
            "/adminoff @ivan123 25.08.2026"
        )

        return

    if requested_date < today():

        await update.message.reply_text(
            "Не можна встановити вихідний на минулу дату."
        )

        return

    date_key = requested_date.isoformat()

    if date_key not in days_off:
        days_off[date_key] = []

    if username in days_off[date_key]:

        await update.message.reply_text(
            f"{username} вже має вихідний "
            f"{format_date(requested_date)}."
        )

        return

    days_off[date_key].append(username)

    save_data()

    await update.message.reply_text(
        f"Готово.\n\n"
        f"{username} отримав вихідний "
        f"{format_date(requested_date)}."
    )


# =========================================================
# /admincancel
# =========================================================

async def admin_cancel_day_off(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not is_admin(update):

        await update.message.reply_text(
            "У вас немає прав для цієї команди."
        )

        return

    if len(context.args) < 2:

        await update.message.reply_text(
            "Формат:\n\n"
            "/admincancel @username 25.08.2026"
        )

        return

    username = normalize_username(context.args[0])

    if not employee_exists(username):

        await update.message.reply_text(
            f"{username} немає у списку працівників."
        )

        return

    try:

        requested_date = datetime.strptime(
            context.args[1],
            "%d.%m.%Y"
        ).date()

    except ValueError:

        requested_date = date_from_string(
            context.args[1]
        )

    if requested_date is None:

        await update.message.reply_text(
            "Неправильний формат дати."
        )

        return

    date_key = requested_date.isoformat()

    if date_key not in days_off:

        await update.message.reply_text(
            f"У {username} немає вихідного "
            f"{format_date(requested_date)}."
        )

        return

    if username not in days_off[date_key]:

        await update.message.reply_text(
            f"У {username} немає вихідного "
            f"{format_date(requested_date)}."
        )

        return

    days_off[date_key].remove(username)

    if not days_off[date_key]:
        del days_off[date_key]

    save_data()

    await update.message.reply_text(
        f"Вихідний {username} "
        f"на {format_date(requested_date)} скасовано."
    )


# =========================================================
# АВТОМАТИЧНИЙ ЗВІТ 22:40
# =========================================================

async def send_daily_schedule(
    context: ContextTypes.DEFAULT_TYPE
):

    try:

        cleanup_days_off()

        tomorrow = today() + timedelta(days=1)

        text = (
            "ЩОДЕННИЙ ЗВІТ\n\n"
            + build_schedule(tomorrow)
        )

        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=text
        )

        logger.info(
            f"Щоденний звіт відправлено адміну "
            f"на {format_date(tomorrow)}"
        )

    except Exception as e:

        logger.error(
            f"Помилка відправки щоденного звіту: {e}"
        )


# =========================================================
# ЗАПУСК БОТА
# =========================================================

def main():

    application = (
        Application.builder()
        .token(TOKEN)
        .build()
    )

    # -----------------------------------------
    # ОСНОВНІ КОМАНДИ
    # -----------------------------------------

    application.add_handler(
        CommandHandler("start", start)
    )

    application.add_handler(
        CommandHandler("help", help_command)
    )

    # -----------------------------------------
    # АДМІН
    # -----------------------------------------

    application.add_handler(
        CommandHandler("add", add_employee)
    )

    application.add_handler(
        CommandHandler("remove", remove_employee)
    )

    application.add_handler(
        CommandHandler("people", people)
    )

    application.add_handler(
        CommandHandler("adminoff", admin_day_off)
    )

    application.add_handler(
        CommandHandler(
            "admincancel",
            admin_cancel_day_off
        )
    )

    application.add_handler(
        CommandHandler("today", today_schedule)
    )

    # -----------------------------------------
    # ПРАЦІВНИКИ
    # -----------------------------------------

    application.add_handler(
        CommandHandler("off", book_day_off)
    )

    application.add_handler(
        CommandHandler("cancel", cancel_day_off)
    )

    application.add_handler(
        CommandHandler("mydays", my_days)
    )

    application.add_handler(
        CommandHandler("schedule", schedule)
    )

    # -----------------------------------------
    # АВТОМАТИЧНИЙ ЗВІТ О 22:40
    # -----------------------------------------

    if application.job_queue:

        application.job_queue.run_daily(
            send_daily_schedule,
            time=datetime.strptime(
                "22:40",
                "%H:%M"
            ).time(),
            name="daily_schedule"
        )

        logger.info(
            "Автоматичний звіт налаштований на 22:40."
        )

    else:

        logger.error(
            "JobQueue недоступний. "
            "Потрібен пакет python-telegram-bot[job-queue]."
        )

    print("Бот запущено...")

    application.run_polling()


# =========================================================
# START
# =========================================================

if __name__ == "__main__":
    main()
