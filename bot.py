import os
import json
import logging
import calendar
from datetime import datetime, date, timedelta, time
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


# ============================================================
# НАЛАШТУВАННЯ
# ============================================================

TOKEN = os.getenv("BOT_TOKEN")

# Telegram ID адміністратора
ADMIN_ID = 1050723278

TIMEZONE = ZoneInfo("Europe/Kyiv")

DATA_FILE = "data.json"

# Максимум працівників з вихідним в один день
MAX_OFF_PER_DAY = 4

# Перші 2 місця працівник бронює автоматично
AUTO_OFF_PER_DAY = 2

# Максимум звичайних вихідних працівника
MAX_EMPLOYEE_DAYS = 6

# Працівник може зробити максимум 2 бронювання
# протягом одного календарного дня
DAILY_BOOKING_LIMIT = 2


# ============================================================
# ЛОГИ
# ============================================================

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(message)s",
    level=logging.INFO,
)

logger = logging.getLogger(__name__)


# ============================================================
# ДАНІ
# ============================================================

DEFAULT_DATA = {
    "employees": [],
    "days_off": {},
    "pending": {},
    "daily_bookings": {},
    "booking_history": {},
    "requests": {},
    "chat_ids": {},
    "absence_cases": {},
}


def load_data():
    if not os.path.exists(DATA_FILE):
        return {
            key: (
                value.copy()
                if isinstance(value, dict)
                else list(value)
            )
            for key, value in DEFAULT_DATA.items()
        }

    try:
        with open(
            DATA_FILE,
            "r",
            encoding="utf-8",
        ) as f:
            result = json.load(f)

        for key, default in DEFAULT_DATA.items():
            if key not in result:
                if isinstance(default, dict):
                    result[key] = {}
                elif isinstance(default, list):
                    result[key] = []
                else:
                    result[key] = default

        return result

    except Exception:
        logger.exception(
            "Помилка читання data.json"
        )

        return {
            key: (
                value.copy()
                if isinstance(value, dict)
                else list(value)
            )
            for key, value in DEFAULT_DATA.items()
        }


data = load_data()

employees = data["employees"]
days_off = data["days_off"]
pending = data["pending"]
daily_bookings = data["daily_bookings"]
booking_history = data["booking_history"]
requests = data["requests"]
chat_ids = data["chat_ids"]
absence_cases = data["absence_cases"]


def save_data():
    data["employees"] = employees
    data["days_off"] = days_off
    data["pending"] = pending
    data["daily_bookings"] = daily_bookings
    data["booking_history"] = booking_history
    data["requests"] = requests
    data["chat_ids"] = chat_ids
    data["absence_cases"] = absence_cases

    with open(
        DATA_FILE,
        "w",
        encoding="utf-8",
    ) as f:
        json.dump(
            data,
            f,
            ensure_ascii=False,
            indent=2,
        )


# ============================================================
# ДАТА / ЧАС
# ============================================================

def now():
    return datetime.now(TIMEZONE)


def today():
    return now().date()


def date_key(d):
    return d.isoformat()


def parse_date(value):
    if not value:
        return None

    value = value.strip()

    formats = [
        "%Y-%m-%d",
        "%d.%m.%Y",
        "%d-%m-%Y",
    ]

    for fmt in formats:
        try:
            return datetime.strptime(
                value,
                fmt,
            ).date()
        except ValueError:
            pass

    return None


def format_date(d):
    return d.strftime("%d.%m.%Y")


def month_bounds(d):
    first = d.replace(day=1)

    last = d.replace(
        day=calendar.monthrange(
            d.year,
            d.month,
        )[1]
    )

    return first, last


def month_name_uk(month):
    names = [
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
        "Грудень",
    ]

    return names[month]


# ============================================================
# USERNAME
# ============================================================

def normalize_username(value):
    value = value.strip()

    if not value.startswith("@"):
        value = "@" + value

    return value.lower()


def username_from_user(user):
    if not user:
        return None

    if not user.username:
        return None

    return normalize_username(
        user.username
    )


def remember_chat(update):
    user = update.effective_user
    chat = update.effective_chat

    if not user:
        return

    if not user.username:
        return

    if not chat:
        return

    username = username_from_user(user)

    if username:
        chat_ids[username] = chat.id
        save_data()


# ============================================================
# ПЕРЕВІРКИ
# ============================================================

def is_admin(update):
    return bool(
        update.effective_user
        and update.effective_user.id == ADMIN_ID
    )


def is_admin_query(query):
    return bool(
        query
        and query.from_user
        and query.from_user.id == ADMIN_ID
    )


def employee_exists(username):
    return username in employees


# ============================================================
# ВИХІДНІ
# ============================================================

def get_off_users(d):
    return list(
        days_off.get(
            date_key(d),
            [],
        )
    )


def get_pending_users(d):
    return list(
        pending.get(
            date_key(d),
            [],
        )
    )


def employee_off_count(username):
    return sum(
        username in users
        for users in days_off.values()
    )


def employee_pending_count(username):
    return sum(
        username in users
        for users in pending.values()
    )


# ============================================================
# ДЕННИЙ ЛІМІТ БРОНЮВАНЬ
# ============================================================

def daily_booking_key(
    username,
    booking_day=None,
):
    if booking_day is None:
        booking_day = today()

    return (
        f"{username}|"
        f"{date_key(booking_day)}"
    )


def daily_booking_count(
    username,
    booking_day=None,
):
    if booking_day is None:
        booking_day = today()

    key = daily_booking_key(
        username,
        booking_day,
    )

    # Новий формат
    value = daily_bookings.get(key)

    if value is not None:
        try:
            return int(value)
        except (
            TypeError,
            ValueError,
        ):
            return 0

    # Сумісність зі старим форматом:
    # {
    #   "2026-08-20": {
    #       "@user": 2
    #   }
    # }
    legacy = daily_bookings.get(
        date_key(booking_day),
        {},
    )

    if isinstance(
        legacy,
        dict,
    ):
        try:
            return int(
                legacy.get(
                    username,
                    0,
                )
            )
        except (
            TypeError,
            ValueError,
        ):
            return 0

    return 0


def increment_daily_booking(
    username,
    booking_day=None,
):
    if booking_day is None:
        booking_day = today()

    key = daily_booking_key(
        username,
        booking_day,
    )

    current = daily_booking_count(
        username,
        booking_day,
    )

    daily_bookings[key] = current + 1


def decrement_daily_booking(
    username,
    booking_day=None,
):
    if booking_day is None:
        booking_day = today()

    key = daily_booking_key(
        username,
        booking_day,
    )

    current = daily_booking_count(
        username,
        booking_day,
    )

    if current <= 1:
        daily_bookings.pop(
            key,
            None,
        )

        # Видаляємо також старий формат,
        # якщо він ще існує.
        legacy_key = date_key(
            booking_day
        )

        legacy = daily_bookings.get(
            legacy_key
        )

        if isinstance(
            legacy,
            dict,
        ):
            legacy.pop(
                username,
                None,
            )

            if not legacy:
                daily_bookings.pop(
                    legacy_key,
                    None,
                )

    else:
        daily_bookings[key] = current - 1


# ============================================================
# ІСТОРІЯ БРОНЮВАНЬ
#
# Потрібна для головного правила:
#
# Якщо працівник сьогодні забронював 2 вихідні,
# а потім сьогодні скасував один,
# одне бронювання повертається.
#
# Тобто після скасування він знову може
# забронювати іншу дату сьогодні.
# ============================================================

def add_booking_history(
    username,
    off_date,
    booking_day=None,
    source="employee",
):
    if booking_day is None:
        booking_day = today()

    history = booking_history.setdefault(
        username,
        [],
    )

    # Не допускаємо дублікати
    history[:] = [
        item
        for item in history
        if item.get("off_date")
        != date_key(off_date)
    ]

    history.append(
        {
            "off_date": date_key(
                off_date
            ),
            "booking_day": date_key(
                booking_day
            ),
            "source": source,
        }
    )


