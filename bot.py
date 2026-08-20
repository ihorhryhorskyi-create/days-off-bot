import os
import json
import logging
import calendar as pycalendar

from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)

from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes,
)


# =========================================================
# НАЛАШТУВАННЯ
# =========================================================

TOKEN = os.getenv("BOT_TOKEN")

if not TOKEN:
    raise ValueError("BOT_TOKEN не знайдено")

ADMIN_ID = 1050723278

TIMEZONE = ZoneInfo("Europe/Kyiv")

DATA_FILE = "data.json"

# Максимум підтверджених вихідних на один день
MAX_OFF_PER_DAY = 3


# =========================================================
# LOGGING
# =========================================================

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)

logger = logging.getLogger(__name__)


# =========================================================
# ДАНІ
# =========================================================

def load_data():

    if not os.path.exists(DATA_FILE):

        return {
            "employees": [],
            "days_off": {},
            "pending": {}
        }

    try:

        with open(
            DATA_FILE,
            "r",
            encoding="utf-8"
        ) as file:

            loaded = json.load(file)

        if "employees" not in loaded:
            loaded["employees"] = []

        if "days_off" not in loaded:
            loaded["days_off"] = {}

        if "pending" not in loaded:
            loaded["pending"] = {}

        return loaded

    except Exception as error:

        logger.error(
            f"Помилка завантаження data.json: {error}"
        )

        return {
            "employees": [],
            "days_off": {},
            "pending": {}
        }


def save_data():

    try:

        with open(
            DATA_FILE,
            "w",
            encoding="utf-8"
        ) as file:

            json.dump(
                data,
                file,
                ensure_ascii=False,
                indent=2
            )

    except Exception as error:

        logger.error(
            f"Помилка збереження data.json: {error}"
        )


data = load_data()

employees = data["employees"]

days_off = data["days_off"]

pending = data["pending"]


# =========================================================
# ДОПОМІЖНІ ФУНКЦІЇ
# =========================================================

def is_admin(update: Update):

    return (
        update.effective_user
        and update.effective_user.id == ADMIN_ID
    )


def normalize_username(username):

    username = username.strip()

    if not username.startswith("@"):
        username = "@" + username

    return username.lower()


def get_username(update: Update):

    if not update.effective_user:
        return None

    if not update.effective_user.username:
        return None

    return normalize_username(
        update.effective_user.username
    )


def employee_exists(username):

    return username in employees


def today():

    return datetime.now(
        TIMEZONE
    ).date()


def format_date(target_date):

    return target_date.strftime(
        "%d.%m.%Y"
    )


def date_key(target_date):

    return target_date.isoformat()


def parse_date(value):

    try:

        return datetime.strptime(
            value,
            "%Y-%m-%d"
        ).date()

    except ValueError:

        return None


def get_days_off(target_date):

    return days_off.get(
        date_key(target_date),
        []
    )


def get_pending(target_date):

    return pending.get(
        date_key(target_date),
        []
    )


def get_workers(target_date):

    off = set(
        get_days_off(target_date)
    )

    return [
        username
        for username in employees
        if username not in off
    ]


def cleanup_old_dates():

    current = today()

    for storage in (
        days_off,
        pending
    ):

        for key in list(storage.keys()):

            parsed = parse_date(key)

            if parsed is None:

                del storage[key]

            elif parsed < current:

                del storage[key]

    save_data()


# =========================================================
# СТАРТОВА КОМАНДА
# =========================================================

