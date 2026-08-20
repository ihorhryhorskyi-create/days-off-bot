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
ADMIN_ID = 1050723278

TIMEZONE = ZoneInfo("Europe/Kyiv")
DATA_FILE = "data.json"

MAX_OFF_PER_DAY = 4
AUTO_OFF_PER_DAY = 2
MAX_EMPLOYEE_DAYS = 6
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
        with open(DATA_FILE, "r", encoding="utf-8") as f:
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
        logger.exception("Помилка читання data.json")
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

    with open(DATA_FILE, "w", encoding="utf-8") as f:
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

    value = str(value).strip()

    for fmt in (
        "%Y-%m-%d",
        "%d.%m.%Y",
        "%d-%m-%Y",
    ):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass

    return None


def format_date(d):
    return d.strftime("%d.%m.%Y")


def month_bounds(d):
    first = d.replace(day=1)
    last = d.replace(
        day=calendar.monthrange(d.year, d.month)[1]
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
# USERNAME / CHAT
# ============================================================

def normalize_username(value):
    value = str(value).strip()

    if not value.startswith("@"):
        value = "@" + value

    return value.lower()


def username_from_user(user):
    if not user or not user.username:
        return None

    return normalize_username(user.username)


def remember_chat(update):
    user = update.effective_user
    chat = update.effective_chat

    if user and user.username and chat:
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
    return bool(username and username in employees)


# ============================================================
# ВИХІДНІ / ЗАЯВКИ
# ============================================================

def get_off_users(d):
    return list(days_off.get(date_key(d), []))


def get_pending_users(d):
    return list(pending.get(date_key(d), []))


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
# ДЕННИЙ ЛІМІТ
# ============================================================

def daily_booking_key(username, booking_day=None):
    if booking_day is None:
        booking_day = today()

    return f"{username}|{date_key(booking_day)}"


def daily_booking_count(username, booking_day=None):
    if booking_day is None:
        booking_day = today()

    # Новий формат:
    # "@user|2026-08-20": 2
    key = daily_booking_key(username, booking_day)

    value = daily_bookings.get(key)

    if value is not None:
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    # Сумісність зі старим форматом:
    # "2026-08-20": {"@user": 2}
    legacy = daily_bookings.get(date_key(booking_day), {})

    if isinstance(legacy, dict):
        try:
            return int(legacy.get(username, 0))
        except (TypeError, ValueError):
            return 0

    return 0


def increment_daily_booking(username, booking_day=None):
    if booking_day is None:
        booking_day = today()

    key = daily_booking_key(username, booking_day)

    daily_bookings[key] = (
        daily_booking_count(username, booking_day) + 1
    )


def decrement_daily_booking(username, booking_day=None):
    if booking_day is None:
        booking_day = today()

    key = daily_booking_key(username, booking_day)
    current = daily_booking_count(username, booking_day)

    if current <= 1:
        daily_bookings.pop(key, None)
    else:
        daily_bookings[key] = current - 1

    # Якщо залишився старий формат — теж зменшуємо його.
    legacy_key = date_key(booking_day)
    legacy = daily_bookings.get(legacy_key)

    if isinstance(legacy, dict) and username in legacy:
        old_value = int(legacy.get(username, 0))

        if old_value <= 1:
            legacy.pop(username, None)
        else:
            legacy[username] = old_value - 1

        if not legacy:
            daily_bookings.pop(legacy_key, None)


# ============================================================
# ІСТОРІЯ БРОНЮВАНЬ
# ============================================================

def add_booking_history(
    username,
    off_date,
    booking_day=None,
    source="employee",
):
    if booking_day is None:
        booking_day = today()

    history = booking_history.setdefault(username, [])

    history.append({
        "off_date": date_key(off_date),
        "booking_day": date_key(booking_day),
        "source": source,
    })


def remove_booking_history(username, off_date):
    history = booking_history.get(username, [])

    for index in range(len(history) - 1, -1, -1):
        item = history[index]

        if item.get("off_date") == date_key(off_date):
            history.pop(index)

            if not history:
                booking_history.pop(username, None)

            return item

    return None


# ============================================================
# ПРАВИЛА САМОСТІЙНОГО БРОНЮВАННЯ
# ============================================================

def is_self_booking_date_allowed(d):
    """
    Працівник може самостійно бронювати:
    - тільки майбутню дату;
    - тільки поточний місяць;
    - не перше число;
    - не останнє число.
    """
    current = today()
    first, last = month_bounds(current)

    if d <= current:
        return False

    if d.year != current.year or d.month != current.month:
        return False

    if d == first or d == last:
        return False

    return True


# ============================================================
# КАЛЕНДАР
#
# 🟢 = 0/4
# 🟡 = 1/4
# 🟠 = 2/4
# 🔴 = 3/4
# ⚪ = 4/4 / минула / сьогодні / заборонена
#
# ВАЖЛИВО:
# 1-е та останнє число КОЖНОГО місяця заблоковані.
# Минулі дати та сьогодні сірі.
# ============================================================

def calendar_day_status(d, current_month=True):
    current = today()

    # Минулі дати та сьогодні.
    if d <= current:
        return "gray"

    # Перше та останнє число місяця.
    first, last = month_bounds(d)

    if d == first or d == last:
        return "gray"

    count = len(days_off.get(date_key(d), []))

    if count == 0:
        return "green"

    if count == 1:
        return "yellow"

    if count == 2:
        return "orange"

    if count == 3:
        return "red"

    return "gray"


def calendar_button_text(d, current_month=True):
    status = calendar_day_status(d, current_month)

    icons = {
        "green": "🟢",
        "yellow": "🟡",
        "orange": "🟠",
        "red": "🔴",
        "gray": "⚪",
    }

    # ЧИСЛО ПЕРЕД КРУЖЕЧКОМ.
    # Це важливо для Telegram на телефоні:
    # 21🟢, а не 🟢21.
    return f"{d.day}{icons.get(status, '⚪')}"


def calendar_keyboard(year, month):
    """
    Саме 7-колонкова сітка як у хорошій версії.
    Не змінювати кількість колонок.
    """
    current = today()

    keyboard = []

    # Назва місяця.
    keyboard.append([
        InlineKeyboardButton(
            f"📅 {month_name_uk(month)} {year}",
            callback_data="noop",
        )
    ])

    # Дні тижня.
    keyboard.append([
        InlineKeyboardButton("Пн", callback_data="noop"),
        InlineKeyboardButton("Вт", callback_data="noop"),
        InlineKeyboardButton("Ср", callback_data="noop"),
        InlineKeyboardButton("Чт", callback_data="noop"),
        InlineKeyboardButton("Пт", callback_data="noop"),
        InlineKeyboardButton("Сб", callback_data="noop"),
        InlineKeyboardButton("Нд", callback_data="noop"),
    ])

    cal = calendar.monthcalendar(year, month)

    is_current_month = (
        year == current.year
        and month == current.month
    )

    # 7 КОЛОНОК.
    for week in cal:
        row = []

        for day_number in week:
            if day_number == 0:
                row.append(
                    InlineKeyboardButton(
                        " ",
                        callback_data="noop",
                    )
                )
                continue

            d = date(year, month, day_number)
            status = calendar_day_status(
                d,
                is_current_month,
            )

            # Минулі / сьогодні / 1-е / останнє / 4/4.
            # Кнопка існує, але не натискається.
            if status == "gray":
                text = calendar_button_text(
                    d,
                    is_current_month,
                )

                row.append(
                    InlineKeyboardButton(
                        text,
                        callback_data="noop",
                    )
                )
            else:
                row.append(
                    InlineKeyboardButton(
                        calendar_button_text(
                            d,
                            is_current_month,
                        ),
                        callback_data=(
                            f"day:{year}:{month}:{day_number}"
                        ),
                    )
                )

        keyboard.append(row)

    # Навігація.
    previous_month = (
        date(year, month, 1)
        - timedelta(days=1)
    )

    next_month = (
        date(
            year,
            month,
            calendar.monthrange(year, month)[1],
        )
        + timedelta(days=1)
    )

    keyboard.append([
        InlineKeyboardButton(
            "◀️",
            callback_data=(
                f"month:{previous_month.year}:{previous_month.month}"
            ),
        ),
        InlineKeyboardButton(
            "📍 Поточний",
            callback_data=(
                f"month:{current.year}:{current.month}"
            ),
        ),
        InlineKeyboardButton(
            "▶️",
            callback_data=(
                f"month:{next_month.year}:{next_month.month}"
            ),
        ),
    ])

    return InlineKeyboardMarkup(keyboard)


# ============================================================
# КНОПКИ ДНЯ
# ============================================================

def day_keyboard(d, username, admin_mode=False):
    key = date_key(d)

    off = days_off.get(key, [])
    waiting = pending.get(key, [])

    keyboard = []

    if admin_mode:
        keyboard.append([
            InlineKeyboardButton(
                "◀️ До календаря",
                callback_data=f"month:{d.year}:{d.month}",
            )
        ])

        return InlineKeyboardMarkup(keyboard)

    if username:
        # Працівник уже має вихідний.
        if username in off:
            if d > today():
                keyboard.append([
                    InlineKeyboardButton(
                        "❌ Скасувати мій вихідний",
                        callback_data=f"cancel:{key}",
                    )
                ])

        # Є заявка адміну.
        elif username in waiting:
            keyboard.append([
                InlineKeyboardButton(
                    "❌ Скасувати заявку",
                    callback_data=f"cancel:{key}",
                )
            ])

        # Можна бронювати.
        elif is_self_booking_date_allowed(d):
            if (
                employee_off_count(username)
                < MAX_EMPLOYEE_DAYS
                and daily_booking_count(username)
                < DAILY_BOOKING_LIMIT
                and len(off) < MAX_OFF_PER_DAY
            ):
                if len(off) < AUTO_OFF_PER_DAY:
                    button_text = "🏖 Забронювати"
                else:
                    button_text = "📩 Подати заявку адміну"

                keyboard.append([
                    InlineKeyboardButton(
                        button_text,
                        callback_data=f"book:{key}",
                    )
                ])

    keyboard.append([
        InlineKeyboardButton(
            "◀️ До календаря",
            callback_data=f"month:{d.year}:{d.month}",
        )
    ])

    return InlineKeyboardMarkup(keyboard)


# ============================================================
# ПОКАЗ ДНЯ
# ============================================================

async def show_day(query, d, username, admin_mode=False):
    off = get_off_users(d)
    waiting = get_pending_users(d)

    working = [
        user
        for user in employees
        if user not in off
    ]

    text = (
        f"📅 ГРАФІК НА {format_date(d)}\n\n"
        "🏖 ВИХІДНИЙ:\n"
    )

    text += (
        "\n".join(f"• {u}" for u in off)
        if off
        else "• Ніхто"
    )

    text += "\n\n⏳ ОЧІКУЮТЬ АДМІНА:\n"
    text += (
        "\n".join(f"• {u}" for u in waiting)
        if waiting
        else "• Немає"
    )

    text += "\n\n💼 В РОБОТІ:\n"
    text += (
        "\n".join(f"• {u}" for u in working)
        if working
        else "• Ніхто"
    )

    if not admin_mode and username:
        text += (
            "\n\n📊 Твої вихідні: "
            f"{employee_off_count(username)}/{MAX_EMPLOYEE_DAYS}"
            "\n📌 Сьогоднішні бронювання: "
            f"{daily_booking_count(username)}/{DAILY_BOOKING_LIMIT}"
        )

    # Причина недоступності.
    current = today()

    if d <= current:
        text += "\n\n⚪ Ця дата вже минула або сьогодні."
    else:
        first, last = month_bounds(d)

        if d == first:
            text += "\n\n⬜ Перше число місяця заборонене."
        elif d == last:
            text += "\n\n⬜ Останнє число місяця заборонене."
        elif (
            not admin_mode
            and (
                d.year != current.year
                or d.month != current.month
            )
        ):
            text += (
                "\n\n⚪ Працівник може самостійно "
                "бронювати тільки поточний місяць."
            )
        elif len(off) >= MAX_OFF_PER_DAY:
            text += "\n\n⚪ На цю дату вже 4/4."

    await query.edit_message_text(
        text,
        reply_markup=day_keyboard(
            d,
            username,
            admin_mode,
        ),
    )


# ============================================================
# КАЛЕНДАР: КОМАНДА
# ============================================================

async def calendar_command(update, context):
    remember_chat(update)

    username = username_from_user(
        update.effective_user
    )

    admin_mode = is_admin(update)

    if not admin_mode:
        if not username or not employee_exists(username):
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
        "⚪ — 4/4 або дата недоступна",
        reply_markup=calendar_keyboard(
            current.year,
            current.month,
        ),
    )