def remove_booking_history(
    username,
    off_date,
    restore_daily=False,
):
    history = booking_history.get(
        username,
        [],
    )

    target = date_key(off_date)

    removed = None
    remaining = []

    for item in history:
        if (
            removed is None
            and item.get("off_date")
            == target
        ):
            removed = item
        else:
            remaining.append(item)

    if remaining:
        booking_history[username] = (
            remaining
        )
    else:
        booking_history.pop(
            username,
            None,
        )

    # Саме тут повертаємо денне бронювання.
    if (
        restore_daily
        and removed
        and removed.get("source")
        == "employee"
    ):
        booking_day = parse_date(
            removed.get(
                "booking_day"
            )
        )

        if booking_day == today():
            decrement_daily_booking(
                username,
                booking_day,
            )


# ============================================================
# ДОЗВОЛЕНІ ДАТИ ДЛЯ ПРАЦІВНИКА
# ============================================================

def is_self_booking_date_allowed(d):
    current = today()

    first, last = month_bounds(
        current
    )

    # Тільки майбутня дата
    if d <= current:
        return False

    # Тільки поточний місяць
    if (
        d.year != current.year
        or d.month != current.month
    ):
        return False

    # Перший день заборонений
    if d == first:
        return False

    # Останній день заборонений
    if d == last:
        return False

    return True


# ============================================================
# ОЧИЩЕННЯ СТАРИХ ДАНИХ
# ============================================================

def cleanup_old_data():
    current = today()

    # Минулі вихідні та заявки більше не потрібні
    for storage in (
        days_off,
        pending,
    ):
        for key in list(
            storage.keys()
        ):
            d = parse_date(key)

            if (
                d is None
                or d < current
            ):
                storage.pop(
                    key,
                    None,
                )

    # Старі денні лічильники
    for key in list(
        daily_bookings.keys()
    ):
        if "|" in key:
            raw_date = key.rsplit(
                "|",
                1,
            )[1]
            d = parse_date(
                raw_date
            )
        else:
            d = parse_date(key)

        if (
            d is None
            or d
            < current - timedelta(
                days=7
            )
        ):
            daily_bookings.pop(
                key,
                None,
            )

    # Історія тільки для активних вихідних
    for username in list(
        booking_history.keys()
    ):
        valid = []

        for item in booking_history[
            username
        ]:
            d = parse_date(
                item.get(
                    "off_date"
                )
            )

            if (
                d
                and username
                in days_off.get(
                    date_key(d),
                    [],
                )
            ):
                valid.append(item)

        if valid:
            booking_history[
                username
            ] = valid
        else:
            booking_history.pop(
                username,
                None,
            )

    save_data()


# ============================================================
# СТАТИСТИКА
# ============================================================

def stats_text():
    if not employees:
        return (
            "📊 Список працівників "
            "порожній."
        )

    result = [
        "📊 ВИХІДНІ ПРАЦІВНИКІВ",
        "",
    ]

    for username in sorted(
        employees,
        key=lambda u: (
            -employee_off_count(u),
            u,
        ),
    ):
        booked = employee_off_count(
            username
        )

        waiting = (
            employee_pending_count(
                username
            )
        )

        line = (
            f"{username} — "
            f"{booked}"
        )

        if waiting:
            line += (
                f" (+{waiting} очікує)"
            )

        result.append(line)

    return "\n".join(result)


# ============================================================
# START
# ============================================================

async def start(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    remember_chat(update)

    # --------------------------------------------------------
    # АДМІН
    # --------------------------------------------------------

    if is_admin(update):
        await update.message.reply_text(
            "👑 АДМІНІСТРАТОР\n\n"

            "👥 ПРАЦІВНИКИ:\n"
            "/add @username — додати\n"
            "/remove @username — видалити\n"
            "/people — список\n"
            "/stats — статистика вихідних\n\n"

            "📅 КАЛЕНДАР:\n"
            "/calendar — календар\n"
            "/today — графік сьогодні\n"
            "/schedule — графік завтра\n\n"

            "⚙️ АДМІНСЬКІ ДІЇ:\n"
            "/adminoff @username ДАТА — додати вихідний\n"
            "/admincancel @username ДАТА — скасувати\n"
            "/absence @username — зафіксувати прогул\n"
            "/approve ID — підтвердити заявку\n"
            "/reject ID — відхилити заявку"
        )
        return

    # --------------------------------------------------------
    # ПРАЦІВНИК
    # --------------------------------------------------------

    username = username_from_user(
        update.effective_user
    )

    if (
        username
        and employee_exists(username)
    ):
        await update.message.reply_text(
            f"Привіт, {username}!\n\n"

            "📅 /calendar — календар\n"
            "🏖 /off ДАТА — забронювати вихідний\n"
            "❌ /cancel ДАТА — скасувати\n"
            "📋 /mydays — мої вихідні\n"
            "📅 /schedule — графік завтра"
        )

    else:
        await update.message.reply_text(
            "Ти ще не доданий "
            "до списку працівників."
        )


async def help_command(
    update,
    context,
):
    await start(
        update,
        context,
    )


# ============================================================
# ДОДАТИ ПРАЦІВНИКА
# ============================================================

async def add_employee(
    update,
    context,
):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Немає прав."
        )
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n"
            "/add @username"
        )
        return

    username = normalize_username(
        context.args[0]
    )

    if employee_exists(username):
        await update.message.reply_text(
            f"ℹ️ {username} вже є "
            "у списку."
        )
        return

    employees.append(username)

    save_data()

    await update.message.reply_text(
        f"✅ Працівника "
        f"{username} додано."
    )


# ============================================================
# ВИДАЛИТИ ПРАЦІВНИКА
# ============================================================

async def remove_employee(
    update,
    context,
):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Немає прав."
        )
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n"
            "/remove @username"
        )
        return

    username = normalize_username(
        context.args[0]
    )

    if not employee_exists(username):
        await update.message.reply_text(
            f"ℹ️ {username} "
            "не знайдений."
        )
        return

    employees.remove(
        username
    )

    # Вихідні / заявки
    for storage in (
        days_off,
        pending,
    ):
        for key in list(
            storage.keys()
        ):
            if username in storage[
                key
            ]:
                storage[key].remove(
                    username
                )

            if not storage[key]:
                storage.pop(
                    key,
                    None,
                )

    # Денний ліміт
    for key in list(
        daily_bookings.keys()
    ):
        if "|" in key:
            user_part = key.rsplit(
                "|",
                1,
            )[0]

            if (
                user_part
                == username
            ):
                daily_bookings.pop(
                    key,
                    None,
                )

        elif isinstance(
            daily_bookings[key],
            dict,
        ):
            daily_bookings[
                key
            ].pop(
                username,
                None,
            )

            if not daily_bookings[
                key
            ]:
                daily_bookings.pop(
                    key,
                    None,
                )

    booking_history.pop(
        username,
        None,
    )

    chat_ids.pop(
        username,
        None,
    )

    # Видаляємо заявки
    for request_id in list(
        requests.keys()
    ):
        if (
            requests[
                request_id
            ].get("username")
            == username
        ):
            requests.pop(
                request_id,
                None,
            )

    # Видаляємо справи прогулів
    for case_id in list(
        absence_cases.keys()
    ):
        if (
            absence_cases[
                case_id
            ].get("username")
            == username
        ):
            absence_cases.pop(
                case_id,
                None,
            )

    save_data()

    await update.message.reply_text(
        f"✅ {username} "
        "видалено."
    )


# ============================================================
# СПИСОК ПРАЦІВНИКІВ
# ============================================================

async def people(
    update,
    context,
):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Немає прав."
        )
        return

    if not employees:
        await update.message.reply_text(
            "👥 Список працівників "
            "порожній."
        )
        return

    text = (
        "👥 ПРАЦІВНИКИ\n\n"
    )

    for i, username in enumerate(
        employees,
        1,
    ):
        text += (
            f"{i}. {username}\n"
        )

    await update.message.reply_text(
        text
    )


# ============================================================
# СТАТИСТИКА
# ============================================================

async def stats(
    update,
    context,
):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Немає прав."
        )
        return

    await update.message.reply_text(
        stats_text()
    )


