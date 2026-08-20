import os
import json
import logging
import calendar
from datetime import datetime, date, timedelta, time
from zoneinfo import ZoneInfo

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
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

# Максимум працівників з вихідним в одну дату.
MAX_OFF_PER_DAY = 4

# Перші 2 місця бронюються працівником автоматично.
AUTO_OFF_PER_DAY = 2

# Максимум звичайних вихідних у працівника.
MAX_EMPLOYEE_DAYS = 6

# Працівник може зробити максимум 2 власні бронювання
# протягом одного календарного дня.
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
    "requests": {},
    "chat_ids": {},
}

def load_data():
    if not os.path.exists(DATA_FILE):
        return DEFAULT_DATA.copy()

    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            result = json.load(f)

        for key, default in DEFAULT_DATA.items():
            if key not in result:
                result[key] = (
                    default.copy()
                    if isinstance(default, dict)
                    else list(default)
                )

        return result
    except Exception as e:
        logger.exception("Помилка читання data.json: %s", e)
        return DEFAULT_DATA.copy()


data = load_data()

employees = data["employees"]
days_off = data["days_off"]
pending = data["pending"]
daily_bookings = data["daily_bookings"]
requests = data["requests"]
chat_ids = data["chat_ids"]


def save_data():
    data["employees"] = employees
    data["days_off"] = days_off
    data["pending"] = pending
    data["daily_bookings"] = daily_bookings
    data["requests"] = requests
    data["chat_ids"] = chat_ids

    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ============================================================
# ДОПОМІЖНІ ФУНКЦІЇ
# ============================================================

def now():
    return datetime.now(TIMEZONE)


def today():
    return now().date()


def normalize_username(value):
    value = value.strip()
    if not value.startswith("@"):
        value = "@" + value
    return value.lower()


def username_from_user(user):
    if not user or not user.username:
        return None
    return normalize_username(user.username)


def is_admin(update):
    return bool(
        update.effective_user
        and update.effective_user.id == ADMIN_ID
    )


def is_admin_query(query):
    return bool(query and query.from_user.id == ADMIN_ID)


def parse_date(value):
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    return None


def format_date(d):
    return d.strftime("%d.%m.%Y")


def date_key(d):
    return d.isoformat()


def month_name(month):
    names = [
        "",
        "Січень", "Лютий", "Березень", "Квітень",
        "Травень", "Червень", "Липень", "Серпень",
        "Вересень", "Жовтень", "Листопад", "Грудень",
    ]
    return names[month]


def month_bounds(d):
    first = d.replace(day=1)
    last = d.replace(
        day=calendar.monthrange(d.year, d.month)[1]
    )
    return first, last


def employee_exists(username):
    return username in employees


def get_off_users(d):
    return list(days_off.get(date_key(d), []))


def get_pending_users(d):
    return list(pending.get(date_key(d), []))


def employee_off_count(username):
    return sum(
        1
        for users in days_off.values()
        if username in users
    )


def employee_pending_count(username):
    return sum(
        1
        for users in pending.values()
        if username in users
    )


def daily_booking_count(username):
    key = date_key(today())
    return int(
        daily_bookings.get(key, {}).get(username, 0)
    )


def increment_daily_booking(username):
    key = date_key(today())

    if key not in daily_bookings:
        daily_bookings[key] = {}

    daily_bookings[key][username] = (
        int(daily_bookings[key].get(username, 0)) + 1
    )


def decrement_daily_booking(username):
    """Повертає одне бронювання, зроблене працівником сьогодні."""
    key = date_key(today())

    if key not in daily_bookings:
        return

    current = int(daily_bookings[key].get(username, 0))

    if current <= 1:
        daily_bookings[key].pop(username, None)
    else:
        daily_bookings[key][username] = current - 1

    if not daily_bookings[key]:
        daily_bookings.pop(key, None)


def is_self_booking_date_allowed(d):
    """
    Працівник самостійно може бронювати:
    - тільки майбутній день;
    - тільки поточний місяць;
    - не 1-й день місяця;
    - не останній день місяця.
    """
    current = today()
    first, last = month_bounds(current)

    if d <= current:
        return False

    if d.year != current.year or d.month != current.month:
        return False

    if d == first:
        return False

    if d == last:
        return False

    return True