async def calendar_callback(update, context):
    query = update.callback_query

    username = username_from_user(query.from_user)
    admin_mode = is_admin_query(query)

    if not admin_mode:
        if not username or not employee_exists(username):
            await query.answer(
                "❌ Ти не є працівником.",
                show_alert=True,
            )
            return

    await query.answer()

    value = query.data or ""

    if value == "noop":
        return

    if value.startswith("month:"):
        try:
            _, y, m = value.split(":")
            y = int(y)
            m = int(m)

            await query.edit_message_reply_markup(
                reply_markup=calendar_keyboard(y, m)
            )
        except Exception:
            logger.exception("Помилка перемикання місяця")
            await query.answer(
                "❌ Помилка календаря.",
                show_alert=True,
            )
        return

    if value.startswith("day:"):
        try:
            _, y, m, day_number = value.split(":")
            d = date(
                int(y),
                int(m),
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

async def book_for_employee(username, d, context):
    current = today()

    if not is_self_booking_date_allowed(d):
        return (
            False,
            "❌ Працівники можуть бронювати "
            "тільки майбутні дати поточного місяця.\n\n"
            "Перше та останнє число місяця недоступні."
        )

    key = date_key(d)

    off = days_off.setdefault(key, [])
    waiting = pending.setdefault(key, [])

    if username in off:
        return (
            False,
            f"ℹ️ {format_date(d)} вже заброньовано."
        )

    if username in waiting:
        return (
            False,
            f"⏳ Заявка на {format_date(d)} "
            "вже очікує рішення адміністратора."
        )

    # Максимум 6 вихідних.
    if employee_off_count(username) >= MAX_EMPLOYEE_DAYS:
        return (
            False,
            "❌ У тебе вже 6 заброньованих вихідних.\n\n"
            "Додатковий вихідний може призначити "
            "тільки адміністратор."
        )

    # Максимум 2 бронювання сьогодні.
    current_daily_count = daily_booking_count(
        username,
        current,
    )

    if current_daily_count >= DAILY_BOOKING_LIMIT:
        return (
            False,
            "❌ Сьогодні ти вже використав 2 бронювання.\n\n"
            "Нові бронювання будуть доступні після 00:00."
        )

    if len(off) >= MAX_OFF_PER_DAY:
        return (
            False,
            "❌ На цю дату вже 4/4 працівники."
        )

    # Перші 2 місця автоматично.
    if len(off) < AUTO_OFF_PER_DAY:
        off.append(username)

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
            "✅ Вихідний заброньовано!\n\n"
            f"Дата: {format_date(d)}\n"
            f"Твої вихідні: "
            f"{employee_off_count(username)}/{MAX_EMPLOYEE_DAYS}\n"
            f"Сьогоднішні бронювання: "
            f"{daily_booking_count(username, current)}/"
            f"{DAILY_BOOKING_LIMIT}"
        )

    # 3-тє та 4-те місце — заявка адміну.
    request_id = datetime.now(TIMEZONE).strftime(
        "REQ-%Y%m%d-%H%M%S-%f"
    )

    requests[request_id] = {
        "username": username,
        "date": key,
        "created_at": now().isoformat(),
        "status": "pending",
        "source": "employee",
    }

    if username not in waiting:
        waiting.append(username)

    save_data()

    booked = employee_off_count(username)

    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton(
            "✅ Підтвердити",
            callback_data=f"approve:{request_id}",
        ),
        InlineKeyboardButton(
            "❌ Відхилити",
            callback_data=f"reject:{request_id}",
        ),
    ]])

    try:
        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=(
                "🔔 НОВА ЗАЯВКА НА ВИХІДНИЙ\n\n"
                f"Працівник: {username}\n"
                f"Дата: {format_date(d)}\n"
                f"Заброньовано: "
                f"{booked}/{MAX_EMPLOYEE_DAYS}\n"
                f"ID: {request_id}"
            ),
            reply_markup=keyboard,
        )
    except Exception:
        logger.exception("Не вдалося надіслати заявку адміну")

    return (
        True,
        "⏳ Заявку відправлено адміністратору.\n\n"
        f"Дата: {format_date(d)}\n"
        "Це місце потребує рішення адміністратора."
    )