# ============================================================
# СТАТУС ДНЯ В КАЛЕНДАРІ
#
# 🟢 0/4
# 🟡 1/4
# 🟠 2/4
# 🔴 3/4
# ⚪ 4/4 / недоступна
#
# Минулі дати + сьогодні = сірі.
# Перший + останній день = сірі.
# ============================================================

def calendar_day_status(
    d,
    current_month=True,
    admin_mode=False,
):
    current = today()

    # Минулі дати та сьогодні
    if d <= current:
        return "gray"

    # Працівник не може бронювати
    # інший місяць.
    if (
        not admin_mode
        and not current_month
    ):
        return "gray"

    # Для працівника також заборонені
    # перше та останнє число поточного місяця.
    first, last = month_bounds(d)

    if d == first or d == last:
        return "gray"

    count = len(
        days_off.get(
            date_key(d),
            [],
        )
    )

    if count == 0:
        return "green"

    if count == 1:
        return "yellow"

    if count == 2:
        return "orange"

    if count == 3:
        return "red"

    return "gray"


# ============================================================
# ТЕКСТ КНОПКИ
# Число ПЕРЕД емодзі — щоб Telegram
# на телефоні не обрізав дату.
# ============================================================

def calendar_button_text(
    d,
    current_month=True,
    admin_mode=False,
):
    status = calendar_day_status(
        d,
        current_month,
        admin_mode,
    )

    icons = {
        "green": "🟢",
        "yellow": "🟡",
        "orange": "🟠",
        "red": "🔴",
        "gray": "⚪",
    }

    icon = icons.get(
        status,
        "⚪",
    )

    return (
        f"{d.day} {icon}"
    )


# ============================================================
# КАЛЕНДАР
# ============================================================

def calendar_keyboard(year, month):
    current = today()

    keyboard = [[
        InlineKeyboardButton(
            f"📅 {month_name(month)} {year}",
            callback_data="noop",
        )
    ]]

    keyboard.append([
        InlineKeyboardButton("Пн", callback_data="noop"),
        InlineKeyboardButton("Вт", callback_data="noop"),
        InlineKeyboardButton("Ср", callback_data="noop"),
        InlineKeyboardButton("Чт", callback_data="noop"),
        InlineKeyboardButton("Пт", callback_data="noop"),
        InlineKeyboardButton("Сб", callback_data="noop"),
        InlineKeyboardButton("Нд", callback_data="noop"),
    ])

    for week in calendar.Calendar(
        firstweekday=0
    ).monthdayscalendar(year, month):

        row = []

        for number in week:
            if number == 0:
                row.append(
                    InlineKeyboardButton(
                        " ",
                        callback_data="noop",
                    )
                )
                continue

            d = date(year, month, number)
            off = len(get_off_users(d))
            waiting = len(get_pending_users(d))

            if off >= 4:
                icon = "🔴"
            elif off > 0:
                icon = "🟠"
            elif waiting > 0:
                icon = "🟡"
            else:
                icon = "🟢"

            if (
                year == current.year
                and month == current.month
                and (
                    d <= current
                    or d.day == 1
                    or d == month_bounds(current)[1]
                )
            ):
                icon = "⚪"

            row.append(
                InlineKeyboardButton(
                    f"{icon}{number}",
                    callback_data=(
                        f"day:{year}:{month}:{number}"
                    ),
                )
            )

        keyboard.append(row)

    prev_month = month - 1
    prev_year = year

    if prev_month == 0:
        prev_month = 12
        prev_year -= 1

    next_month = month + 1
    next_year = year

    if next_month == 13:
        next_month = 1
        next_year += 1

    keyboard.append([
        InlineKeyboardButton(
            "◀️",
            callback_data=f"month:{prev_year}:{prev_month}",
        ),
        InlineKeyboardButton(
            "📍 Поточний",
            callback_data=f"month:{current.year}:{current.month}",
        ),
        InlineKeyboardButton(
            "▶️",
            callback_data=f"month:{next_year}:{next_month}",
        ),
    ])

    return InlineKeyboardMarkup(keyboard)


async def calendar_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    remember_chat(update)

    if not is_admin(update):
        username = username_from_user(update.effective_user)

        if not username or not employee_exists(username):
            await update.message.reply_text(
                "❌ Ти не є працівником."
            )
            return

    cleanup_old_data()

    d = today()

    await update.message.reply_text(
        "📅 КАЛЕНДАР\n\n"
        "🟢 — немає вихідних\n"
        "🟠 — є вихідні\n"
        "🟡 — є заявки\n"
        "🔴 — 4/4 місця\n"
        "⚪ — дата недоступна\n\n"
        "Натисни на дату, щоб побачити деталі.",
        reply_markup=calendar_keyboard(
            d.year,
            d.month,
        ),
    )


async def calendar_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    username = username_from_user(query.from_user)
    if username:
        chat_ids[username] = query.message.chat.id
        save_data()

    if not is_admin_query(query):
        if not username or not employee_exists(username):
            await query.answer(
                "❌ Ти не є працівником.",
                show_alert=True,
            )
            return

    if query.data == "noop":
        return

    if query.data.startswith("month:"):
        _, y, m = query.data.split(":")
        await query.edit_message_reply_markup(
            reply_markup=calendar_keyboard(
                int(y),
                int(m),
            )
        )
        return

    if query.data.startswith("day:"):
        _, y, m, day_number = query.data.split(":")
        d = date(
            int(y),
            int(m),
            int(day_number),
        )

        await show_day(
            query,
            d,
            username,
            is_admin_query(query),
        )