def cleanup_old_data():
    current = today()

    for storage in (days_off, pending):
        for key in list(storage.keys()):
            d = parse_date(key)
            if d is None or d < current:
                del storage[key]

    for key in list(daily_bookings.keys()):
        d = parse_date(key)
        if d is None or d < current - timedelta(days=7):
            del daily_bookings[key]

    save_data()


def remember_chat(update):
    """
    Telegram не дозволяє боту просто знайти chat_id людини
    за username. Тому запам'ятовуємо chat_id, коли працівник
    взаємодіє з ботом.
    """
    user = update.effective_user
    chat = update.effective_chat

    if user and user.username and chat:
        username = username_from_user(user)
        if username:
            chat_ids[username] = chat.id
            save_data()


# ============================================================
# СТАТИСТИКА
# ============================================================

def stats_text():
    if not employees:
        return "📊 Список працівників порожній."

    result = ["📊 ВИХІДНІ ПРАЦІВНИКІВ\n"]

    for username in sorted(
        employees,
        key=lambda u: (-employee_off_count(u), u),
    ):
        booked = employee_off_count(username)
        waiting = employee_pending_count(username)

        line = f"{username} — {booked}"

        if waiting:
            line += f" (+{waiting} очікує)"

        result.append(line)

    return "\n".join(result)


# ============================================================
# /START
# ============================================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    remember_chat(update)

    if is_admin(update):
        await update.message.reply_text(
            "👑 АДМІНІСТРАТОР\n\n"
            "Працівники:\n"
            "/add @username — додати\n"
            "/remove @username — видалити\n"
            "/people — список\n"
            "/stats — статистика вихідних\n\n"
            "Календар:\n"
            "/calendar — календар\n"
            "/today — графік сьогодні\n"
            "/schedule — графік завтра\n\n"
            "Адмінські дії:\n"
            "/adminoff @username ДАТА — додати вихідний\n"
            "/admincancel @username ДАТА — скасувати\n"
            "/absence @username — зафіксувати прогул\n"
            "/approve ID — підтвердити заявку\n"
            "/reject ID — відхилити заявку"
        )
        return

    username = username_from_user(update.effective_user)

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


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await start(update, context)


# ============================================================
# ПРАЦІВНИКИ
# ============================================================

async def add_employee(update: Update, context: ContextTypes.DEFAULT_TYPE):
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


async def remove_employee(update: Update, context: ContextTypes.DEFAULT_TYPE):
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
                del storage[key]

    for key in list(daily_bookings.keys()):
        daily_bookings[key].pop(username, None)
        if not daily_bookings[key]:
            del daily_bookings[key]

    chat_ids.pop(username, None)

    for request_id in list(requests.keys()):
        if requests[request_id].get("username") == username:
            del requests[request_id]

    save_data()

    await update.message.reply_text(
        f"✅ {username} видалено."
    )


async def people(update: Update, context: ContextTypes.DEFAULT_TYPE):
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


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.message.reply_text("❌ Немає прав.")
        return

    await update.message.reply_text(stats_text())


# ============================================================
# КАЛЕНДАР
# ============================================================

def calendar_day_status(d, admin_mode=False):
    """
    Визначає статус дати в календарі.

    ⚪ недоступна:
      - будь-яка минула дата;
      - сьогодні;
      - 1-е число місяця;
      - останнє число місяця;
      - для працівника дата не з поточного місяця.

    Для доступних дат:
      🟢 0/4
      🟡 1/4
      🟠 2/4
      🔴 3/4
      ⚪ 4/4
    """
    current = today()

    # Минулі дати та сьогодні — завжди недоступні.
    if d <= current:
        return "gray"

    # Перше та останнє число КОЖНОГО місяця — завжди недоступні.
    first, last = month_bounds(d)
    if d == first or d == last:
        return "gray"

    # Працівник може самостійно бронювати тільки поточний місяць.
    if not admin_mode and (d.year != current.year or d.month != current.month):
        return "gray"

    count = len(get_off_users(d))

    if count >= MAX_OFF_PER_DAY:
        return "gray"
    if count == 3:
        return "red"
    if count == 2:
        return "orange"
    if count == 1:
        return "yellow"
    return "green"