async def book_callback(update, context):
    query = update.callback_query

    username = username_from_user(query.from_user)

    if username:
        chat_ids[username] = query.message.chat.id
        save_data()

    if is_admin_query(query):
        await query.answer(
            "Адмін не бронює вихідні як працівник.",
            show_alert=True,
        )
        return

    if not username or not employee_exists(username):
        await query.answer(
            "❌ Ти не є працівником.",
            show_alert=True,
        )
        return

    try:
        _, value = query.data.split(":", 1)
        d = parse_date(value)
    except Exception:
        d = None

    if not d:
        await query.answer(
            "❌ Помилка дати.",
            show_alert=True,
        )
        return

    ok, message = await book_for_employee(
        username,
        d,
        context,
    )

    await query.answer(
        "Готово!" if ok else message,
        show_alert=True,
    )

    await show_day(
        query,
        d,
        username,
        False,
    )


async def off_command(update, context):
    remember_chat(update)

    username = username_from_user(update.effective_user)

    if not username or not employee_exists(username):
        await update.message.reply_text(
            "❌ Ти не є працівником."
        )
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n/off 25.08.2026"
        )
        return

    d = parse_date(context.args[0])

    if not d:
        await update.message.reply_text(
            "❌ Неправильний формат дати."
        )
        return

    ok, message = await book_for_employee(
        username,
        d,
        context,
    )

    await update.message.reply_text(message)