async def show_day(query, d, username, admin):
    off = get_off_users(d)
    waiting = get_pending_users(d)

    text = (
        f"📅 {format_date(d)}\n\n"
        f"🏖 ВИХІДНИЙ: {len(off)}/{MAX_OFF_PER_DAY}\n"
    )

    if off:
        text += "\n".join(f"• {u}" for u in off)
    else:
        text += "• Ніхто"

    if waiting:
        text += (
            "\n\n⏳ ОЧІКУЮТЬ РІШЕННЯ:\n"
            + "\n".join(f"• {u}" for u in waiting)
        )

    keyboard = []

    if admin:
        keyboard.append([
            InlineKeyboardButton(
                "◀️ До календаря",
                callback_data=f"month:{d.year}:{d.month}",
            )
        ])

        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
        )
        return

    # Кнопки працівника.
    if username in off:
        keyboard.append([
            InlineKeyboardButton(
                "❌ Скасувати мій вихідний",
                callback_data=f"cancel:{date_key(d)}",
            )
        ])

    elif username in waiting:
        keyboard.append([
            InlineKeyboardButton(
                "❌ Скасувати заявку",
                callback_data=f"cancel:{date_key(d)}",
            )
        ])

    elif (
        d > today()
        and len(off) < MAX_OFF_PER_DAY
        and employee_off_count(username) < MAX_EMPLOYEE_DAYS
        and daily_booking_count(username) < DAILY_BOOKING_LIMIT
        and is_self_booking_date_allowed(d)
    ):
        if len(off) < AUTO_OFF_PER_DAY:
            button_text = "🏖 Забронювати"
        else:
            button_text = "📩 Подати заявку адміну"

        keyboard.append([
            InlineKeyboardButton(
                button_text,
                callback_data=f"book:{date_key(d)}",
            )
        ])

    # Причини недоступності.
    if d <= today():
        text += "\n\n⚪ Ця дата вже минула або сьогодні."
    elif (
        d.year != today().year
        or d.month != today().month
    ):
        text += (
            "\n\n⚪ Самостійне бронювання можливе "
            "лише в поточному місяці."
        )
    elif d.day == 1 or d == month_bounds(today())[1]:
        text += "\n\n⚪ Ця дата заборонена правилами."
    elif len(off) >= MAX_OFF_PER_DAY:
        text += "\n\n🔴 На цю дату вже 4/4."
    elif employee_off_count(username) >= MAX_EMPLOYEE_DAYS:
        text += (
            "\n\n⚠️ У тебе вже 6 вихідних. "
            "Додаткові — тільки через адміна."
        )
    elif daily_booking_count(username) >= DAILY_BOOKING_LIMIT:
        text += (
            "\n\n⚠️ Сьогодні вже використано 2 бронювання. "
            "Нові будуть доступні після 00:00."
        )
    elif len(off) >= AUTO_OFF_PER_DAY:
        text += (
            "\n\nℹ️ Перші 2 місця зайняті. "
            "Третє/четверте місце потребує рішення адміна."
        )

    keyboard.append([
        InlineKeyboardButton(
            "◀️ До календаря",
            callback_data=f"month:{d.year}:{d.month}",
        )
    ])

    await query.edit_message_text(
        text,
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


    # --------------------------------------------------------
    # Навігація
    # --------------------------------------------------------

    previous_month = (
        date(
            year,
            month,
            1,
        )
        - timedelta(days=1)
    )

    next_month = (
        date(
            year,
            month,
            calendar.monthrange(
                year,
                month,
            )[1],
        )
        + timedelta(days=1)
    )

    keyboard.append([
        InlineKeyboardButton(
            "◀️",
            callback_data=(
                f"month:"
                f"{previous_month.year}:"
                f"{previous_month.month}"
            ),
        ),
        InlineKeyboardButton(
            "📍 Поточний",
            callback_data=(
                f"month:"
                f"{current.year}:"
                f"{current.month}"
            ),
        ),
        InlineKeyboardButton(
            "▶️",
            callback_data=(
                f"month:"
                f"{next_month.year}:"
                f"{next_month.month}"
            ),
        ),
    ])

    return InlineKeyboardMarkup(
        keyboard
    )


# ============================================================
# КОМАНДА КАЛЕНДАРЯ
# ============================================================

async def calendar_command(
    update,
    context,
):
    remember_chat(update)

    username = username_from_user(
        update.effective_user
    )

    admin_mode = is_admin(
        update
    )

    if (
        not admin_mode
        and (
            not username
            or not employee_exists(
                username
            )
        )
    ):
        await update.message.reply_text(
            "❌ Ти не є працівником."
        )
        return

    current = today()

    await update.message.reply_text(
        "📅 КАЛЕНДАР ВИХІДНИХ\n\n"
        "🟢 — 0/4, всі місця вільні\n"
        "🟡 — 1/4, зайняте 1 місце\n"
        "🟠 — 2/4, зайнято 2 місця\n"
        "🔴 — 3/4, зайнято 3 місця\n"
        "⚪ — недоступна дата / 4/4",
        reply_markup=calendar_keyboard(
            current.year,
            current.month,
            admin_mode,
        ),
    )


# ============================================================
# КНОПКИ ДНЯ
# ============================================================

def day_keyboard(
    d,
    username,
    admin_mode=False,
):
    key = date_key(d)

    off = days_off.get(
        key,
        [],
    )

    waiting = pending.get(
        key,
        [],
    )

    keyboard = []

    # --------------------------------------------------------
    # ПРАЦІВНИК
    # --------------------------------------------------------

    if (
        not admin_mode
        and username
    ):

        # Вже заброньований
        if username in off:

            if d > today():
                keyboard.append([
                    InlineKeyboardButton(
                        "❌ Скасувати мій вихідний",
                        callback_data=(
                            f"cancel:{key}"
                        ),
                    )
                ])

        # Є заявка
        elif username in waiting:

            keyboard.append([
                InlineKeyboardButton(
                    "❌ Скасувати заявку",
                    callback_data=(
                        f"cancel:{key}"
                    ),
                )
            ])

        # Можна бронювати
        elif is_self_booking_date_allowed(
            d
        ):

            if (
                employee_off_count(
                    username
                )
                < MAX_EMPLOYEE_DAYS
                and daily_booking_count(
                    username
                )
                < DAILY_BOOKING_LIMIT
                and len(off)
                < MAX_OFF_PER_DAY
            ):

                if (
                    len(off)
                    < AUTO_OFF_PER_DAY
                ):
                    button_text = (
                        "🏖 Забронювати"
                    )
                else:
                    button_text = (
                        "📩 Подати заявку адміну"
                    )

                keyboard.append([
                    InlineKeyboardButton(
                        button_text,
                        callback_data=(
                            f"book:{key}"
                        ),
                    )
                ])

    # --------------------------------------------------------
    # НАЗАД
    # --------------------------------------------------------

    keyboard.append([
        InlineKeyboardButton(
            "◀️ До календаря",
            callback_data=(
                f"month:"
                f"{d.year}:"
                f"{d.month}"
            ),
        )
    ])

    return InlineKeyboardMarkup(
        keyboard
    )


# ============================================================
# ПОКАЗ ДНЯ
# ============================================================

async def show_day(
    query,
    d,
    username,
    admin_mode=False,
):
    off = get_off_users(d)

    pending_users = (
        get_pending_users(d)
    )

    working = [
        user
        for user in employees
        if user not in off
    ]

    text = (
        f"📅 ГРАФІК НА "
        f"{format_date(d)}\n\n"

        "🏖 ВИХІДНИЙ:\n"
    )

    if off:
        text += "\n".join(
            f"• {u}"
            for u in off
        )
    else:
        text += "• Ніхто"

    text += (
        "\n\n⏳ ОЧІКУЮТЬ АДМІНА:\n"
    )

    if pending_users:
        text += "\n".join(
            f"• {u}"
            for u in pending_users
        )
    else:
        text += "• Немає"

    text += (
        "\n\n💼 В РОБОТІ:\n"
    )

    if working:
        text += "\n".join(
            f"• {u}"
            for u in working
        )
    else:
        text += "• Ніхто"

    if (
        not admin_mode
        and username
    ):
        text += (
            "\n\n📊 Твої вихідні: "
            f"{employee_off_count(username)}"
            f"/{MAX_EMPLOYEE_DAYS}"
            "\n📌 Сьогоднішні бронювання: "
            f"{daily_booking_count(username)}"
            f"/{DAILY_BOOKING_LIMIT}"
        )

    await query.edit_message_text(
        text,
        reply_markup=day_keyboard(
            d,
            username,
            admin_mode,
        ),
    )


# ============================================================
# CALLBACK КАЛЕНДАРЯ
# ============================================================

async def calendar_callback(
    update,
    context,
):
    query = update.callback_query

    username = username_from_user(
        query.from_user
    )

    admin_mode = is_admin_query(
        query
    )

    if (
        not admin_mode
        and (
            not username
            or not employee_exists(
                username
            )
        )
    ):
        await query.answer(
            "❌ Ти не є працівником.",
            show_alert=True,
        )
        return

    await query.answer()

    value = query.data or ""

    # --------------------------------------------------------
    # Порожня кнопка
    # --------------------------------------------------------

    if value == "noop":
        return

    # --------------------------------------------------------
    # МІСЯЦЬ
    # --------------------------------------------------------

    if value.startswith(
        "month:"
    ):
        try:
            _, year, month = (
                value.split(":")
            )

            year = int(year)
            month = int(month)

            await query.edit_message_text(
                "📅 КАЛЕНДАР ВИХІДНИХ\n\n"
                "🟢 — 0/4\n"
                "🟡 — 1/4\n"
                "🟠 — 2/4\n"
                "🔴 — 3/4\n"
                "⚪ — недоступна / 4/4",
                reply_markup=calendar_keyboard(
                    year,
                    month,
                    admin_mode,
                ),
            )

        except Exception:
            await query.edit_message_text(
                "❌ Помилка календаря."
            )

        return

    # --------------------------------------------------------
    # ДЕНЬ
    # --------------------------------------------------------

    if value.startswith(
        "day:"
    ):
        try:
            _, year, month, day_number = (
                value.split(":")
            )

            d = date(
                int(year),
                int(month),
                int(day_number),
            )

        except Exception:
            await query.answer(
                "❌ Помилка дати.",
                show_alert=True,
            )
            return

        await show_day(
            query,
            d,
            username,
            admin_mode,
        )


# ============================================================
# БРОНЮВАННЯ
# ============================================================

async def book_for_employee(
    username,
    d,
    context,
):
    current = today()

    # --------------------------------------------------------
    # Тільки майбутня дата поточного місяця
    # --------------------------------------------------------

    if not is_self_booking_date_allowed(
        d
    ):
        return (
            False,
            "❌ Працівники можуть "
            "бронювати тільки майбутні "
            "дати поточного місяця.\n\n"
            "Перший і останній день "
            "місяця недоступні."
        )

    key = date_key(d)

    off = days_off.setdefault(
        key,
        [],
    )

    waiting = pending.setdefault(
        key,
        [],
    )

    # --------------------------------------------------------
    # Вже є вихідний
    # --------------------------------------------------------

    if username in off:
        return (
            False,
            f"ℹ️ {format_date(d)} "
            "вже заброньовано."
        )

    # --------------------------------------------------------
    # Вже є заявка
    # --------------------------------------------------------

    if username in waiting:
        return (
            False,
            f"⏳ Заявка на "
            f"{format_date(d)} "
            "вже очікує рішення."
        )

    # --------------------------------------------------------
    # Максимум 6
    # --------------------------------------------------------

    if (
        employee_off_count(
            username
        )
        >= MAX_EMPLOYEE_DAYS
    ):
        return (
            False,
            "❌ У тебе вже 6 "
            "заброньованих вихідних.\n\n"
            "Додатковий вихідний може "
            "призначити тільки адміністратор."
        )

    # --------------------------------------------------------
    # Максимум 2 бронювання за сьогодні
    #
    # Після скасування бронювання,
    # зробленого сьогодні, цей лічильник
    # зменшується.
    # --------------------------------------------------------

    current_daily_count = (
        daily_booking_count(
            username,
            current,
        )
    )

    if (
        current_daily_count
        >= DAILY_BOOKING_LIMIT
    ):
        return (
            False,
            "❌ Сьогодні ти вже "
            "використав 2 бронювання.\n\n"
            "Нові бронювання будуть "
            "доступні після 00:00."
        )

    # --------------------------------------------------------
    # Максимум 4 працівники на дату
    # --------------------------------------------------------

    if (
        len(off)
        >= MAX_OFF_PER_DAY
    ):
        return (
            False,
            "❌ На цю дату вже 4/4 "
            "працівники."
        )

    # --------------------------------------------------------
    # Перші 2 — автоматично
    # --------------------------------------------------------

    if (
        len(off)
        < AUTO_OFF_PER_DAY
    ):
        off.append(
            username
        )

        increment_daily_booking(
            username,
            current,
        )

        add_booking_history(
            username,
            d,
            current,
            "employee",
        )

        save_data()

        return (
            True,
            "✅ Вихідний "
            "заброньовано!\n\n"
            f"Дата: {format_date(d)}\n"
            f"Твої вихідні: "
            f"{employee_off_count(username)}"
            f"/{MAX_EMPLOYEE_DAYS}\n"
            f"Сьогоднішні бронювання: "
            f"{daily_booking_count(username)}"
            f"/{DAILY_BOOKING_LIMIT}"
        )

    # --------------------------------------------------------
    # 3-й та 4-й — заявка адміну
    # --------------------------------------------------------

    request_id = (
        datetime.now(
            TIMEZONE
        ).strftime(
            "REQ-%Y%m%d-%H%M%S-%f"
        )
    )

    requests[
        request_id
    ] = {
        "username": username,
        "date": key,
        "created_at": now().isoformat(),
        "status": "pending",
        "source": "employee",
    }

    pending[key].append(
        username
    )

    save_data()

    booked = employee_off_count(
        username
    )

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "✅ Підтвердити",
                callback_data=(
                    f"approve:"
                    f"{request_id}"
                ),
            ),
            InlineKeyboardButton(
                "❌ Відхилити",
                callback_data=(
                    f"reject:"
                    f"{request_id}"
                ),
            ),
        ]
    ])

    try:
        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=(
                "🔔 НОВА ЗАЯВКА "
                "НА ВИХІДНИЙ\n\n"

                f"Працівник: "
                f"{username}\n"

                f"Дата: "
                f"{format_date(d)}\n"

                f"Заброньовано: "
                f"{booked}/"
                f"{MAX_EMPLOYEE_DAYS}\n"

                f"Очікує заявок: "
                f"{employee_pending_count(username)}\n\n"

                f"ID: {request_id}"
            ),
            reply_markup=keyboard,
        )

    except Exception:
        logger.exception(
            "Не вдалося надіслати "
            "заявку адміну"
        )

    return (
        True,
        "⏳ Заявку відправлено "
        "адміністратору.\n\n"
        f"Дата: {format_date(d)}\n"
        f"Заброньовано: "
        f"{booked}/"
        f"{MAX_EMPLOYEE_DAYS}\n"
        "Це місце потребує "
        "рішення адміністратора."
    )