async def start(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    username = get_username(update)

    if is_admin(update):

        await update.message.reply_text(
            "Привіт, адміністраторе!\n\n"

            "АДМІН:\n"
            "/add @username — додати\n"
            "/remove @username — видалити\n"
            "/people — працівники\n"
            "/calendar — календар місяця\n"
            "/today — сьогодні\n"
            "/schedule — завтра\n"
            "/adminoff @username ДАТА\n"
            "/admincancel @username ДАТА\n\n"

            "ПРАЦІВНИКИ:\n"
            "/off ДАТА — вихідний\n"
            "/cancel ДАТА — скасувати\n"
            "/mydays — мої вихідні\n"
            "/calendar — календар\n"
        )

        return

    if username and employee_exists(username):

        await update.message.reply_text(
            f"Привіт, {username}!\n\n"
            "Ти є у списку працівників.\n\n"

            "/calendar — календар\n"
            "/off 25.08.2026 — вихідний\n"
            "/cancel 25.08.2026 — скасувати\n"
            "/mydays — мої вихідні\n"
            "/schedule — завтра"
        )

        return

    await update.message.reply_text(
        "Ти ще не доданий до списку працівників.\n\n"
        "Звернися до адміністратора."
    )


# =========================================================
# HELP
# =========================================================

async def help_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if is_admin(update):

        await update.message.reply_text(
            "АДМІНІСТРАТОР:\n\n"

            "/add @username\n"
            "/remove @username\n"
            "/people\n"
            "/calendar\n"
            "/today\n"
            "/schedule\n"
            "/adminoff @username ДАТА\n"
            "/admincancel @username ДАТА\n\n"

            "ПРАЦІВНИК:\n\n"

            "/calendar\n"
            "/off ДАТА\n"
            "/cancel ДАТА\n"
            "/mydays"
        )

        return

    await update.message.reply_text(
        "КОМАНДИ:\n\n"

        "/calendar — календар\n"
        "/off 25.08.2026 — взяти вихідний\n"
        "/cancel 25.08.2026 — скасувати\n"
        "/mydays — мої вихідні\n"
        "/schedule — завтра"
    )


# =========================================================
# ADD
# =========================================================

async def add_employee(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not is_admin(update):

        await update.message.reply_text(
            "У вас немає прав."
        )

        return

    if not context.args:

        await update.message.reply_text(
            "Формат:\n\n"
            "/add @username"
        )

        return

    username = normalize_username(
        context.args[0]
    )

    if employee_exists(username):

        await update.message.reply_text(
            f"{username} вже є у списку."
        )

        return

    employees.append(username)

    save_data()

    await update.message.reply_text(
        f"Працівника {username} додано."
    )


# =========================================================
# REMOVE
# =========================================================

async def remove_employee(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not is_admin(update):

        await update.message.reply_text(
            "У вас немає прав."
        )

        return

    if not context.args:

        await update.message.reply_text(
            "Формат:\n\n"
            "/remove @username"
        )

        return

    username = normalize_username(
        context.args[0]
    )

    if not employee_exists(username):

        await update.message.reply_text(
            f"{username} немає у списку."
        )

        return

    employees.remove(username)

    # Прибираємо його майбутні вихідні
    for key in list(days_off.keys()):

        if username in days_off[key]:

            days_off[key].remove(username)

        if not days_off[key]:

            del days_off[key]

    # Прибираємо заявки
    for key in list(pending.keys()):

        if username in pending[key]:

            pending[key].remove(username)

        if not pending[key]:

            del pending[key]

    save_data()

    await update.message.reply_text(
        f"Працівника {username} видалено.\n\n"
        "Його вихідні та заявки також видалені."
    )


# =========================================================
# PEOPLE
# =========================================================

async def people(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not is_admin(update):

        await update.message.reply_text(
            "У вас немає прав."
        )

        return

    if not employees:

        await update.message.reply_text(
            "Список працівників порожній."
        )

        return

    text = "👥 ПРАЦІВНИКИ\n\n"

    for number, username in enumerate(
        employees,
        1
    ):

        text += (
            f"{number}. {username}\n"
        )

    await update.message.reply_text(text)


# =========================================================
# БРОНЮВАННЯ ЧЕРЕЗ КОМАНДУ
# =========================================================

async def book_day_off(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    username = get_username(update)

    if not username or not employee_exists(username):

        await update.message.reply_text(
            "Ти не є працівником."
        )

        return

    if not context.args:

        await update.message.reply_text(
            "Напиши дату:\n\n"
            "/off 25.08.2026"
        )

        return

    try:

        target_date = datetime.strptime(
            context.args[0],
            "%d.%m.%Y"
        ).date()

    except ValueError:

        target_date = parse_date(
            context.args[0]
        )

    if target_date is None:

        await update.message.reply_text(
            "Неправильний формат дати."
        )

        return

    await process_booking(
        update,
        context,
        username,
        target_date
    )


# =========================================================
# ОБРОБКА БРОНЮВАННЯ
# =========================================================

async def process_booking(
    update,
    context,
    username,
    target_date
):

    if target_date < today():

        await update.message.reply_text(
            "Не можна забронювати минулу дату."
        )

        return

    key = date_key(target_date)

    current = days_off.setdefault(
        key,
        []
    )

    waiting = pending.setdefault(
        key,
        []
    )

    if username in current:

        await update.message.reply_text(
            f"У тебе вже є вихідний "
            f"{format_date(target_date)}."
        )

        return

    if username in waiting:

        await update.message.reply_text(
            "Твоя заявка вже очікує підтвердження."
        )

        return

    # Якщо є вільне місце серед перших двох
    if len(current) < MAX_OFF_PER_DAY - 1:

        current.append(username)

        save_data()

        await update.message.reply_text(
            f"✅ Вихідний заброньовано!\n\n"
            f"Дата: {format_date(target_date)}\n"
            f"Працівник: {username}\n\n"
            f"Зараз вихідних: "
            f"{len(current)}/{MAX_OFF_PER_DAY}"
        )

        return

    # Третє місце потребує підтвердження
    if len(current) < MAX_OFF_PER_DAY:

        waiting.append(username)

        save_data()

        await update.message.reply_text(
            f"⏳ Заявку на "
            f"{format_date(target_date)} "
            "відправлено адміністратору.\n\n"
            "Це останнє доступне місце."
        )

        try:

            await context.bot.send_message(
                chat_id=ADMIN_ID,
                text=(
                    "🔔 НОВА ЗАЯВКА НА ВИХІДНИЙ\n\n"
                    f"Працівник: {username}\n"
                    f"Дата: {format_date(target_date)}\n\n"

                    f"/approve {target_date.isoformat()} "
                    f"{username}\n"

                    f"/reject {target_date.isoformat()} "
                    f"{username}"
                )
            )

        except Exception as error:

            logger.error(
                f"Помилка повідомлення адміну: {error}"
            )

        return

    await update.message.reply_text(
        "❌ На цю дату вже зайняті всі "
        f"{MAX_OFF_PER_DAY} місця."
    )


# =========================================================
# CANCEL
# =========================================================

async def cancel_day_off(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    username = get_username(update)

    if not username or not employee_exists(username):

        await update.message.reply_text(
            "Ти не є працівником."
        )

        return

    if not context.args:

        await update.message.reply_text(
            "/cancel 25.08.2026"
        )

        return

    try:

        target_date = datetime.strptime(
            context.args[0],
            "%d.%m.%Y"
        ).date()

    except ValueError:

        target_date = parse_date(
            context.args[0]
        )

    if target_date is None:

        await update.message.reply_text(
            "Неправильний формат дати."
        )

        return

    key = date_key(target_date)

    if username in days_off.get(key, []):

        days_off[key].remove(username)

        if not days_off[key]:
            del days_off[key]

        save_data()

        await update.message.reply_text(
            f"Вихідний "
            f"{format_date(target_date)} "
            "скасовано."
        )

        return

    if username in pending.get(key, []):

        pending[key].remove(username)

        if not pending[key]:
            del pending[key]

        save_data()

        await update.message.reply_text(
            "Заявку на вихідний скасовано."
        )

        return

    await update.message.reply_text(
        "У тебе немає вихідного на цю дату."
    )


# =========================================================
# MY DAYS
# =========================================================

async def my_days(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    username = get_username(update)

    if not username or not employee_exists(username):

        await update.message.reply_text(
            "Ти не є працівником."
        )

        return

    cleanup_old_dates()

    result = []

    for key, users in days_off.items():

        if username not in users:
            continue

        parsed = parse_date(key)

        if parsed:
            result.append(parsed)

    result.sort()

    if not result:

        await update.message.reply_text(
            "У тебе немає заброньованих вихідних."
        )

        return

    text = "🏖 МОЇ ВИХІДНІ\n\n"

    for target_date in result:

        text += (
            f"• {format_date(target_date)}\n"
        )

    await update.message.reply_text(text)


# =========================================================
# КАЛЕНДАР — МІСЯЦЬ
# =========================================================

def month_keyboard(
    year,
    month,
    admin=False
):

    keyboard = []

    month_name = [
        "",
        "Січень",
        "Лютий",
        "Березень",
        "Квітень",
        "Травень",
        "Червень",
        "Липень",
        "Серпень",
        "Вересень",
        "Жовтень",
        "Листопад",
        "Грудень"
    ][month]

    keyboard.append([
        InlineKeyboardButton(
            f"📅 {month_name} {year}",
            callback_data="calendar_noop"
        )
    ])

    keyboard.append([
        InlineKeyboardButton("Пн", callback_data="calendar_noop"),
        InlineKeyboardButton("Вт", callback_data="calendar_noop"),
        InlineKeyboardButton("Ср", callback_data="calendar_noop"),
        InlineKeyboardButton("Чт", callback_data="calendar_noop"),
        InlineKeyboardButton("Пт", callback_data="calendar_noop"),
        InlineKeyboardButton("Сб", callback_data="calendar_noop"),
        InlineKeyboardButton("Нд", callback_data="calendar_noop"),
    ])

    cal = pycalendar.Calendar(
        firstweekday=0
    )

    for week in cal.monthdayscalendar(
        year,
        month
    ):

        row = []

        for day_number in week:

            if day_number == 0:

                row.append(
                    InlineKeyboardButton(
                        " ",
                        callback_data="calendar_noop"
                    )
                )

                continue

            target_date = date(
                year,
                month,
                day_number
            )

            key = date_key(target_date)

            off_users = days_off.get(
                key,
                []
            )

            pending_users = pending.get(
                key,
                []
            )

            if off_users:

                button_text = (
                    f"🔴 {day_number}"
                )

            elif pending_users:

                button_text = (
                    f"🟡 {day_number}"
                )

            else:

                button_text = (
                    f"🟢 {day_number}"
                )

            row.append(
                InlineKeyboardButton(
                    button_text,
                    callback_data=(
                        f"day:{year}:{month}:{day_number}"
                    )
                )
            )

        keyboard.append(row)

    # Навігація
    previous_month = month - 1
    previous_year = year

    if previous_month == 0:

        previous_month = 12
        previous_year -= 1

    next_month = month + 1
    next_year = year

    if next_month == 13:

        next_month = 1
        next_year += 1

    keyboard.append([
        InlineKeyboardButton(
            "◀️",
            callback_data=(
                f"month:{previous_year}:{previous_month}"
            )
        ),

        InlineKeyboardButton(
            "📍 Сьогодні",
            callback_data=(
                f"month:{today().year}:{today().month}"
            )
        ),

        InlineKeyboardButton(
            "▶️",
            callback_data=(
                f"month:{next_year}:{next_month}"
            )
        )
    ])

    return InlineKeyboardMarkup(keyboard)


# =========================================================
# /calendar
# =========================================================

async def calendar_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    username = get_username(update)

    if not is_admin(update):

        if not username or not employee_exists(username):

            await update.message.reply_text(
                "Ти не є працівником."
            )

            return

    cleanup_old_dates()

    current = today()

    text = (
        "📅 КАЛЕНДАР ВИХІДНИХ\n\n"
        "🟢 — вільно\n"
        "🔴 — є вихідний\n"
        "🟡 — очікує підтвердження\n\n"
        "Натисни на дату, щоб переглянути деталі."
    )

    await update.message.reply_text(
        text,
        reply_markup=month_keyboard(
            current.year,
            current.month,
            is_admin(update)
        )
    )


# =========================================================
# CALLBACK КАЛЕНДАРЯ
# =========================================================

async def calendar_callback(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    query = update.callback_query

    await query.answer()

    username = None

    if query.from_user.username:

        username = normalize_username(
            query.from_user.username
        )

    admin = (
        query.from_user.id == ADMIN_ID
    )

    if not admin:

        if not username or not employee_exists(username):

            await query.answer(
                "Ти не є працівником.",
                show_alert=True
            )

            return

    data_value = query.data

    # -----------------------------------------------------
    # Порожня кнопка
    # -----------------------------------------------------

    if data_value == "calendar_noop":

        return

    # -----------------------------------------------------
    # Зміна місяця
    # -----------------------------------------------------

    if data_value.startswith("month:"):

        _, year, month = data_value.split(":")

        year = int(year)

        month = int(month)

        await query.edit_message_reply_markup(
            reply_markup=month_keyboard(
                year,
                month,
                admin
            )
        )

        return

    # -----------------------------------------------------
    # Натиснули дату
    # -----------------------------------------------------

    if data_value.startswith("day:"):

        _, year, month, day_number = (
            data_value.split(":")
        )

        target_date = date(
            int(year),
            int(month),
            int(day_number)
        )

        key = date_key(target_date)

        off_users = days_off.get(
            key,
            []
        )

        pending_users = pending.get(
            key,
            []
        )

        # -------------------------------------------------
        # АДМІН
        # -------------------------------------------------

        if admin:

            text = (
                f"📅 {format_date(target_date)}\n\n"
            )

            text += "🏖 ВИХІДНИЙ:\n"

            if off_users:

                for user in off_users:

                    text += (
                        f"• {user}\n"
                    )

            else:

                text += "• Ніхто\n"

            text += "\n"

            text += "⏳ ОЧІКУЮТЬ:\n"

            if pending_users:

                for user in pending_users:

                    text += (
                        f"• {user}\n"
                    )

            else:

                text += "• Немає\n"

            text += "\n"

            text += (
                f"Місця: "
                f"{len(off_users)}/"
                f"{MAX_OFF_PER_DAY}"
            )

            keyboard = [
                [
                    InlineKeyboardButton(
                        "◀️ До календаря",
                        callback_data=(
                            f"month:{target_date.year}:"
                            f"{target_date.month}"
                        )
                    )
                ]
            ]

            await query.edit_message_text(
                text,
                reply_markup=InlineKeyboardMarkup(
                    keyboard
                )
            )

            return

        # -------------------------------------------------
        # ПРАЦІВНИК
        # -------------------------------------------------

        text = (
            f"📅 {format_date(target_date)}\n\n"
        )

        if off_users:

            text += "🔴 ВИХІДНИЙ ВЖЕ ЗАБРОНЬОВАНИЙ:\n"

            for user in off_users:

                text += (
                    f"• {user}\n"
                )

            text += (
                f"\nЗайнято: "
                f"{len(off_users)}/"
                f"{MAX_OFF_PER_DAY}\n"
            )

        else:

            text += "🟢 ЦЕЙ ДЕНЬ ВІЛЬНИЙ\n"

            text += (
                f"\nЗайнято: "
                f"{len(off_users)}/"
                f"{MAX_OFF_PER_DAY}\n"
            )

        if pending_users:

            text += "\n🟡 Очікують підтвердження:\n"

            for user in pending_users:

                text += (
                    f"• {user}\n"
                )

        keyboard = []

        if (
            username
            and username not in off_users
            and username not in pending_users
        ):

            if len(off_users) < MAX_OFF_PER_DAY:

                keyboard.append([
                    InlineKeyboardButton(
                        "🏖 Забронювати цей день",
                        callback_data=(
                            f"book:{target_date.isoformat()}"
                        )
                    )
                ])

        if username in off_users:

            keyboard.append([
                InlineKeyboardButton(
                    "❌ Скасувати мій вихідний",
                    callback_data=(
                        f"cancel:{target_date.isoformat()}"
                    )
                )
            ])

        if username in pending_users:

            keyboard.append([
                InlineKeyboardButton(
                    "❌ Скасувати заявку",
                    callback_data=(
                        f"cancel:{target_date.isoformat()}"
                    )
                )
            ])

        keyboard.append([
            InlineKeyboardButton(
                "◀️ До календаря",
                callback_data=(
                    f"month:{target_date.year}:"
                    f"{target_date.month}"
                )
            )
        ])

        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(
                keyboard
            )
        )


# =========================================================
# БРОНЮВАННЯ КНОПКОЮ
# =========================================================

async def book_callback(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    query = update.callback_query

    await query.answer()

    if query.from_user.id == ADMIN_ID:

        await query.answer(
            "Адміністратор не бронює вихідні.",
            show_alert=True
        )

        return

    if not query.from_user.username:

        await query.answer(
            "У тебе немає Telegram username.",
            show_alert=True
        )

        return

    username = normalize_username(
        query.from_user.username
    )

    if not employee_exists(username):

        await query.answer(
            "Ти не є працівником.",
            show_alert=True
        )

        return

    _, date_value = query.data.split(":")

    target_date = parse_date(
        date_value
    )

    if not target_date:

        await query.answer(
            "Помилка дати.",
            show_alert=True
        )

        return

    if target_date < today():

        await query.answer(
            "Ця дата вже минула.",
            show_alert=True
        )

        return

    key = date_key(target_date)

    current = days_off.setdefault(
        key,
        []
    )

    waiting = pending.setdefault(
        key,
        []
    )

    if username in current:

        await query.answer(
            "Ти вже маєш вихідний.",
            show_alert=True
        )

        return

    if username in waiting:

        await query.answer(
            "Твоя заявка вже очікує.",
            show_alert=True
        )

        return

    # Перші два місця — автоматично
    if len(current) < MAX_OFF_PER_DAY - 1:

        current.append(username)

        save_data()

        await query.answer(
            "Вихідний заброньовано!",
            show_alert=True
        )

        await query.edit_message_text(
            f"✅ Вихідний заброньовано!\n\n"
            f"Дата: {format_date(target_date)}\n"
            f"Працівник: {username}\n\n"
            f"Зайнято: "
            f"{len(current)}/{MAX_OFF_PER_DAY}",
            reply_markup=InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        "◀️ До календаря",
                        callback_data=(
                            f"month:{target_date.year}:"
                            f"{target_date.month}"
                        )
                    )
                ]
            ])
        )

        return

    # Третє місце — заявка
    if len(current) < MAX_OFF_PER_DAY:

        waiting.append(username)

        save_data()

        try:

            await context.bot.send_message(
                chat_id=ADMIN_ID,
                text=(
                    "🔔 НОВА ЗАЯВКА\n\n"
                    f"Працівник: {username}\n"
                    f"Дата: {format_date(target_date)}\n\n"

                    f"/approve {date_value} "
                    f"{username}\n"

                    f"/reject {date_value} "
                    f"{username}"
                )
            )

        except Exception as error:

            logger.error(
                f"Помилка повідомлення адміну: {error}"
            )

        await query.answer(
            "Заявку відправлено адміністратору.",
            show_alert=True
        )

        await query.edit_message_text(
            f"⏳ Заявка відправлена адміністратору.\n\n"
            f"Дата: {format_date(target_date)}\n"
            f"Працівник: {username}",
            reply_markup=InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        "◀️ До календаря",
                        callback_data=(
                            f"month:{target_date.year}:"
                            f"{target_date.month}"
                        )
                    )
                ]
            ])
        )

        return

    await query.answer(
        "На цей день вже немає місць.",
        show_alert=True
    )