# ============================================================
# СКАСУВАННЯ
# ============================================================

def cancel_employee_day(
    username,
    d,
    restore_today_booking=True,
):
    key = date_key(d)

    # Справжній вихідний.
    if username in days_off.get(key, []):
        days_off[key].remove(username)

        if not days_off[key]:
            days_off.pop(key, None)

        # ВАЖЛИВО: якщо працівник сьогодні скасовує
        # вихідний, який він забронював сьогодні,
        # одне сьогоднішнє бронювання ПОВЕРТАЄТЬСЯ.
        # Тому він одразу може вибрати іншу дату.
        # Адмінські вихідні цей ліміт не повертають.
        history = remove_booking_history(
            username,
            d,
        )

        if (
            restore_today_booking
            and history
            and history.get("source") == "employee"
            and parse_date(history.get("booking_day")) == today()
        ):
            decrement_daily_booking(
                username,
                today(),
            )

        save_data()
        return True

    # Заявка, яка ще очікує адміна.
    if username in pending.get(key, []):
        pending[key].remove(username)

        if not pending[key]:
            pending.pop(key, None)

        for req in requests.values():
            if (
                req.get("username") == username
                and req.get("date") == key
                and req.get("status") == "pending"
            ):
                req["status"] = "cancelled"

        save_data()
        return True

    return False


async def cancel_command(update, context):
    remember_chat(update)

    username = username_from_user(update.effective_user)

    if not username or not employee_exists(username):
        await update.message.reply_text(
            "❌ Ти не є працівником."
        )
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n/cancel 25.08.2026"
        )
        return

    d = parse_date(context.args[0])

    if not d:
        await update.message.reply_text(
            "❌ Неправильна дата."
        )
        return

    changed = cancel_employee_day(
        username,
        d,
    )

    if changed:
        await update.message.reply_text(
            "✅ Вихідний скасовано.\n\n"
            f"Дата: {format_date(d)}\n"
            f"Сьогодні використано: "
            f"{daily_booking_count(username)}/{DAILY_BOOKING_LIMIT}"
        )
    else:
        await update.message.reply_text(
            "ℹ️ На цю дату немає твого вихідного або заявки."
        )


async def cancel_callback(update, context):
    query = update.callback_query

    username = username_from_user(query.from_user)

    if not username or not employee_exists(username):
        await query.answer(
            "❌ Ти не є працівником.",
            show_alert=True,
        )
        return

    try:
        _, value = query.data.split(":", 1)
        d = parse_date(value)
    except Exception:
        d = None

    if not d:
        await query.answer(
            "❌ Помилка дати.",
            show_alert=True,
        )
        return

    changed = cancel_employee_day(
        username,
        d,
        restore_today_booking=True,
    )

    await query.answer(
        "✅ Скасовано. Якщо вихідний був заброньований сьогодні, одне бронювання повернуто — можеш вибрати іншу дату."
        if changed
        else "ℹ️ Нічого скасовувати.",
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

async def mydays(update, context):
    remember_chat(update)

    username = username_from_user(update.effective_user)

    if not username or not employee_exists(username):
        await update.message.reply_text(
            "❌ Ти не є працівником."
        )
        return

    booked = []
    waiting = []

    for key, users in days_off.items():
        if username in users:
            d = parse_date(key)
            if d and d >= today():
                booked.append(d)

    for key, users in pending.items():
        if username in users:
            d = parse_date(key)
            if d and d >= today():
                waiting.append(d)

    booked.sort()
    waiting.sort()

    text = (
        "📋 МОЇ ВИХІДНІ\n\n"
        f"Заброньовано: "
        f"{len(booked)}/{MAX_EMPLOYEE_DAYS}\n"
        f"Сьогодні використано: "
        f"{daily_booking_count(username)}/{DAILY_BOOKING_LIMIT}\n"
    )

    if booked:
        text += "\n🏖 Заброньовані:\n"
        text += "\n".join(
            f"• {format_date(d)}"
            for d in booked
        )
    else:
        text += "\n🏖 Немає."

    if waiting:
        text += "\n\n⏳ Очікують адміна:\n"
        text += "\n".join(
            f"• {format_date(d)}"
            for d in waiting
        )

    await update.message.reply_text(text)


# ============================================================
# АДМІН: ПРАЦІВНИКИ
# ============================================================

async def add_employee(update, context):
    if not is_admin(update):
        await update.message.reply_text("❌ Немає прав.")
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n/add @username"
        )
        return

    username = normalize_username(context.args[0])

    if employee_exists(username):
        await update.message.reply_text(
            f"ℹ️ {username} вже є у списку."
        )
        return

    employees.append(username)
    save_data()

    await update.message.reply_text(
        f"✅ Працівника {username} додано."
    )