# ============================================================
# CALLBACK БРОНЮВАННЯ
# ============================================================

async def book_callback(
    update,
    context,
):
    query = update.callback_query

    username = username_from_user(
        query.from_user
    )

    if username:
        chat_ids[username] = (
            query.message.chat.id
        )
        save_data()

    if is_admin_query(query):
        await query.answer(
            "Адмін не бронює "
            "вихідні як працівник.",
            show_alert=True,
        )
        return

    if (
        not username
        or not employee_exists(
            username
        )
    ):
        await query.answer(
            "❌ Ти не є працівником.",
            show_alert=True,
        )
        return

    _, value = (
        query.data.split(
            ":",
            1,
        )
    )

    d = parse_date(value)

    if not d:
        await query.answer(
            "❌ Помилка дати.",
            show_alert=True,
        )
        return

    ok, message = (
        await book_for_employee(
            username,
            d,
            context,
        )
    )

    await query.answer(
        "Готово!"
        if ok
        else message,
        show_alert=True,
    )

    await show_day(
        query,
        d,
        username,
        False,
    )


# ============================================================
# /OFF
# ============================================================

async def off_command(
    update,
    context,
):
    remember_chat(update)

    username = username_from_user(
        update.effective_user
    )

    if (
        not username
        or not employee_exists(
            username
        )
    ):
        await update.message.reply_text(
            "❌ Ти не є працівником."
        )
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n"
            "/off 25.08.2026"
        )
        return

    d = parse_date(
        context.args[0]
    )

    if not d:
        await update.message.reply_text(
            "❌ Неправильний "
            "формат дати."
        )
        return

    ok, message = (
        await book_for_employee(
            username,
            d,
            context,
        )
    )

    await update.message.reply_text(
        message
    )


# ============================================================
# СКАСУВАННЯ ПРАЦІВНИКОМ
# ============================================================

def cancel_employee_day(
    username,
    d,
    restore_today_booking=True,
):
    key = date_key(d)

    changed = False

    # --------------------------------------------------------
    # Активний вихідний
    # --------------------------------------------------------

    if username in days_off.get(
        key,
        [],
    ):
        days_off[key].remove(
            username
        )

        if not days_off[key]:
            days_off.pop(
                key,
                None,
            )

        changed = True

        # Якщо це бронювання,
        # зроблене сьогодні працівником,
        # повертаємо 1 денне бронювання.
        remove_booking_history(
            username,
            d,
            restore_daily=(
                restore_today_booking
            ),
        )

    # --------------------------------------------------------
    # Очікуюча заявка
    # --------------------------------------------------------

    elif username in pending.get(
        key,
        [],
    ):
        pending[key].remove(
            username
        )

        if not pending[key]:
            pending.pop(
                key,
                None,
            )

        for request_id in list(
            requests.keys()
        ):
            req = requests[
                request_id
            ]

            if (
                req.get(
                    "username"
                )
                == username
                and req.get(
                    "date"
                )
                == key
                and req.get(
                    "status"
                )
                == "pending"
            ):
                req[
                    "status"
                ] = "cancelled"

        changed = True

    if changed:
        save_data()

    return changed


# ============================================================
# /CANCEL
# ============================================================