def calendar_button_text(d, admin_mode=False):
    icons = {
        "green": "🟢",
        "yellow": "🟡",
        "orange": "🟠",
        "red": "🔴",
        "gray": "⚪",
    }

    status = calendar_day_status(d, admin_mode)

    # ВАЖЛИВО: номер дня ПЕРЕД кружечком.
    # Не використовуємо "...", щоб Telegram не стискав сітку.
    return f"{d.day} {icons[status]}"


def calendar_keyboard(year, month, admin_mode=False):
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

    for week in calendar.Calendar(firstweekday=0).monthdayscalendar(year, month):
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
            status = calendar_day_status(d, admin_mode)

            # Усі дати показуємо нормально: число + кружечок.
            # Сірі дати залишаються видимими, але неклікабельними.
            callback_data = (
                "noop"
                if status == "gray"
                else f"day:{year}:{month}:{number}"
            )

            row.append(
                InlineKeyboardButton(
                    calendar_button_text(d, admin_mode),
                    callback_data=callback_data,
                )
            )

        keyboard.append(row)

    previous_month = date(year, month, 1) - timedelta(days=1)
    next_month = date(
        year, month, calendar.monthrange(year, month)[1]
    ) + timedelta(days=1)

    keyboard.append([
        InlineKeyboardButton(
            "◀️",
            callback_data=f"month:{previous_month.year}:{previous_month.month}",
        ),
        InlineKeyboardButton(
            "📍 Поточний",
            callback_data=f"month:{current.year}:{current.month}",
        ),
        InlineKeyboardButton(
            "▶️",
            callback_data=f"month:{next_month.year}:{next_month.month}",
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
        "📅 КАЛЕНДАР ВИХІДНИХ\n\n"
        "🟢 — 0/4\n"
        "🟡 — 1/4\n"
        "🟠 — 2/4\n"
        "🔴 — 3/4\n"
        "⚪ — 4/4 або дата недоступна\n\n"
        "⚪ Минулі дати, сьогодні, 1-е та останнє число місяця недоступні.",
        reply_markup=calendar_keyboard(
            d.year,
            d.month,
            is_admin(update),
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
                is_admin_query(query),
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


# ============================================================
# БРОНЮВАННЯ
# ============================================================

async def off_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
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


async def book_for_employee(username, d, context):
    # Майбутня дата.
    if d <= today():
        return False, (
            "❌ Вихідний можна бронювати "
            "тільки на майбутню дату."
        )

    # Поточний місяць.
    if (
        d.year != today().year
        or d.month != today().month
    ):
        return False, (
            "❌ Працівники можуть самостійно "
            "бронювати тільки дати поточного місяця."
        )

    first, last = month_bounds(today())

    if d == first:
        return False, (
            "❌ Перший день місяця недоступний."
        )

    if d == last:
        return False, (
            "❌ Останній день місяця недоступний."
        )

    key = date_key(d)

    off = days_off.setdefault(key, [])
    waiting = pending.setdefault(key, [])

    if username in off:
        return False, (
            f"ℹ️ {format_date(d)} вже заброньовано."
        )

    if username in waiting:
        return False, (
            f"⏳ Заявка на {format_date(d)} "
            "вже очікує рішення."
        )

    # Загальний максимум 6.
    if employee_off_count(username) >= MAX_EMPLOYEE_DAYS:
        return False, (
            "❌ У тебе вже 6 заброньованих вихідних.\n"
            "Додаткові вихідні може призначити "
            "тільки адміністратор."
        )

    # 2 бронювання на день.
    if daily_booking_count(username) >= DAILY_BOOKING_LIMIT:
        return False, (
            "❌ Сьогодні ти вже використав 2 бронювання.\n"
            "Нові бронювання будуть доступні після 00:00."
        )

    # Загальна місткість дати.
    if len(off) >= MAX_OFF_PER_DAY:
        return False, (
            "❌ На цю дату вже 4/4 працівники."
        )

    # 1-й та 2-й — автоматично.
    if len(off) < AUTO_OFF_PER_DAY:
        off.append(username)
        increment_daily_booking(username)
        save_data()

        return True, (
            "✅ Вихідний заброньовано!\n\n"
            f"Дата: {format_date(d)}\n"
            f"Твої вихідні: "
            f"{employee_off_count(username)}/{MAX_EMPLOYEE_DAYS}\n"
            f"Сьогоднішні бронювання: "
            f"{daily_booking_count(username)}/{DAILY_BOOKING_LIMIT}"
        )

    # 3-й та 4-й — заявка адміну.
    request_id = create_request_id()

    requests[request_id] = {
        "username": username,
        "date": key,
        "created_at": now().isoformat(),
        "status": "pending",
    }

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
                f"Очікує заявок: "
                f"{employee_pending_count(username)}\n\n"
                f"ID: {request_id}"
            ),
            reply_markup=keyboard,
        )
    except Exception as e:
        logger.exception(
            "Не вдалося надіслати заявку адміну: %s",
            e,
        )

    return True, (
        "⏳ Заявку відправлено адміністратору.\n\n"
        f"Дата: {format_date(d)}\n"
        f"Заброньовано: "
        f"{booked}/{MAX_EMPLOYEE_DAYS}\n"
        "Це місце потребує рішення адміністратора."
    )


def create_request_id():
    return (
        datetime.now(TIMEZONE).strftime(
            "REQ-%Y%m%d-%H%M%S-%f"
        )
    )


# ============================================================
# CALLBACK БРОНЮВАННЯ
# ============================================================

async def book_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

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

    _, value = query.data.split(":", 1)
    d = parse_date(value)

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


# ============================================================
# СКАСУВАННЯ
# ============================================================

async def cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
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

    await update.message.reply_text(
        "✅ Вихідний скасовано."
        if changed
        else "ℹ️ На цю дату немає твого вихідного."
    )


def cancel_employee_day(username, d):
    key = date_key(d)
    changed = False

    if username in days_off.get(key, []):
        days_off[key].remove(username)

        if not days_off[key]:
            del days_off[key]

        # Якщо працівник скасовує свій заброньований вихідний,
        # повертаємо одне використане сьогодні бронювання.
        # Завдяки цьому він одразу може вибрати іншу дату.
        if daily_booking_count(username) > 0:
            decrement_daily_booking(username)

        changed = True

    if username in pending.get(key, []):
        pending[key].remove(username)

        if not pending[key]:
            del pending[key]

        changed = True

    if changed:
        save_data()

    return changed


async def cancel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    username = username_from_user(query.from_user)

    if not username or not employee_exists(username):
        await query.answer(
            "❌ Ти не є працівником.",
            show_alert=True,
        )
        return

    _, value = query.data.split(":", 1)
    d = parse_date(value)

    if cancel_employee_day(username, d):
        await query.answer(
            "✅ Скасовано.",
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

async def mydays(update: Update, context: ContextTypes.DEFAULT_TYPE):
    remember_chat(update)

    username = username_from_user(update.effective_user)

    if not username or not employee_exists(username):
        await update.message.reply_text(
            "❌ Ти не є працівником."
        )
        return

    booked = []

    for key, users in days_off.items():
        if username in users:
            d = parse_date(key)
            if d and d >= today():
                booked.append(d)

    waiting = []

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
    )

    if booked:
        text += "\n🏖 Заброньовані:\n"
        for d in booked:
            text += f"• {format_date(d)}\n"
    else:
        text += "\n🏖 Немає.\n"

    if waiting:
        text += "\n⏳ Очікують адміна:\n"
        for d in waiting:
            text += f"• {format_date(d)}\n"

    await update.message.reply_text(text)


# ============================================================
# АДМІН: ДОДАТИ / СКАСУВАТИ
# ============================================================

async def adminoff(update: Update, context: ContextTypes.DEFAULT_TYPE):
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
        await update.message.reply_text(
            "❌ Неправильна дата."
        )
        return

    if not employee_exists(username):
        await update.message.reply_text(
            f"❌ {username} не є працівником."
        )
        return

    first, last = month_bounds(d)
    if d == first or d == last:
        await update.message.reply_text(
            "❌ Перше та останнє число місяця забронювати не можна."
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
            del pending[key]

    save_data()

    await update.message.reply_text(
        "✅ Адмін додав вихідний.\n\n"
        f"{username} — {format_date(d)}\n"
        f"Всього: {employee_off_count(username)}"
    )

    chat_id = chat_ids.get(username)
    if chat_id:
        try:
            await context.bot.send_message(
                chat_id=chat_id,
                text=(
                    "🏖 Адміністратор додав тобі вихідний.\n\n"
                    f"Дата: {format_date(d)}"
                ),
            )
        except Exception as e:
            logger.error("Помилка повідомлення працівнику: %s", e)


async def admincancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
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
        await update.message.reply_text(
            "❌ Неправильна дата."
        )
        return

    key = date_key(d)

    if username not in days_off.get(key, []):
        await update.message.reply_text(
            "ℹ️ Вихідного на цю дату немає."
        )
        return

    days_off[key].remove(username)

    if not days_off[key]:
        del days_off[key]

    save_data()

    await update.message.reply_text(
        "✅ Вихідний скасовано.\n\n"
        f"{username} — {format_date(d)}"
    )

    chat_id = chat_ids.get(username)
    if chat_id:
        try:
            await context.bot.send_message(
                chat_id=chat_id,
                text=(
                    "❌ Адміністратор скасував твій вихідний.\n\n"
                    f"Дата: {format_date(d)}"
                ),
            )
        except Exception as e:
            logger.error("Помилка повідомлення працівнику: %s", e)


# ============================================================
# ПІДТВЕРДЖЕННЯ ЗАЯВОК
# ============================================================

async def approve_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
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

    if username not in pending.get(key, []):
        req["status"] = "cancelled"
        save_data()

        await query.edit_message_text(
            "ℹ️ Заявка вже неактивна."
        )
        return

    off = days_off.setdefault(key, [])

    if len(off) >= MAX_OFF_PER_DAY:
        await query.edit_message_text(
            "❌ На цю дату вже 4/4."
        )
        return

    # Адмін може підтвердити навіть понад 2
    # або понад звичайні 6.
    off.append(username)

    pending[key].remove(username)
    if not pending[key]:
        del pending[key]

    req["status"] = "approved"
    save_data()

    await query.edit_message_text(
        "✅ ЗАЯВКУ ПІДТВЕРДЖЕНО\n\n"
        f"Працівник: {username}\n"
        f"Дата: {format_date(d)}\n"
        f"Всього вихідних: {employee_off_count(username)}"
    )

    chat_id = chat_ids.get(username)

    if chat_id:
        try:
            await context.bot.send_message(
                chat_id=chat_id,
                text=(
                    "✅ Адміністратор підтвердив твій вихідний.\n\n"
                    f"Дата: {format_date(d)}"
                ),
            )
        except Exception as e:
            logger.error(
                "Помилка повідомлення працівнику: %s",
                e,
            )


async def reject_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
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
            del pending[key]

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
                    "❌ Адміністратор відхилив заявку "
                    "на вихідний.\n\n"
                    f"Дата: {format_date(d)}"
                ),
            )
        except Exception as e:
            logger.error(
                "Помилка повідомлення працівнику: %s",
                e,
            )


async def approve_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.message.reply_text("❌ Немає прав.")
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n/approve ID"
        )
        return

    req = requests.get(context.args[0])

    if not req or req.get("status") != "pending":
        await update.message.reply_text(
            "❌ Активної заявки з таким ID немає."
        )
        return

    username = req["username"]
    d = parse_date(req["date"])
    key = date_key(d)

    off = days_off.setdefault(key, [])

    if len(off) >= MAX_OFF_PER_DAY:
        await update.message.reply_text(
            "❌ На цю дату вже 4/4."
        )
        return

    off.append(username)

    if username in pending.get(key, []):
        pending[key].remove(username)
        if not pending[key]:
            del pending[key]

    req["status"] = "approved"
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
                    "✅ Адміністратор підтвердив твій вихідний.\n\n"
                    f"Дата: {format_date(d)}"
                ),
            )
        except Exception as e:
            logger.error("Помилка повідомлення працівнику: %s", e)