async def remove_employee(update, context):
    if not is_admin(update):
        await update.message.reply_text("❌ Немає прав.")
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n/remove @username"
        )
        return

    username = normalize_username(context.args[0])

    if not employee_exists(username):
        await update.message.reply_text(
            f"ℹ️ {username} не знайдений."
        )
        return

    employees.remove(username)

    for storage in (days_off, pending):
        for key in list(storage.keys()):
            if username in storage[key]:
                storage[key].remove(username)
            if not storage[key]:
                storage.pop(key, None)

    for key in list(booking_history.keys()):
        if key == username:
            booking_history.pop(key, None)

    for key in list(chat_ids.keys()):
        if key == username:
            chat_ids.pop(key, None)

    for request_id in list(requests.keys()):
        if requests[request_id].get("username") == username:
            requests.pop(request_id, None)

    save_data()

    await update.message.reply_text(
        f"✅ {username} видалено."
    )


async def people(update, context):
    if not is_admin(update):
        await update.message.reply_text("❌ Немає прав.")
        return

    if not employees:
        await update.message.reply_text(
            "👥 Список працівників порожній."
        )
        return

    text = "👥 ПРАЦІВНИКИ\n\n"

    for i, username in enumerate(employees, 1):
        text += f"{i}. {username}\n"

    await update.message.reply_text(text)


def stats_text():
    if not employees:
        return "📊 Список працівників порожній."

    result = ["📊 ВИХІДНІ ПРАЦІВНИКІВ", ""]

    for username in sorted(
        employees,
        key=lambda u: (
            -employee_off_count(u),
            u,
        ),
    ):
        booked = employee_off_count(username)
        waiting = employee_pending_count(username)

        line = f"{username} — {booked}"

        if waiting:
            line += f" (+{waiting} очікує)"

        result.append(line)

    return "\n".join(result)


async def stats(update, context):
    if not is_admin(update):
        await update.message.reply_text("❌ Немає прав.")
        return

    await update.message.reply_text(stats_text())


# ============================================================
# АДМІН: ДОДАТИ / СКАСУВАТИ ВИХІДНИЙ
# ============================================================

async def adminoff(update, context):
    if not is_admin(update):
        await update.message.reply_text("❌ Немає прав.")
        return

    if len(context.args) < 2:
        await update.message.reply_text(
            "Формат:\n/adminoff @username 25.08.2026"
        )
        return

    username = normalize_username(context.args[0])
    d = parse_date(context.args[1])

    if not d:
        await update.message.reply_text("❌ Неправильна дата.")
        return

    if not employee_exists(username):
        await update.message.reply_text(
            f"❌ {username} не є працівником."
        )
        return

    # Навіть адмін не може додавати вихідний
    # на 1-е або останнє число.
    first, last = month_bounds(d)

    if d == first or d == last:
        await update.message.reply_text(
            "❌ Перше та останнє число місяця заборонені."
        )
        return

    key = date_key(d)
    off = days_off.setdefault(key, [])

    if username in off:
        await update.message.reply_text(
            "ℹ️ Цей працівник вже має вихідний."
        )
        return

    if len(off) >= MAX_OFF_PER_DAY:
        await update.message.reply_text(
            "❌ На цю дату вже 4/4."
        )
        return

    off.append(username)

    if username in pending.get(key, []):
        pending[key].remove(username)
        if not pending[key]:
            pending.pop(key, None)

    add_booking_history(
        username,
        d,
        today(),
        "admin",
    )

    save_data()

    await update.message.reply_text(
        "✅ Адмін додав вихідний.\n\n"
        f"{username} — {format_date(d)}\n"
        f"Всього: {employee_off_count(username)}"
    )


async def admincancel(update, context):
    if not is_admin(update):
        await update.message.reply_text("❌ Немає прав.")
        return

    if len(context.args) < 2:
        await update.message.reply_text(
            "Формат:\n/admincancel @username 25.08.2026"
        )
        return

    username = normalize_username(context.args[0])
    d = parse_date(context.args[1])

    if not d:
        await update.message.reply_text("❌ Неправильна дата.")
        return

    key = date_key(d)

    if username not in days_off.get(key, []):
        await update.message.reply_text(
            "ℹ️ Вихідного на цю дату немає."
        )
        return

    days_off[key].remove(username)

    if not days_off[key]:
        days_off.pop(key, None)

    remove_booking_history(username, d)

    save_data()

    await update.message.reply_text(
        "✅ Вихідний скасовано.\n\n"
        f"{username} — {format_date(d)}"
    )


# ============================================================
# ПІДТВЕРДЖЕННЯ / ВІДХИЛЕННЯ ЗАЯВОК
# ============================================================