async def cancel_command(
    update,
    context,
):
    remember_chat(update)

    username = username_from_user(
        update.effective_user
    )

    if (
        not username
        or not employee_exists(
            username
        )
    ):
        await update.message.reply_text(
            "❌ Ти не є працівником."
        )
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n"
            "/cancel 25.08.2026"
        )
        return

    d = parse_date(
        context.args[0]
    )

    if not d:
        await update.message.reply_text(
            "❌ Неправильна дата."
        )
        return

    changed = cancel_employee_day(
        username,
        d,
        True,
    )

    if changed:
        await update.message.reply_text(
            "✅ Вихідний скасовано.\n\n"
            "Якщо це бронювання було "
            "зроблене сьогодні, одне "
            "денне бронювання повернуто.\n\n"
            "Тепер ти можеш одразу "
            "забронювати іншу дату."
        )
    else:
        await update.message.reply_text(
            "ℹ️ На цю дату немає "
            "твого активного вихідного "
            "або заявки."
        )


# ============================================================
# CALLBACK СКАСУВАННЯ
# ============================================================

async def cancel_callback(
    update,
    context,
):
    query = update.callback_query

    username = username_from_user(
        query.from_user
    )

    if (
        not username
        or not employee_exists(
            username
        )
    ):
        await query.answer(
            "❌ Ти не є працівником.",
            show_alert=True,
        )
        return

    _, value = (
        query.data.split(
            ":",
            1,
        )
    )

    d = parse_date(value)

    if not d:
        await query.answer(
            "❌ Помилка дати.",
            show_alert=True,
        )
        return

    changed = cancel_employee_day(
        username,
        d,
        True,
    )

    if changed:
        await query.answer(
            "✅ Скасовано. Якщо "
            "вихідний був заброньований "
            "сьогодні, ліміт бронювань "
            "повернуто.",
            show_alert=True,
        )
    else:
        await query.answer(
            "ℹ️ Нічого скасовувати.",
            show_alert=True,
        )

    await show_day(
        query,
        d,
        username,
        False,
    )


# ============================================================
# МОЇ ВИХІДНІ
# ============================================================

async def mydays(
    update,
    context,
):
    remember_chat(update)

    username = username_from_user(
        update.effective_user
    )

    if (
        not username
        or not employee_exists(
            username
        )
    ):
        await update.message.reply_text(
            "❌ Ти не є працівником."
        )
        return

    booked = []

    for key, users in (
        days_off.items()
    ):
        if username in users:
            d = parse_date(key)

            if (
                d
                and d >= today()
            ):
                booked.append(d)

    waiting = []

    for key, users in (
        pending.items()
    ):
        if username in users:
            d = parse_date(key)

            if (
                d
                and d >= today()
            ):
                waiting.append(d)

    booked.sort()
    waiting.sort()

    text = (
        "📋 МОЇ ВИХІДНІ\n\n"
        f"Заброньовано: "
        f"{len(booked)}/"
        f"{MAX_EMPLOYEE_DAYS}\n"
        f"Сьогодні використано: "
        f"{daily_booking_count(username)}/"
        f"{DAILY_BOOKING_LIMIT}\n"
    )

    if booked:
        text += (
            "\n🏖 Заброньовані:\n"
        )

        text += "\n".join(
            f"• {format_date(d)}"
            for d in booked
        )

    else:
        text += (
            "\n🏖 Немає."
        )

    if waiting:
        text += (
            "\n\n⏳ Очікують адміна:\n"
        )

        text += "\n".join(
            f"• {format_date(d)}"
            for d in waiting
        )

    await update.message.reply_text(
        text
    )


# ============================================================
# АДМІН: ДОДАТИ ВИХІДНИЙ
# ============================================================

async def adminoff(
    update,
    context,
):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Немає прав."
        )
        return

    if len(context.args) < 2:
        await update.message.reply_text(
            "Формат:\n"
            "/adminoff @username "
            "25.08.2026"
        )
        return

    username = normalize_username(
        context.args[0]
    )

    d = parse_date(
        context.args[1]
    )

    if not d:
        await update.message.reply_text(
            "❌ Неправильна дата."
        )
        return

    if not employee_exists(
        username
    ):
        await update.message.reply_text(
            f"❌ {username} "
            "не є працівником."
        )
        return

    key = date_key(d)

    off = days_off.setdefault(
        key,
        [],
    )

    if username in off:
        await update.message.reply_text(
            "ℹ️ Цей працівник "
            "вже має вихідний."
        )
        return

    if len(off) >= MAX_OFF_PER_DAY:
        await update.message.reply_text(
            "❌ На цю дату вже 4/4."
        )
        return

    off.append(username)

    if username in pending.get(
        key,
        [],
    ):
        pending[key].remove(
            username
        )

        if not pending[key]:
            pending.pop(
                key,
                None,
            )

    add_booking_history(
        username,
        d,
        today(),
        "admin",
    )

    save_data()

    await update.message.reply_text(
        "✅ Адмін додав вихідний.\n\n"
        f"{username} — "
        f"{format_date(d)}\n"
        f"Всього: "
        f"{employee_off_count(username)}"
    )


# ============================================================
# АДМІН: СКАСУВАТИ ВИХІДНИЙ
# ============================================================

async def admincancel(
    update,
    context,
):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Немає прав."
        )
        return

    if len(context.args) < 2:
        await update.message.reply_text(
            "Формат:\n"
            "/admincancel @username "
            "25.08.2026"
        )
        return

    username = normalize_username(
        context.args[0]
    )

    d = parse_date(
        context.args[1]
    )

    if not d:
        await update.message.reply_text(
            "❌ Неправильна дата."
        )
        return

    key = date_key(d)

    if username not in days_off.get(
        key,
        [],
    ):
        await update.message.reply_text(
            "ℹ️ Вихідного на цю "
            "дату немає."
        )
        return

    days_off[key].remove(
        username
    )

    if not days_off[key]:
        days_off.pop(
            key,
            None,
        )

    # Адмінське скасування НЕ повертає
    # працівнику сьогоднішній ліміт.
    remove_booking_history(
        username,
        d,
        restore_daily=False,
    )

    save_data()

    await update.message.reply_text(
        "✅ Вихідний скасовано.\n\n"
        f"{username} — "
        f"{format_date(d)}"
    )


# ============================================================
# ПІДТВЕРДЖЕННЯ ЗАЯВКИ
# ============================================================

async def approve_callback(
    update,
    context,
):
    query = update.callback_query

    if not is_admin_query(
        query
    ):
        await query.answer(
            "❌ Тільки адміністратор.",
            show_alert=True,
        )
        return

    await query.answer()

    request_id = (
        query.data.split(
            ":",
            1,
        )[1]
    )

    req = requests.get(
        request_id
    )

    if (
        not req
        or req.get(
            "status"
        )
        != "pending"
    ):
        await query.edit_message_text(
            "ℹ️ Заявка вже "
            "оброблена."
        )
        return

    username = req[
        "username"
    ]

    d = parse_date(
        req["date"]
    )

    if not d:
        await query.edit_message_text(
            "❌ Помилка дати."
        )
        return

    key = date_key(d)

    off = days_off.setdefault(
        key,
        [],
    )

    if len(off) >= MAX_OFF_PER_DAY:
        await query.edit_message_text(
            "❌ На цю дату вже 4/4."
        )
        return

    if username not in off:
        off.append(username)

    if username in pending.get(
        key,
        [],
    ):
        pending[key].remove(
            username
        )

        if not pending[key]:
            pending.pop(
                key,
                None,
            )

    req["status"] = (
        "approved"
    )

    add_booking_history(
        username,
        d,
        today(),
        "admin",
    )

    save_data()

    await query.edit_message_text(
        "✅ ЗАЯВКУ "
        "ПІДТВЕРДЖЕНО\n\n"
        f"Працівник: "
        f"{username}\n"
        f"Дата: "
        f"{format_date(d)}\n"
        f"Всього вихідних: "
        f"{employee_off_count(username)}"
    )

    chat_id = chat_ids.get(
        username
    )

    if chat_id:
        try:
            await context.bot.send_message(
                chat_id=chat_id,
                text=(
                    "✅ Адміністратор "
                    "підтвердив твій "
                    "вихідний.\n\n"
                    f"Дата: "
                    f"{format_date(d)}"
                ),
            )
        except Exception:
            logger.exception(
                "Помилка повідомлення "
                "працівнику"
            )