async def reject_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.message.reply_text("❌ Немає прав.")
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n/reject ID"
        )
        return

    req = requests.get(context.args[0])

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
            del pending[key]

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
                    "❌ Адміністратор відхилив твою заявку на вихідний.\n\n"
                    f"Дата: {format_date(d)}"
                ),
            )
        except Exception as e:
            logger.error("Помилка повідомлення працівнику: %s", e)


# ============================================================
# ПРОГУЛ
# ============================================================

async def absence(update: Update, context: ContextTypes.DEFAULT_TYPE):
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

    keyboard = []

    for d in future_days:
        keyboard.append([
            InlineKeyboardButton(
                format_date(d),
                callback_data=(
                    f"absence:{username}:{date_key(d)}"
                ),
            )
        ])

    await update.message.reply_text(
        "⚠️ ПРОГУЛ\n\n"
        f"Працівник: {username}\n"
        "Оберіть майбутній вихідний, "
        "який потрібно скасувати:",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def absence_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query

    if not is_admin_query(query):
        await query.answer(
            "❌ Тільки адміністратор.",
            show_alert=True,
        )
        return

    await query.answer()

    _, username, date_value = query.data.split(":", 2)
    d = parse_date(date_value)

    if not d:
        await query.edit_message_text(
            "❌ Помилка дати."
        )
        return

    key = date_key(d)

    if username not in days_off.get(key, []):
        await query.edit_message_text(
            "ℹ️ Цей вихідний вже скасований."
        )
        return

    days_off[key].remove(username)

    if not days_off[key]:
        del days_off[key]

    save_data()

    await query.edit_message_text(
        "⚠️ ПРОГУЛ ЗАФІКСОВАНО\n\n"
        f"Працівник: {username}\n"
        f"Скасований вихідний: {format_date(d)}"
    )

    chat_id = chat_ids.get(username)

    if chat_id:
        try:
            await context.bot.send_message(
                chat_id=chat_id,
                text=(
                    "⚠️ ПРОПУСК ЗМІНИ\n\n"
                    "Ти пропустив робочу зміну без "
                    "заздалегідь заброньованого вихідного.\n\n"
                    "За це було скасовано один із "
                    "твоїх майбутніх вихідних.\n\n"
                    f"Скасовано: {format_date(d)}"
                ),
            )
        except Exception as e:
            logger.error(
                "Не вдалося повідомити працівника: %s",
                e,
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

    if off:
        text += "\n".join(f"• {u}" for u in off)
    else:
        text += "• Ніхто"

    text += "\n\n💼 В РОБОТІ:\n"

    if working:
        text += "\n".join(f"• {u}" for u in working)
    else:
        text += "• Ніхто"

    return text


async def schedule(update: Update, context: ContextTypes.DEFAULT_TYPE):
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


async def today_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Ця команда тільки для адміністратора."
        )
        return

    await update.message.reply_text(
        schedule_text(today())
    )


# ============================================================
# ЩОДЕННИЙ ЗВІТ О 22:40
# ============================================================

async def daily_report(context: ContextTypes.DEFAULT_TYPE):
    try:
        cleanup_old_data()

        d = today() + timedelta(days=1)

        text = (
            "📢 ЩОДЕННИЙ ЗВІТ\n\n"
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

    except Exception as e:
        logger.exception(
            "Помилка щоденного звіту: %s",
            e,
        )


# ============================================================
# CALLBACK HANDLER
# ============================================================

async def callback_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Один router для всіх inline-кнопок.
    Це дозволяє не перехоплювати callback-и кількома
    Handler-ами та стабільно працювати в одному файлі.
    """
    query = update.callback_query
    value = query.data or ""

    if value == "noop" or value.startswith("month:") or value.startswith("day:"):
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

    if value.startswith("absence:"):
        await absence_callback(update, context)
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

    # Основні команди.
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))

    # Працівники.
    application.add_handler(CommandHandler("add", add_employee))
    application.add_handler(CommandHandler("remove", remove_employee))
    application.add_handler(CommandHandler("people", people))
    application.add_handler(CommandHandler("stats", stats))

    # Працівник.
    application.add_handler(CommandHandler("off", off_command))
    application.add_handler(CommandHandler("cancel", cancel_command))
    application.add_handler(CommandHandler("mydays", mydays))
    application.add_handler(CommandHandler("calendar", calendar_command))
    application.add_handler(CommandHandler("schedule", schedule))

    # Адмін.
    application.add_handler(CommandHandler("today", today_command))
    application.add_handler(CommandHandler("adminoff", adminoff))
    application.add_handler(CommandHandler("admincancel", admincancel))
    application.add_handler(CommandHandler("approve", approve_command))
    application.add_handler(CommandHandler("reject", reject_command))
    application.add_handler(CommandHandler("absence", absence))

    # Усі inline-кнопки.
    application.add_handler(
        CallbackQueryHandler(callback_router)
    )

    # Щоденний звіт о 22:40 за Києвом.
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