async def approve_callback(update, context):
    query = update.callback_query

    if not is_admin_query(query):
        await query.answer(
            "❌ Тільки адміністратор.",
            show_alert=True,
        )
        return

    await query.answer()

    request_id = query.data.split(":", 1)[1]
    req = requests.get(request_id)

    if not req or req.get("status") != "pending":
        await query.edit_message_text(
            "ℹ️ Заявка вже оброблена."
        )
        return

    username = req["username"]
    d = parse_date(req["date"])

    if not d:
        await query.edit_message_text("❌ Помилка дати.")
        return

    first, last = month_bounds(d)

    if d == first or d == last:
        req["status"] = "rejected"
        save_data()

        await query.edit_message_text(
            "❌ Перше та останнє число місяця заборонені."
        )
        return

    key = date_key(d)
    off = days_off.setdefault(key, [])

    if len(off) >= MAX_OFF_PER_DAY:
        await query.edit_message_text(
            "❌ На цю дату вже 4/4."
        )
        return

    if username not in off:
        off.append(username)

    if username in pending.get(key, []):
        pending[key].remove(username)
        if not pending[key]:
            pending.pop(key, None)

    req["status"] = "approved"

    add_booking_history(
        username,
        d,
        today(),
        "admin",
    )

    save_data()

    await query.edit_message_text(
        "✅ ЗАЯВКУ ПІДТВЕРДЖЕНО\n\n"
        f"Працівник: {username}\n"
        f"Дата: {format_date(d)}\n"
        f"Всього вихідних: "
        f"{employee_off_count(username)}"
    )

    chat_id = chat_ids.get(username)

    if chat_id:
        try:
            await context.bot.send_message(
                chat_id=chat_id,
                text=(
                    "✅ Адміністратор підтвердив "
                    "твій вихідний.\n\n"
                    f"Дата: {format_date(d)}"
                ),
            )
        except Exception:
            logger.exception(
                "Помилка повідомлення працівнику"
            )


async def reject_callback(update, context):
    query = update.callback_query

    if not is_admin_query(query):
        await query.answer(
            "❌ Тільки адміністратор.",
            show_alert=True,
        )
        return

    await query.answer()

    request_id = query.data.split(":", 1)[1]
    req = requests.get(request_id)

    if not req or req.get("status") != "pending":
        await query.edit_message_text(
            "ℹ️ Заявка вже оброблена."
        )
        return

    username = req["username"]
    d = parse_date(req["date"])
    key = date_key(d)

    if username in pending.get(key, []):
        pending[key].remove(username)
        if not pending[key]:
            pending.pop(key, None)

    req["status"] = "rejected"
    save_data()

    await query.edit_message_text(
        "❌ ЗАЯВКУ ВІДХИЛЕНО\n\n"
        f"Працівник: {username}\n"
        f"Дата: {format_date(d)}"
    )

    chat_id = chat_ids.get(username)

    if chat_id:
        try:
            await context.bot.send_message(
                chat_id=chat_id,
                text=(
                    "❌ Адміністратор відхилив "
                    "заявку на вихідний.\n\n"
                    f"Дата: {format_date(d)}"
                ),
            )
        except Exception:
            logger.exception(
                "Помилка повідомлення працівнику"
            )


async def approve_command(update, context):
    if not is_admin(update):
        await update.message.reply_text("❌ Немає прав.")
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n/approve ID"
        )
        return

    request_id = context.args[0]
    req = requests.get(request_id)

    if not req or req.get("status") != "pending":
        await update.message.reply_text(
            "❌ Активної заявки з таким ID немає."
        )
        return

    username = req["username"]
    d = parse_date(req["date"])
    key = date_key(d)

    if not d:
        await update.message.reply_text("❌ Помилка дати.")
        return

    first, last = month_bounds(d)

    if d == first or d == last:
        req["status"] = "rejected"
        save_data()
        await update.message.reply_text(
            "❌ Перше та останнє число місяця заборонені."
        )
        return

    off = days_off.setdefault(key, [])

    if len(off) >= MAX_OFF_PER_DAY:
        await update.message.reply_text(
            "❌ На цю дату вже 4/4."
        )
        return

    if username not in off:
        off.append(username)

    if username in pending.get(key, []):
        pending[key].remove(username)
        if not pending[key]:
            pending.pop(key, None)

    req["status"] = "approved"

    add_booking_history(
        username,
        d,
        today(),
        "admin",
    )

    save_data()

    await update.message.reply_text(
        "✅ Підтверджено.\n\n"
        f"{username} — {format_date(d)}\n"
        f"Всього: {employee_off_count(username)}"
    )

    chat_id = chat_ids.get(username)

    if chat_id:
        try:
            await context.bot.send_message(
                chat_id=chat_id,
                text=(
                    "✅ Адміністратор підтвердив "
                    "твій вихідний.\n\n"
                    f"Дата: {format_date(d)}"
                ),
            )
        except Exception:
            logger.exception(
                "Помилка повідомлення працівнику"
            )


async def reject_command(update, context):
    if not is_admin(update):
        await update.message.reply_text("❌ Немає прав.")
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n/reject ID"
        )
        return

    request_id = context.args[0]
    req = requests.get(request_id)

    if not req or req.get("status") != "pending":
        await update.message.reply_text(
            "❌ Активної заявки з таким ID немає."
        )
        return

    username = req["username"]
    d = parse_date(req["date"])
    key = date_key(d)

    if username in pending.get(key, []):
        pending[key].remove(username)
        if not pending[key]:
            pending.pop(key, None)

    req["status"] = "rejected"
    save_data()

    await update.message.reply_text(
        "❌ Заявку відхилено.\n\n"
        f"{username} — {format_date(d)}"
    )

    chat_id = chat_ids.get(username)

    if chat_id:
        try:
            await context.bot.send_message(
                chat_id=chat_id,
                text=(
                    "❌ Адміністратор відхилив "
                    "заявку на вихідний.\n\n"
                    f"Дата: {format_date(d)}"
                ),
            )
        except Exception:
            logger.exception(
                "Помилка повідомлення працівнику"
            )