# ============================================================
# ВІДХИЛЕННЯ ЗАЯВКИ
# ============================================================

async def reject_callback(
    update,
    context,
):
    query = update.callback_query

    if not is_admin_query(
        query
    ):
        await query.answer(
            "❌ Тільки адміністратор.",
            show_alert=True,
        )
        return

    await query.answer()

    request_id = (
        query.data.split(
            ":",
            1,
        )[1]
    )

    req = requests.get(
        request_id
    )

    if (
        not req
        or req.get(
            "status"
        )
        != "pending"
    ):
        await query.edit_message_text(
            "ℹ️ Заявка вже "
            "оброблена."
        )
        return

    username = req[
        "username"
    ]

    d = parse_date(
        req["date"]
    )

    key = date_key(d)

    if username in pending.get(
        key,
        [],
    ):
        pending[key].remove(
            username
        )

        if not pending[key]:
            pending.pop(
                key,
                None,
            )

    req["status"] = (
        "rejected"
    )

    save_data()

    await query.edit_message_text(
        "❌ ЗАЯВКУ "
        "ВІДХИЛЕНО\n\n"
        f"Працівник: "
        f"{username}\n"
        f"Дата: "
        f"{format_date(d)}"
    )

    chat_id = chat_ids.get(
        username
    )

    if chat_id:
        try:
            await context.bot.send_message(
                chat_id=chat_id,
                text=(
                    "❌ Адміністратор "
                    "відхилив заявку "
                    "на вихідний.\n\n"
                    f"Дата: "
                    f"{format_date(d)}"
                ),
            )
        except Exception:
            logger.exception(
                "Помилка повідомлення "
                "працівнику"
            )


# ============================================================
# /APPROVE ID
# ============================================================

async def approve_command(
    update,
    context,
):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Немає прав."
        )
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n"
            "/approve ID"
        )
        return

    request_id = (
        context.args[0]
    )

    req = requests.get(
        request_id
    )

    if (
        not req
        or req.get(
            "status"
        )
        != "pending"
    ):
        await update.message.reply_text(
            "❌ Активної заявки "
            "з таким ID немає."
        )
        return

    username = req[
        "username"
    ]

    d = parse_date(
        req["date"]
    )

    key = date_key(d)

    off = days_off.setdefault(
        key,
        [],
    )

    if len(off) >= MAX_OFF_PER_DAY:
        await update.message.reply_text(
            "❌ На цю дату вже 4/4."
        )
        return

    if username not in off:
        off.append(username)

    if username in pending.get(
        key,
        [],
    ):
        pending[key].remove(
            username
        )

        if not pending[key]:
            pending.pop(
                key,
                None,
            )

    req["status"] = (
        "approved"
    )

    add_booking_history(
        username,
        d,
        today(),
        "admin",
    )

    save_data()

    await update.message.reply_text(
        "✅ Заявку підтверджено.\n\n"
        f"{username} — "
        f"{format_date(d)}\n"
        f"Всього вихідних: "
        f"{employee_off_count(username)}"
    )


# ============================================================
# /REJECT ID
# ============================================================

async def reject_command(
    update,
    context,
):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Немає прав."
        )
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n"
            "/reject ID"
        )
        return

    request_id = (
        context.args[0]
    )

    req = requests.get(
        request_id
    )

    if (
        not req
        or req.get(
            "status"
        )
        != "pending"
    ):
        await update.message.reply_text(
            "❌ Активної заявки "
            "з таким ID немає."
        )
        return

    username = req[
        "username"
    ]

    d = parse_date(
        req["date"]
    )

    key = date_key(d)

    if username in pending.get(
        key,
        [],
    ):
        pending[key].remove(
            username
        )

        if not pending[key]:
            pending.pop(
                key,
                None,
            )

    req["status"] = (
        "rejected"
    )

    save_data()

    await update.message.reply_text(
        "❌ Заявку відхилено.\n\n"
        f"{username} — "
        f"{format_date(d)}"
    )


# ============================================================
# ПРОГУЛ
#
# АДМІН:
# /absence @username
#
# Адмін тільки фіксує прогул.
#
# Працівник САМ отримує повідомлення
# і САМ вибирає майбутній вихідний,
# який буде скасовано.
# ============================================================

async def absence(
    update,
    context,
):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Немає прав."
        )
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n"
            "/absence @username"
        )
        return

    username = normalize_username(
        context.args[0]
    )

    if not employee_exists(
        username
    ):
        await update.message.reply_text(
            f"❌ {username} "
            "не є працівником."
        )
        return

    future_days = []

    for key, users in (
        days_off.items()
    ):
        if username not in users:
            continue

        d = parse_date(key)

        if (
            d
            and d > today()
        ):
            future_days.append(d)

    future_days.sort()

    if not future_days:
        await update.message.reply_text(
            f"⚠️ У {username} "
            "немає майбутніх "
            "вихідних для скасування."
        )
        return

    case_id = (
        "ABS-"
        + datetime.now(
            TIMEZONE
        ).strftime(
            "%Y%m%d%H%M%S%f"
        )
    )

    absence_cases[
        case_id
    ] = {
        "username": username,
        "created_at": now().isoformat(),
        "status": "waiting_employee",
    }

    save_data()

    keyboard = []

    for d in future_days:
        keyboard.append([
            InlineKeyboardButton(
                (
                    f"❌ "
                    f"{format_date(d)}"
                ),
                callback_data=(
                    f"absence_select:"
                    f"{case_id}:"
                    f"{date_key(d)}"
                ),
            )
        ])

    chat_id = chat_ids.get(
        username
    )

    # Якщо працівник ще не відкривав
    # бота, Telegram не дозволить
    # боту написати йому першим.
    if not chat_id:
        await update.message.reply_text(
            "⚠️ Прогул створено, "
            "але бот не знає chat_id "
            "працівника.\n\n"
            f"{username} має спочатку "
            "відкрити бота та натиснути "
            "/start."
        )
        return

    try:
        await context.bot.send_message(
            chat_id=chat_id,
            text=(
                "⚠️ ПРОПУСК "
                "РОБОЧОЇ ЗМІНИ\n\n"

                "Адміністратор "
                "зафіксував твій прогул.\n\n"

                "За пропуск робочої "
                "зміни без вихідного "
                "буде скасовано один "
                "із твоїх майбутніх "
                "вихідних.\n\n"

                "⬇️ Обери САМ, який "
                "саме майбутній "
                "вихідний скасувати:"
            ),
            reply_markup=(
                InlineKeyboardMarkup(
                    keyboard
                )
            ),
        )

        await update.message.reply_text(
            f"⚠️ Прогул {username} "
            "зафіксовано.\n\n"
            "Працівнику надіслано "
            "повідомлення для "
            "самостійного вибору "
            "вихідного."
        )

    except Exception:
        logger.exception(
            "Не вдалося повідомити "
            "працівника"
        )

        await update.message.reply_text(
            "❌ Не вдалося надіслати "
            "повідомлення працівнику."
        )


# ============================================================
# ПРАЦІВНИК ВИБИРАЄ ВИХІДНИЙ
# ПІСЛЯ ПРОГУЛУ
# ============================================================