# =========================================================
# CANCEL ЧЕРЕЗ КНОПКУ
# =========================================================

async def cancel_callback(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    query = update.callback_query

    await query.answer()

    if query.from_user.id == ADMIN_ID:

        await query.answer(
            "Адміністратор не має особистих вихідних.",
            show_alert=True
        )

        return

    if not query.from_user.username:

        await query.answer(
            "Немає username.",
            show_alert=True
        )

        return

    username = normalize_username(
        query.from_user.username
    )

    if not employee_exists(username):

        await query.answer(
            "Ти не є працівником.",
            show_alert=True
        )

        return

    _, date_value = query.data.split(":")

    key = date_value

    changed = False

    if username in days_off.get(key, []):

        days_off[key].remove(username)

        if not days_off[key]:

            del days_off[key]

        changed = True

    if username in pending.get(key, []):

        pending[key].remove(username)

        if not pending[key]:

            del pending[key]

        changed = True

    if changed:

        save_data()

        await query.answer(
            "Вихідний скасовано.",
            show_alert=True
        )

    else:

        await query.answer(
            "Вихідного немає.",
            show_alert=True
        )

    target_date = parse_date(key)

    if target_date:

        await query.edit_message_text(
            f"❌ Вихідний "
            f"{format_date(target_date)} "
            "скасовано.",
            reply_markup=InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        "◀️ До календаря",
                        callback_data=(
                            f"month:{target_date.year}:"
                            f"{target_date.month}"
                        )
                    )
                ]
            ])
        )