# ============================================================
# ПРОГУЛ
#
# ГОЛОВНЕ:
# /absence @username НЕ вирішує прогул в чаті адміна.
# Бот надсилає працівнику повідомлення.
# Працівник САМ обирає, який майбутній вихідний скасувати.
# ============================================================

async def absence(update, context):
    if not is_admin(update):
        await update.message.reply_text("❌ Немає прав.")
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n/absence @username"
        )
        return

    username = normalize_username(context.args[0])

    if not employee_exists(username):
        await update.message.reply_text(
            f"❌ {username} не є працівником."
        )
        return

    future_days = []

    for key, users in days_off.items():
        if username not in users:
            continue

        d = parse_date(key)

        if d and d > today():
            future_days.append(d)

    future_days.sort()

    if not future_days:
        await update.message.reply_text(
            f"⚠️ У {username} немає майбутніх "
            "вихідних для скасування."
        )
        return

    case_id = datetime.now(TIMEZONE).strftime(
        "ABS-%Y%m%d-%H%M%S-%f"
    )

    absence_cases[case_id] = {
        "username": username,
        "created_at": now().isoformat(),
        "status": "waiting_employee",
    }

    keyboard = []

    for d in future_days:
        keyboard.append([
            InlineKeyboardButton(
                f"❌ {format_date(d)}",
                callback_data=(
                    f"absence_select:{case_id}:{date_key(d)}"
                ),
            )
        ])

    chat_id = chat_ids.get(username)

    if not chat_id:
        save_data()

        await update.message.reply_text(
            "⚠️ Прогул створено, але бот не знає chat_id працівника.\n\n"
            f"{username} має спочатку відкрити бота "
            "та натиснути /start."
        )
        return

    save_data()

    try:
        await context.bot.send_message(
            chat_id=chat_id,
            text=(
                "⚠️ ПРОПУСК РОБОЧОЇ ЗМІНИ\n\n"
                "Адміністратор зафіксував твій прогул.\n\n"
                "За пропуск робочої зміни без "
                "заздалегідь заброньованого вихідного "
                "буде скасовано один із твоїх майбутніх "
                "вихідних.\n\n"
                "⬇️ Обери САМ, який саме майбутній "
                "вихідний скасувати:"
            ),
            reply_markup=InlineKeyboardMarkup(keyboard),
        )

        await update.message.reply_text(
            f"⚠️ Прогул {username} зафіксовано.\n\n"
            "Працівнику надіслано повідомлення для "
            "самостійного вибору вихідного."
        )

    except Exception:
        logger.exception(
            "Не вдалося повідомити працівника"
        )

        absence_cases.pop(case_id, None)
        save_data()

        await update.message.reply_text(
            "❌ Не вдалося надіслати повідомлення працівнику."
        )


async def absence_select_callback(update, context):
    query = update.callback_query

    username = username_from_user(query.from_user)

    if not username or not employee_exists(username):
        await query.answer(
            "❌ Ти не є працівником.",
            show_alert=True,
        )
        return

    parts = query.data.split(":", 2)

    if len(parts) != 3:
        await query.answer(
            "❌ Помилка.",
            show_alert=True,
        )
        return

    _, case_id, date_value = parts

    case = absence_cases.get(case_id)

    if not case:
        await query.answer(
            "ℹ️ Ця заявка вже недоступна.",
            show_alert=True,
        )
        return

    if case.get("status") != "waiting_employee":
        await query.answer(
            "ℹ️ Ця дія вже виконана.",
            show_alert=True,
        )
        return

    if case.get("username") != username:
        await query.answer(
            "❌ Це не твоя заявка.",
            show_alert=True,
        )
        return

    d = parse_date(date_value)

    if not d or d <= today():
        await query.answer(
            "❌ Цей вихідний уже не можна скасувати через прогул.",
            show_alert=True,
        )
        return

    key = date_key(d)

    if username not in days_off.get(key, []):
        await query.answer(
            "ℹ️ Цей вихідний уже був скасований.",
            show_alert=True,
        )
        return

    # Скасовуємо саме обраний працівником вихідний.
    days_off[key].remove(username)

    if not days_off[key]:
        days_off.pop(key, None)

    history = remove_booking_history(
        username,
        d,
    )

    # Якщо вихідний був заброньований сьогодні самим
    # працівником, повертаємо йому одне денне бронювання.
    # Це дозволяє після скасування одразу вибрати інший
    # вихідний сьогодні.
    if (
        history
        and history.get("source") == "employee"
        and parse_date(history.get("booking_day")) == today()
    ):
        decrement_daily_booking(
            username,
            today(),
        )

    case["status"] = "completed"
    case["cancelled_date"] = key
    case["completed_at"] = now().isoformat()

    save_data()

    await query.edit_message_text(
        "⚠️ ПРОГУЛ ЗАФІКСОВАНО\n\n"
        "Ти сам обрав вихідний, який буде скасовано.\n\n"
        f"Скасовано: {format_date(d)}\n\n"
        "Твої інші вихідні не змінено."
    )

    # Повідомляємо адміністратора.
    try:
        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=(
                "⚠️ ПРОГУЛ ОБРОБЛЕНО\n\n"
                f"Працівник: {username}\n"
                f"Скасований вихідний: {format_date(d)}"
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
        f"📅 ГРАФІК НА {format_date(d)}\n\n"
        "🏖 ВИХІДНИЙ:\n"
    )

    text += (
        "\n".join(f"• {u}" for u in off)
        if off
        else "• Ніхто"
    )

    text += "\n\n💼 В РОБОТІ:\n"

    text += (
        "\n".join(f"• {u}" for u in working)
        if working
        else "• Ніхто"
    )

    return text