async def absence_select_callback(
    update,
    context,
):
    query = update.callback_query

    username = username_from_user(
        query.from_user
    )

    if (
        not username
        or not employee_exists(
            username
        )
    ):
        await query.answer(
            "❌ Ти не є працівником.",
            show_alert=True,
        )
        return

    parts = query.data.split(
        ":",
        2,
    )

    if len(parts) != 3:
        await query.answer(
            "❌ Помилка.",
            show_alert=True,
        )
        return

    _,
    case_id,
    raw_date = parts

    case = absence_cases.get(
        case_id
    )

    if (
        not case
        or case.get(
            "status"
        )
        != "waiting_employee"
    ):
        await query.answer(
            "ℹ️ Цей прогул вже "
            "оброблено.",
            show_alert=True,
        )
        return

    if (
        case.get(
            "username"
        )
        != username
    ):
        await query.answer(
            "❌ Це не твоя заявка.",
            show_alert=True,
        )
        return

    d = parse_date(
        raw_date
    )

    if (
        not d
        or d <= today()
        or username
        not in days_off.get(
            date_key(d),
            [],
        )
    ):
        await query.answer(
            "❌ Цей вихідний "
            "вже недоступний.",
            show_alert=True,
        )
        return

    key = date_key(d)

    days_off[key].remove(
        username
    )

    if not days_off[key]:
        days_off.pop(
            key,
            None,
        )

    # ВАЖЛИВО:
    # після прогулу ліміт НЕ повертаємо.
    remove_booking_history(
        username,
        d,
        restore_daily=False,
    )

    case["status"] = (
        "completed"
    )

    case["cancelled_date"] = (
        key
    )

    case["completed_at"] = (
        now().isoformat()
    )

    save_data()

    await query.edit_message_text(
        "⚠️ ПРОГУЛ "
        "ЗАФІКСОВАНО\n\n"

        "Ти сам обрав вихідний, "
        "який буде скасовано.\n\n"

        f"Скасовано: "
        f"{format_date(d)}\n\n"

        "Твої інші вихідні "
        "не змінені."
    )

    try:
        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=(
                "⚠️ ПРОГУЛ "
                "ОБРОБЛЕНО\n\n"

                f"Працівник: "
                f"{username}\n"

                f"Скасований вихідний: "
                f"{format_date(d)}"
            ),
        )
    except Exception:
        logger.exception(
            "Не вдалося повідомити адміна"
        )


# ============================================================
# ГРАФІК
# ============================================================

def schedule_text(d):
    off = get_off_users(d)

    working = [
        username
        for username in employees
        if username not in off
    ]

    text = (
        f"📅 ГРАФІК НА "
        f"{format_date(d)}\n\n"

        "🏖 ВИХІДНИЙ:\n"
    )

    if off:
        text += "\n".join(
            f"• {u}"
            for u in off
        )
    else:
        text += "• Ніхто"

    text += (
        "\n\n💼 В РОБОТІ:\n"
    )

    if working:
        text += "\n".join(
            f"• {u}"
            for u in working
        )
    else:
        text += "• Ніхто"

    return text


async def schedule(
    update,
    context,
):
    remember_chat(update)

    if not is_admin(update):
        username = username_from_user(
            update.effective_user
        )

        if (
            not username
            or not employee_exists(
                username
            )
        ):
            await update.message.reply_text(
                "❌ Ти не є працівником."
            )
            return

    await update.message.reply_text(
        schedule_text(
            today()
            + timedelta(days=1)
        )
    )


async def today_command(
    update,
    context,
):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Ця команда тільки "
            "для адміністратора."
        )
        return

    await update.message.reply_text(
        schedule_text(
            today()
        )
    )


# ============================================================
# ЩОДЕННИЙ ЗВІТ О 22:40
#
# Показує:
# 1. Хто завтра має вихідний
# 2. Їхні username
# 3. Хто завтра працює
# 4. Їхні username
# 5. Скільки вихідних у кожного
# ============================================================

async def daily_report(
    context: ContextTypes.DEFAULT_TYPE,
):
    try:
        cleanup_old_data()

        tomorrow = (
            today()
            + timedelta(days=1)
        )

        text = (
            "📢 ЩОДЕННИЙ ЗВІТ 22:40\n\n"
            f"{schedule_text(tomorrow)}\n\n"
            "📊 КІЛЬКІСТЬ ВИХІДНИХ:\n"
        )

        for username in sorted(
            employees
        ):
            text += (
                f"{username} — "
                f"{employee_off_count(username)}\n"
            )

        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=text,
        )

    except Exception:
        logger.exception(
            "Помилка щоденного звіту"
        )


# ============================================================
# CALLBACK ROUTER
# ============================================================

async def callback_router(
    update,
    context,
):
    query = update.callback_query

    value = (
        query.data
        or ""
    )

    if (
        value == "noop"
        or value.startswith(
            "month:"
        )
        or value.startswith(
            "day:"
        )
    ):
        await calendar_callback(
            update,
            context,
        )
        return

    if value.startswith(
        "book:"
    ):
        await book_callback(
            update,
            context,
        )
        return

    if value.startswith(
        "cancel:"
    ):
        await cancel_callback(
            update,
            context,
        )
        return

    if value.startswith(
        "approve:"
    ):
        await approve_callback(
            update,
            context,
        )
        return

    if value.startswith(
        "reject:"
    ):
        await reject_callback(
            update,
            context,
        )
        return

    if value.startswith(
        "absence_select:"
    ):
        await absence_select_callback(
            update,
            context,
        )
        return

    await query.answer()


# ============================================================
# MAIN
# ============================================================

def main():
    if not TOKEN:
        raise RuntimeError(
            "BOT_TOKEN не заданий.\n"
            "Додай BOT_TOKEN у "
            "Secrets / Environment Variables."
        )

    application = (
        Application.builder()
        .token(TOKEN)
        .build()
    )

    # --------------------------------------------------------
    # ОСНОВНІ
    # --------------------------------------------------------

    application.add_handler(
        CommandHandler(
            "start",
            start,
        )
    )

    application.add_handler(
        CommandHandler(
            "help",
            help_command,
        )
    )

    # --------------------------------------------------------
    # ПРАЦІВНИКИ
    # --------------------------------------------------------

    application.add_handler(
        CommandHandler(
            "add",
            add_employee,
        )
    )

    application.add_handler(
        CommandHandler(
            "remove",
            remove_employee,
        )
    )

    application.add_handler(
        CommandHandler(
            "people",
            people,
        )
    )

    application.add_handler(
        CommandHandler(
            "stats",
            stats,
        )
    )

    # --------------------------------------------------------
    # ПРАЦІВНИК
    # --------------------------------------------------------

    application.add_handler(
        CommandHandler(
            "off",
            off_command,
        )
    )

    application.add_handler(
        CommandHandler(
            "cancel",
            cancel_command,
        )
    )

    application.add_handler(
        CommandHandler(
            "mydays",
            mydays,
        )
    )

    application.add_handler(
        CommandHandler(
            "calendar",
            calendar_command,
        )
    )

    application.add_handler(
        CommandHandler(
            "schedule",
            schedule,
        )
    )

    # --------------------------------------------------------
    # АДМІН
    # --------------------------------------------------------

    application.add_handler(
        CommandHandler(
            "today",
            today_command,
        )
    )

    application.add_handler(
        CommandHandler(
            "adminoff",
            adminoff,
        )
    )

    application.add_handler(
        CommandHandler(
            "admincancel",
            admincancel,
        )
    )

    application.add_handler(
        CommandHandler(
            "approve",
            approve_command,
        )
    )

    application.add_handler(
        CommandHandler(
            "reject",
            reject_command,
        )
    )

    application.add_handler(
        CommandHandler(
            "absence",
            absence,
        )
    )

    # --------------------------------------------------------
    # INLINE КНОПКИ
    # --------------------------------------------------------

    application.add_handler(
        CallbackQueryHandler(
            callback_router
        )
    )

    # --------------------------------------------------------
    # ЩОДЕННИЙ ЗВІТ 22:40
    # --------------------------------------------------------

    if application.job_queue:

        application.job_queue.run_daily(
            daily_report,
            time=time(
                hour=22,
                minute=40,
                tzinfo=TIMEZONE,
            ),
            name="daily_report_2240",
        )

    else:
        logger.error(
            "JobQueue недоступний. "
            "Встанови "
            "python-telegram-bot[job-queue]."
        )

    print(
        "Бот запущено..."
    )

    application.run_polling()


# ============================================================
# ЗАПУСК
# ============================================================

if __name__ == "__main__":
    main()