# =========================================================
# APPROVE
# =========================================================

async def approve(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not is_admin(update):

        await update.message.reply_text(
            "У вас немає прав."
        )

        return

    if len(context.args) < 2:

        await update.message.reply_text(
            "/approve YYYY-MM-DD @username"
        )

        return

    date_value = context.args[0]

    username = normalize_username(
        context.args[1]
    )

    target_date = parse_date(
        date_value
    )

    if not target_date:

        await update.message.reply_text(
            "Неправильна дата."
        )

        return

    key = date_key(target_date)

    if username not in pending.get(key, []):

        await update.message.reply_text(
            "Такої заявки немає."
        )

        return

    current = days_off.setdefault(
        key,
        []
    )

    if len(current) >= MAX_OFF_PER_DAY:

        await update.message.reply_text(
            "На цей день вже немає місця."
        )

        return

    current.append(username)

    pending[key].remove(username)

    if not pending[key]:

        del pending[key]

    save_data()

    await update.message.reply_text(
        f"✅ {username} підтверджено "
        f"вихідний {format_date(target_date)}."
    )


# =========================================================
# REJECT
# =========================================================

async def reject(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not is_admin(update):

        await update.message.reply_text(
            "У вас немає прав."
        )

        return

    if len(context.args) < 2:

        await update.message.reply_text(
            "/reject YYYY-MM-DD @username"
        )

        return

    date_value = context.args[0]

    username = normalize_username(
        context.args[1]
    )

    target_date = parse_date(
        date_value
    )

    if not target_date:

        await update.message.reply_text(
            "Неправильна дата."
        )

        return

    key = date_key(target_date)

    if username not in pending.get(key, []):

        await update.message.reply_text(
            "Такої заявки немає."
        )

        return

    pending[key].remove(username)

    if not pending[key]:

        del pending[key]

    save_data()

    await update.message.reply_text(
        f"❌ Заявку {username} "
        f"на {format_date(target_date)} "
        "відхилено."
    )


# =========================================================
# ADMINOFF
# =========================================================

async def admin_day_off(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not is_admin(update):

        await update.message.reply_text(
            "У вас немає прав."
        )

        return

    if len(context.args) < 2:

        await update.message.reply_text(
            "/adminoff @username 25.08.2026"
        )

        return

    username = normalize_username(
        context.args[0]
    )

    if not employee_exists(username):

        await update.message.reply_text(
            f"{username} немає у списку."
        )

        return

    try:

        target_date = datetime.strptime(
            context.args[1],
            "%d.%m.%Y"
        ).date()

    except ValueError:

        target_date = parse_date(
            context.args[1]
        )

    if not target_date:

        await update.message.reply_text(
            "Неправильна дата."
        )

        return

    key = date_key(target_date)

    current = days_off.setdefault(
        key,
        []
    )

    if username in current:

        await update.message.reply_text(
            "У нього вже є вихідний."
        )

        return

    if len(current) >= MAX_OFF_PER_DAY:

        await update.message.reply_text(
            "На цей день вже немає місця."
        )

        return

    current.append(username)

    # Якщо була заявка — прибираємо її
    if username in pending.get(key, []):

        pending[key].remove(username)

        if not pending[key]:

            del pending[key]

    save_data()

    await update.message.reply_text(
        f"Вихідний для {username} встановлено:\n"
        f"{format_date(target_date)}"
    )


# =========================================================
# ADMINCANCEL
# =========================================================

async def admin_cancel_day_off(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not is_admin(update):

        await update.message.reply_text(
            "У вас немає прав."
        )

        return

    if len(context.args) < 2:

        await update.message.reply_text(
            "/admincancel @username 25.08.2026"
        )

        return

    username = normalize_username(
        context.args[0]
    )

    try:

        target_date = datetime.strptime(
            context.args[1],
            "%d.%m.%Y"
        ).date()

    except ValueError:

        target_date = parse_date(
            context.args[1]
        )

    if not target_date:

        await update.message.reply_text(
            "Неправильна дата."
        )

        return

    key = date_key(target_date)

    if username not in days_off.get(key, []):

        await update.message.reply_text(
            "У цього працівника немає "
            "вихідного на цю дату."
        )

        return

    days_off[key].remove(username)

    if not days_off[key]:

        del days_off[key]

    save_data()

    await update.message.reply_text(
        f"Вихідний {username} "
        f"на {format_date(target_date)} "
        "скасовано."
    )


# =========================================================
# РОЗКЛАД
# =========================================================

def build_schedule(target_date):

    off_users = get_days_off(
        target_date
    )

    work_users = get_workers(
        target_date
    )

    text = (
        f"📅 РОЗКЛАД НА "
        f"{format_date(target_date)}\n\n"
    )

    text += "🏖 ВИХІДНИЙ:\n"

    if off_users:

        for username in off_users:

            text += f"• {username}\n"

    else:

        text += "• Ніхто\n"

    text += "\n💼 ПРАЦЮЮТЬ:\n"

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

    if not is_admin(update):

        username = get_username(update)

        if not username or not employee_exists(username):

            await update.message.reply_text(
                "Ти не є працівником."
            )

            return

    target_date = today() + timedelta(
        days=1
    )

    await update.message.reply_text(
        build_schedule(target_date)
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
            "Ця команда тільки для адміністратора."
        )

        return

    await update.message.reply_text(
        build_schedule(today())
    )


# =========================================================
# АВТОМАТИЧНИЙ ЗВІТ 22:40
# =========================================================

async def send_daily_schedule(
    context: ContextTypes.DEFAULT_TYPE
):

    try:

        cleanup_old_dates()

        target_date = today() + timedelta(
            days=1
        )

        text = (
            "📢 ЩОДЕННИЙ ЗВІТ\n\n"
            + build_schedule(target_date)
        )

        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=text
        )

    except Exception as error:

        logger.error(
            f"Помилка щоденного звіту: {error}"
        )


# =========================================================
# MAIN
# =========================================================

def main():

    application = (
        Application.builder()
        .token(TOKEN)
        .build()
    )

    # Основні
    application.add_handler(
        CommandHandler("start", start)
    )

    application.add_handler(
        CommandHandler("help", help_command)
    )

    # Адмін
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
        CommandHandler(
            "approve",
            approve
        )
    )

    application.add_handler(
        CommandHandler(
            "reject",
            reject
        )
    )

    application.add_handler(
        CommandHandler(
            "today",
            today_schedule
        )
    )

    # Працівники
    application.add_handler(
        CommandHandler(
            "off",
            book_day_off
        )
    )

    application.add_handler(
        CommandHandler(
            "cancel",
            cancel_day_off
        )
    )

    application.add_handler(
        CommandHandler(
            "mydays",
            my_days
        )
    )

    application.add_handler(
        CommandHandler(
            "schedule",
            schedule
        )
    )

    # Календар
    application.add_handler(
        CommandHandler(
            "calendar",
            calendar_command
        )
    )

    # Кнопки календаря
    application.add_handler(
        CallbackQueryHandler(
            calendar_callback,
            pattern=r"^(calendar_noop|month:|day:)"
        )
    )

    application.add_handler(
        CallbackQueryHandler(
            book_callback,
            pattern=r"^book:"
        )
    )

    application.add_handler(
        CallbackQueryHandler(
            cancel_callback,
            pattern=r"^cancel:"
        )
    )

    # Автоматичний звіт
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
            "JobQueue недоступний."
        )

    print("Бот запущено...")

    application.run_polling()


# =========================================================
# ЗАПУСК
# =========================================================

if __name__ == "__main__":
    main()