async def schedule(update, context):
    remember_chat(update)

    if not is_admin(update):
        username = username_from_user(update.effective_user)

        if not username or not employee_exists(username):
            await update.message.reply_text(
                "❌ Ти не є працівником."
            )
            return

    await update.message.reply_text(
        schedule_text(today() + timedelta(days=1))
    )


async def today_command(update, context):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Ця команда тільки для адміністратора."
        )
        return

    await update.message.reply_text(
        schedule_text(today())
    )


# ============================================================
# ОЧИЩЕННЯ
# ============================================================

def cleanup_old_data():
    current = today()

    # Старі вихідні / заявки більше не потрібні.
    for storage in (days_off, pending):
        for key in list(storage.keys()):
            d = parse_date(key)
            if d is None or d < current:
                storage.pop(key, None)

    # Старі денні лічильники.
    for key in list(daily_bookings.keys()):
        if "|" in key:
            d = parse_date(key.split("|", 1)[1])
        else:
            d = parse_date(key)

        if d is None or d < current - timedelta(days=7):
            daily_bookings.pop(key, None)

    # Старі заявки.
    for request_id in list(requests.keys()):
        req = requests.get(request_id, {})

        created = req.get("created_at")
        if not created:
            continue

        try:
            created_dt = datetime.fromisoformat(created)

            if now() - created_dt > timedelta(days=30):
                requests.pop(request_id, None)
        except Exception:
            pass

    # Старі справи прогулів.
    for case_id in list(absence_cases.keys()):
        case = absence_cases.get(case_id, {})
        created = case.get("created_at")

        if not created:
            continue

        try:
            created_dt = datetime.fromisoformat(created)

            if now() - created_dt > timedelta(days=30):
                absence_cases.pop(case_id, None)
        except Exception:
            pass

    save_data()


# ============================================================
# ЩОДЕННИЙ ЗВІТ 22:40
# ============================================================

async def daily_report(context):
    try:
        cleanup_old_data()

        d = today() + timedelta(days=1)

        text = (
            "📢 ЩОДЕННИЙ ЗВІТ 22:40\n\n"
            f"{schedule_text(d)}\n\n"
            "📊 КІЛЬКІСТЬ ВИХІДНИХ:\n"
        )

        for username in sorted(employees):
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
# START / HELP
# ============================================================

async def start(update, context):
    remember_chat(update)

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
            "/adminoff @username ДАТА — додати\n"
            "/admincancel @username ДАТА — скасувати\n"
            "/absence @username — зафіксувати прогул\n"
            "/approve ID — підтвердити заявку\n"
            "/reject ID — відхилити заявку"
        )
        return

    username = username_from_user(
        update.effective_user
    )

    if username and employee_exists(username):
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
            "Ти ще не доданий до списку працівників."
        )


async def help_command(update, context):
    await start(update, context)


# ============================================================
# CALLBACK ROUTER
# ============================================================

async def callback_router(update, context):
    query = update.callback_query
    value = query.data or ""

    if (
        value == "noop"
        or value.startswith("month:")
        or value.startswith("day:")
    ):
        await calendar_callback(update, context)
        return

    if value.startswith("book:"):
        await book_callback(update, context)
        return

    if value.startswith("cancel:"):
        await cancel_callback(update, context)
        return

    if value.startswith("approve:"):
        await approve_callback(update, context)
        return

    if value.startswith("reject:"):
        await reject_callback(update, context)
        return

    if value.startswith("absence_select:"):
        await absence_select_callback(update, context)
        return

    await query.answer()


# ============================================================
# MAIN
# ============================================================

def main():
    if not TOKEN:
        raise RuntimeError(
            "BOT_TOKEN не заданий.\n"
            "Додай BOT_TOKEN у Secrets / Environment Variables."
        )

    application = (
        Application.builder()
        .token(TOKEN)
        .build()
    )

    # Основні.
    application.add_handler(
        CommandHandler("start", start)
    )
    application.add_handler(
        CommandHandler("help", help_command)
    )

    # Працівники.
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
        CommandHandler("stats", stats)
    )

    # Працівник.
    application.add_handler(
        CommandHandler("off", off_command)
    )
    application.add_handler(
        CommandHandler("cancel", cancel_command)
    )
    application.add_handler(
        CommandHandler("mydays", mydays)
    )
    application.add_handler(
        CommandHandler("calendar", calendar_command)
    )
    application.add_handler(
        CommandHandler("schedule", schedule)
    )

    # Адмін.
    application.add_handler(
        CommandHandler("today", today_command)
    )
    application.add_handler(
        CommandHandler("adminoff", adminoff)
    )
    application.add_handler(
        CommandHandler("admincancel", admincancel)
    )
    application.add_handler(
        CommandHandler("approve", approve_command)
    )
    application.add_handler(
        CommandHandler("reject", reject_command)
    )
    application.add_handler(
        CommandHandler("absence", absence)
    )

    # Усі inline-кнопки.
    application.add_handler(
        CallbackQueryHandler(callback_router)
    )

    # Щоденний звіт 22:40.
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
            "Встанови python-telegram-bot[job-queue]."
        )

    logger.info("Бот запущено.")
    application.run_polling()


if __name__ == "__main__":
    main()
