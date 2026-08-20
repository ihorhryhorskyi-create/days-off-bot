
import os
import json
import logging
import calendar
from datetime import datetime, date, timedelta, time
from zoneinfo import ZoneInfo

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = 1050723278
TIMEZONE = ZoneInfo("Europe/Kyiv")
DATA_FILE = "data.json"

MAX_OFF_PER_DAY = 4
AUTO_OFF_PER_DAY = 2
MAX_EMPLOYEE_DAYS = 6
DAILY_BOOKING_LIMIT = 2

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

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
            k: (v.copy() if isinstance(v, dict) else list(v))
            for k, v in DEFAULT_DATA.items()
        }
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            result = json.load(f)
        for key, default in DEFAULT_DATA.items():
            if key not in result:
                result[key] = default.copy() if isinstance(default, dict) else list(default)
        return result
    except Exception:
        logger.exception("Помилка читання data.json")
        return {
            k: (v.copy() if isinstance(v, dict) else list(v))
            for k, v in DEFAULT_DATA.items()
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
        json.dump(data, f, ensure_ascii=False, indent=2)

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
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    return None

def format_date(d):
    return d.strftime("%d.%m.%Y")

def month_bounds(d):
    first = d.replace(day=1)
    last = d.replace(day=calendar.monthrange(d.year, d.month)[1])
    return first, last

def month_name_uk(month):
    names = [
        "", "Січень", "Лютий", "Березень", "Квітень", "Травень",
        "Червень", "Липень", "Серпень", "Вересень", "Жовтень",
        "Листопад", "Грудень"
    ]
    return names[month]

def normalize_username(value):
    value = value.strip()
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
    username = username_from_user(user)
    if username and chat:
        chat_ids[username] = chat.id
        save_data()

def is_admin(update):
    return bool(update.effective_user and update.effective_user.id == ADMIN_ID)

def is_admin_query(query):
    return bool(query and query.from_user and query.from_user.id == ADMIN_ID)

def employee_exists(username):
    return username in employees

def get_off_users(d):
    return list(days_off.get(date_key(d), []))

def get_pending_users(d):
    return list(pending.get(date_key(d), []))

def employee_off_count(username):
    return sum(username in users for users in days_off.values())

def employee_pending_count(username):
    return sum(username in users for users in pending.values())

def daily_booking_key(username, booking_day=None):
    if booking_day is None:
        booking_day = today()
    return f"{username}|{date_key(booking_day)}"

def daily_booking_count(username, booking_day=None):
    if booking_day is None:
        booking_day = today()
    key = daily_booking_key(username, booking_day)
    value = daily_bookings.get(key)
    if value is not None:
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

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
    daily_bookings[key] = daily_booking_count(username, booking_day) + 1

def decrement_daily_booking(username, booking_day=None):
    if booking_day is None:
        booking_day = today()
    key = daily_booking_key(username, booking_day)
    current = daily_booking_count(username, booking_day)
    if current <= 1:
        daily_bookings.pop(key, None)
    else:
        daily_bookings[key] = current - 1

def add_booking_history(username, off_date, booking_day=None, source="employee"):
    if booking_day is None:
        booking_day = today()
    history = booking_history.setdefault(username, [])
    history[:] = [
        item for item in history
        if item.get("off_date") != date_key(off_date)
    ]
    history.append({
        "off_date": date_key(off_date),
        "booking_day": date_key(booking_day),
        "source": source,
    })

def remove_booking_history(username, off_date):
    history = booking_history.get(username, [])
    removed = None
    kept = []
    target = date_key(off_date)

    for item in history:
        if item.get("off_date") == target and removed is None:
            removed = item
        else:
            kept.append(item)

    if kept:
        booking_history[username] = kept
    else:
        booking_history.pop(username, None)

    return removed

def is_self_booking_date_allowed(d):
    current = today()

    if d <= current:
        return False

    if d.year != current.year or d.month != current.month:
        return False

    first, last = month_bounds(current)

    if d == first or d == last:
        return False

    return True

def calendar_day_status(d, current_month=True, admin_mode=False):
    current = today()

    if d <= current:
        return "gray"

    if not admin_mode and not current_month:
        return "gray"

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

def calendar_button_text(d, current_month=True, admin_mode=False):
    status = calendar_day_status(d, current_month, admin_mode)

    icons = {
        "green": "🟢",
        "yellow": "🟡",
        "orange": "🟠",
        "red": "🔴",
        "gray": "⚪",
    }

    return f"{d.day} {icons.get(status, '⚪')}"

def calendar_keyboard(year, month, admin_mode=False, username=None):
    current = today()
    keyboard = []

    keyboard.append([
        InlineKeyboardButton(
            f"📅 {month_name_uk(month)} {year}",
            callback_data="noop",
        )
    ])

    keyboard.append([
        InlineKeyboardButton("Пн", callback_data="noop"),
        InlineKeyboardButton("Вт", callback_data="noop"),
        InlineKeyboardButton("Ср", callback_data="noop"),
        InlineKeyboardButton("Чт", callback_data="noop"),
        InlineKeyboardButton("Пт", callback_data="noop"),
        InlineKeyboardButton("Сб", callback_data="noop"),
        InlineKeyboardButton("Нд", callback_data="noop"),
    ])

    is_current_month = (
        year == current.year
        and month == current.month
    )

    for week in calendar.monthcalendar(year, month):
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
                admin_mode,
            )

            first, last = month_bounds(d)
            can_open = (
                d > current
                and d != first
                and d != last
                and (admin_mode or is_current_month)
            )
            callback = (
                f"day:{year}:{month}:{day_number}"
                if can_open
                else "noop"
            )

            row.append(
                InlineKeyboardButton(
                    calendar_button_text(
                        d,
                        is_current_month,
                        admin_mode,
                    ),
                    callback_data=callback,
                )
            )

        keyboard.append(row)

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
        is_self_booking_date_allowed(d)
        and len(off) < MAX_OFF_PER_DAY
        and employee_off_count(username) < MAX_EMPLOYEE_DAYS
        and daily_booking_count(username) < DAILY_BOOKING_LIMIT
    ):
        button_text = (
            "🏖 Забронювати"
            if len(off) < AUTO_OFF_PER_DAY
            else "📩 Подати заявку адміну"
        )

        keyboard.append([
            InlineKeyboardButton(
                button_text,
                callback_data=f"book:{date_key(d)}",
            )
        ])

    current = today()

    if d <= current:
        reason = "⚪ Ця дата вже минула або сьогодні."
    elif d.year != current.year or d.month != current.month:
        reason = (
            "⚪ Працівники можуть самостійно "
            "бронювати тільки дати поточного місяця."
        )
    else:
        first, last = month_bounds(current)

        if d == first:
            reason = "⬜ Перший день місяця заборонений."
        elif d == last:
            reason = "⬜ Останній день місяця заборонений."
        elif len(off) >= MAX_OFF_PER_DAY:
            reason = "⚪ На цю дату вже 4/4."
        elif employee_off_count(username) >= MAX_EMPLOYEE_DAYS:
            reason = (
                "⚠️ У тебе вже 6 вихідних. "
                "Додаткові — тільки через адміна."
            )
        elif daily_booking_count(username) >= DAILY_BOOKING_LIMIT:
            reason = (
                "⚠️ Сьогодні вже використано 2 бронювання. "
                "Нові будуть доступні після 00:00."
            )
        elif len(off) >= AUTO_OFF_PER_DAY:
            reason = (
                "ℹ️ Перші 2 місця зайняті. "
                "Третє/четверте місце потребує рішення адміністратора."
            )
        else:
            reason = ""

    if reason and not keyboard:
        keyboard.append([
            InlineKeyboardButton(
                "ℹ️ Інформація",
                callback_data="noop",
            )
        ])

    keyboard.append([
        InlineKeyboardButton(
            "◀️ До календаря",
            callback_data=f"month:{d.year}:{d.month}",
        )
    ])

    return InlineKeyboardMarkup(keyboard)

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
        f"🏖 ВИХІДНИЙ: {len(off)}/{MAX_OFF_PER_DAY}\n"
    )

    if off:
        text += "\n".join(f"• {u}" for u in off)
    else:
        text += "• Ніхто"

    text += "\n\n⏳ ОЧІКУЮТЬ АДМІНА:\n"

    if waiting:
        text += "\n".join(f"• {u}" for u in waiting)
    else:
        text += "• Немає"

    text += "\n\n💼 В РОБОТІ:\n"

    if working:
        text += "\n".join(f"• {u}" for u in working)
    else:
        text += "• Ніхто"

    if not admin_mode and username:
        text += (
            "\n\n📊 Твої вихідні: "
            f"{employee_off_count(username)}/{MAX_EMPLOYEE_DAYS}"
            "\n📌 Сьогоднішні бронювання: "
            f"{daily_booking_count(username)}/{DAILY_BOOKING_LIMIT}"
        )

    await query.edit_message_text(
        text,
        reply_markup=day_keyboard(
            d,
            username,
            admin_mode,
        ),
    )

async def calendar_command(update, context):
    remember_chat(update)

    username = username_from_user(
        update.effective_user
    )

    admin_mode = is_admin(update)

    if (
        not admin_mode
        and (
            not username
            or not employee_exists(username)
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
        "⚪ — 4/4 або недоступна дата",
        reply_markup=calendar_keyboard(
            current.year,
            current.month,
            admin_mode,
            username,
        ),
    )

async def calendar_callback(update, context):
    query = update.callback_query
    username = username_from_user(query.from_user)
    admin_mode = is_admin_query(query)

    if (
        not admin_mode
        and (
            not username
            or not employee_exists(username)
        )
    ):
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
            _, year, month = value.split(":")
            await query.edit_message_reply_markup(
                reply_markup=calendar_keyboard(
                    int(year),
                    int(month),
                    admin_mode,
                    username,
                )
            )
        except Exception:
            logger.exception("Помилка переходу календаря")
            await query.edit_message_text(
                "❌ Помилка календаря."
            )
        return

    if value.startswith("day:"):
        try:
            _, year, month, day_number = value.split(":")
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

def add_booking_for_admin(username, d):
    if not employee_exists(username):
        return False, "❌ Працівник не знайдений."

    if d <= today():
        return False, "❌ Можна додавати тільки майбутній вихідний."

    first, last = month_bounds(d)

    if d == first or d == last:
        return False, (
            "❌ Перший та останній день місяця "
            "заборонені."
        )

    key = date_key(d)
    off = days_off.setdefault(key, [])

    if username in off:
        return False, "ℹ️ Цей працівник вже має вихідний."

    if len(off) >= MAX_OFF_PER_DAY:
        return False, "❌ На цю дату вже 4/4."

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

    return True, (
        "✅ Адмін додав вихідний.\n\n"
        f"{username} — {format_date(d)}\n"
        f"Всього: {employee_off_count(username)}"
    )

async def book_for_employee(username, d, context):
    current = today()

    if not is_self_booking_date_allowed(d):
        return False, (
            "❌ Працівники можуть бронювати тільки "
            "майбутні дати поточного місяця.\n\n"
            "Перший і останній день місяця недоступні."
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
            "вже очікує рішення адміністратора."
        )

    if employee_off_count(username) >= MAX_EMPLOYEE_DAYS:
        return False, (
            "❌ У тебе вже 6 заброньованих вихідних.\n\n"
            "Додатковий вихідний може призначити "
            "тільки адміністратор."
        )

    if daily_booking_count(
        username,
        current,
    ) >= DAILY_BOOKING_LIMIT:
        return False, (
            "❌ Сьогодні ти вже використав 2 бронювання.\n\n"
            "Нові бронювання будуть доступні після 00:00."
        )

    if len(off) >= MAX_OFF_PER_DAY:
        return False, (
            "❌ На цю дату вже 4/4 працівники."
        )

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

        return True, (
            "✅ Вихідний заброньовано!\n\n"
            f"Дата: {format_date(d)}\n"
            f"Твої вихідні: "
            f"{employee_off_count(username)}/{MAX_EMPLOYEE_DAYS}\n"
            f"Сьогоднішні бронювання: "
            f"{daily_booking_count(username, current)}/"
            f"{DAILY_BOOKING_LIMIT}"
        )

    request_id = datetime.now(
        TIMEZONE
    ).strftime(
        "REQ-%Y%m%d-%H%M%S-%f"
    )

    requests[request_id] = {
        "username": username,
        "date": key,
        "created_at": now().isoformat(),
        "status": "pending",
        "source": "employee",
    }

    waiting.append(username)
    save_data()

    booked = employee_off_count(username)

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "✅ Підтвердити",
                callback_data=f"approve:{request_id}",
            ),
            InlineKeyboardButton(
                "❌ Відхилити",
                callback_data=f"reject:{request_id}",
            ),
        ]
    ])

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
    except Exception:
        logger.exception(
            "Не вдалося надіслати заявку адміну"
        )

    return True, (
        "⏳ Заявку відправлено адміністратору.\n\n"
        f"Дата: {format_date(d)}\n"
        f"Заброньовано: "
        f"{booked}/{MAX_EMPLOYEE_DAYS}\n"
        "Це місце потребує рішення адміністратора."
    )

async def book_callback(update, context):
    query = update.callback_query
    username = username_from_user(query.from_user)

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

    chat_ids[username] = query.message.chat.id
    save_data()

    d = parse_date(
        query.data.split(":", 1)[1]
    )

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

def cancel_employee_day(username, d):
    key = date_key(d)
    changed = False
    restored = False

    if username in days_off.get(key, []):
        days_off[key].remove(username)

        if not days_off[key]:
            days_off.pop(key, None)

        changed = True

        item = remove_booking_history(
            username,
            d,
        )

        if (
            item
            and item.get("booking_day")
            == date_key(today())
        ):
            decrement_daily_booking(
                username,
                today(),
            )
            restored = True

    if username in pending.get(key, []):
        pending[key].remove(username)

        if not pending[key]:
            pending.pop(key, None)

        changed = True

    if changed:
        save_data()

    return changed, restored

async def cancel_command(update, context):
    remember_chat(update)

    username = username_from_user(
        update.effective_user
    )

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

    changed, restored = cancel_employee_day(
        username,
        d,
    )

    if changed:
        message = "✅ Вихідний скасовано."

        if restored:
            message += (
                "\n\nОдне сьогоднішнє бронювання "
                "повернуто — ти можеш одразу "
                "вибрати іншу дату."
            )

        message += (
            f"\n\nДата: {format_date(d)}\n"
            f"Сьогодні використано: "
            f"{daily_booking_count(username)}/"
            f"{DAILY_BOOKING_LIMIT}"
        )

        await update.message.reply_text(message)
    else:
        await update.message.reply_text(
            "ℹ️ На цю дату немає твого "
            "вихідного або заявки."
        )

async def cancel_callback(update, context):
    query = update.callback_query

    username = username_from_user(
        query.from_user
    )

    if not username or not employee_exists(username):
        await query.answer(
            "❌ Ти не є працівником.",
            show_alert=True,
        )
        return

    d = parse_date(
        query.data.split(":", 1)[1]
    )

    if not d:
        await query.answer(
            "❌ Помилка дати.",
            show_alert=True,
        )
        return

    changed, restored = cancel_employee_day(
        username,
        d,
    )

    await query.answer(
        (
            "✅ Скасовано. Можна одразу "
            "вибрати іншу дату."
            if changed and restored
            else (
                "✅ Скасовано."
                if changed
                else "ℹ️ Нічого скасовувати."
            )
        ),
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

    username = username_from_user(
        update.effective_user
    )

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

    d = parse_date(
        context.args[0]
    )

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

async def mydays(update, context):
    remember_chat(update)

    username = username_from_user(
        update.effective_user
    )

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
        f"{daily_booking_count(username)}/"
        f"{DAILY_BOOKING_LIMIT}\n"
    )

    if booked:
        text += (
            "\n🏖 Заброньовані:\n"
            + "\n".join(
                f"• {format_date(d)}"
                for d in booked
            )
        )
    else:
        text += "\n🏖 Немає."

    if waiting:
        text += (
            "\n\n⏳ Очікують адміна:\n"
            + "\n".join(
                f"• {format_date(d)}"
                for d in waiting
            )
        )

    await update.message.reply_text(text)

async def add_employee(update, context):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Немає прав."
        )
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n/add @username"
        )
        return

    username = normalize_username(
        context.args[0]
    )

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
        await update.message.reply_text(
            "❌ Немає прав."
        )
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n/remove @username"
        )
        return

    username = normalize_username(
        context.args[0]
    )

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

    booking_history.pop(
        username,
        None,
    )

    chat_ids.pop(
        username,
        None,
    )

    for key in list(daily_bookings.keys()):
        value = daily_bookings.get(key)

        if isinstance(value, dict):
            value.pop(username, None)

            if not value:
                daily_bookings.pop(key, None)

        elif str(key).startswith(username + "|"):
            daily_bookings.pop(key, None)

    for request_id in list(requests.keys()):
        if requests[request_id].get("username") == username:
            requests.pop(request_id, None)

    for case_id in list(absence_cases.keys()):
        if absence_cases[case_id].get("username") == username:
            absence_cases.pop(case_id, None)

    save_data()

    await update.message.reply_text(
        f"✅ Працівника {username} видалено."
    )

async def people(update, context):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Немає прав."
        )
        return

    if not employees:
        await update.message.reply_text(
            "👥 Список працівників порожній."
        )
        return

    text = (
        "👥 ПРАЦІВНИКИ\n\n"
        + "\n".join(
            f"{i}. {u}"
            for i, u in enumerate(
                sorted(employees),
                1,
            )
        )
    )

    await update.message.reply_text(text)

def stats_text():
    lines = ["📊 КІЛЬКІСТЬ ВИХІДНИХ\n"]

    for username in sorted(employees):
        booked = employee_off_count(username)
        waiting = employee_pending_count(username)

        line = f"{username} — {booked}"

        if waiting:
            line += f" (+{waiting} очікує)"

        lines.append(line)

    return "\n".join(lines)

async def stats(update, context):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Немає прав."
        )
        return

    await update.message.reply_text(
        stats_text()
    )

async def adminoff(update, context):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Немає прав."
        )
        return

    if len(context.args) < 2:
        await update.message.reply_text(
            "Формат:\n/adminoff @username 25.08.2026"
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

    if not employee_exists(username):
        await update.message.reply_text(
            f"❌ {username} не є працівником."
        )
        return

    ok, message = add_booking_for_admin(
        username,
        d,
    )

    await update.message.reply_text(message)

    if ok and chat_ids.get(username):
        try:
            await context.bot.send_message(
                chat_id=chat_ids[username],
                text=(
                    "📅 Адміністратор додав "
                    "тобі вихідний.\n\n"
                    f"Дата: {format_date(d)}"
                ),
            )
        except Exception:
            logger.exception(
                "Помилка повідомлення працівнику"
            )

async def admincancel(update, context):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Немає прав."
        )
        return

    if len(context.args) < 2:
        await update.message.reply_text(
            "Формат:\n/admincancel @username 25.08.2026"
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

    if username not in days_off.get(key, []):
        await update.message.reply_text(
            "ℹ️ Вихідного на цю дату немає."
        )
        return

    days_off[key].remove(username)

    if not days_off[key]:
        days_off.pop(key, None)

    remove_booking_history(
        username,
        d,
    )

    save_data()

    await update.message.reply_text(
        "✅ Вихідний скасовано.\n\n"
        f"{username} — {format_date(d)}"
    )

    if chat_ids.get(username):
        try:
            await context.bot.send_message(
                chat_id=chat_ids[username],
                text=(
                    "❌ Адміністратор скасував "
                    "твій вихідний.\n\n"
                    f"Дата: {format_date(d)}"
                ),
            )
        except Exception:
            logger.exception(
                "Помилка повідомлення працівнику"
            )

async def approve_request(request_id, context):
    req = requests.get(request_id)

    if not req or req.get("status") != "pending":
        return (
            False,
            "ℹ️ Заявка вже оброблена."
        )

    username = req.get("username")
    d = parse_date(req.get("date"))

    if not username or not d:
        return (
            False,
            "❌ Помилка заявки."
        )

    key = date_key(d)
    off = days_off.setdefault(key, [])

    if (
        len(off) >= MAX_OFF_PER_DAY
        and username not in off
    ):
        return (
            False,
            "❌ На цю дату вже 4/4."
        )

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

    if chat_ids.get(username):
        try:
            await context.bot.send_message(
                chat_id=chat_ids[username],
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

    return (
        True,
        "✅ ЗАЯВКУ ПІДТВЕРДЖЕНО\n\n"
        f"Працівник: {username}\n"
        f"Дата: {format_date(d)}\n"
        f"Всього вихідних: "
        f"{employee_off_count(username)}"
    )

async def approve_callback(update, context):
    query = update.callback_query

    if not is_admin_query(query):
        await query.answer(
            "❌ Тільки адміністратор.",
            show_alert=True,
        )
        return

    await query.answer()

    request_id = query.data.split(
        ":",
        1,
    )[1]

    _, text = await approve_request(
        request_id,
        context,
    )

    await query.edit_message_text(text)

async def reject_request(request_id, context):
    req = requests.get(request_id)

    if not req or req.get("status") != "pending":
        return "ℹ️ Заявка вже оброблена."

    username = req["username"]
    d = parse_date(req["date"])
    key = date_key(d)

    if username in pending.get(key, []):
        pending[key].remove(username)

        if not pending[key]:
            pending.pop(key, None)

    req["status"] = "rejected"

    save_data()

    if chat_ids.get(username):
        try:
            await context.bot.send_message(
                chat_id=chat_ids[username],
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

    return (
        "❌ ЗАЯВКУ ВІДХИЛЕНО\n\n"
        f"Працівник: {username}\n"
        f"Дата: {format_date(d)}"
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

    request_id = query.data.split(
        ":",
        1,
    )[1]

    text = await reject_request(
        request_id,
        context,
    )

    await query.edit_message_text(text)

async def approve_command(update, context):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Немає прав."
        )
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n/approve ID"
        )
        return

    _, text = await approve_request(
        context.args[0],
        context,
    )

    await update.message.reply_text(text)

async def reject_command(update, context):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Немає прав."
        )
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n/reject ID"
        )
        return

    await update.message.reply_text(
        await reject_request(
            context.args[0],
            context,
        )
    )

async def absence(update, context):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Немає прав."
        )
        return

    if not context.args:
        await update.message.reply_text(
            "Формат:\n/absence @username"
        )
        return

    username = normalize_username(
        context.args[0]
    )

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

    case_id = datetime.now(
        TIMEZONE
    ).strftime(
        "ABS-%Y%m%d-%H%M%S-%f"
    )

    absence_cases[case_id] = {
        "username": username,
        "created_at": now().isoformat(),
        "status": "waiting_employee",
    }

    save_data()

    keyboard = []

    for d in future_days:
        keyboard.append([
            InlineKeyboardButton(
                f"❌ {format_date(d)}",
                callback_data=(
                    f"absence_select:"
                    f"{case_id}:"
                    f"{date_key(d)}"
                ),
            )
        ])

    chat_id = chat_ids.get(username)

    if not chat_id:
        await update.message.reply_text(
            "⚠️ Прогул зафіксовано, але бот "
            "не знає chat_id працівника.\n"
            f"{username} має відкрити бота "
            "та натиснути /start."
        )
        return

    try:
        await context.bot.send_message(
            chat_id=chat_id,
            text=(
                "⚠️ ПРОПУСК РОБОЧОЇ ЗМІНИ\n\n"
                "Адміністратор зафіксував твій прогул.\n\n"
                "За пропуск робочої зміни без вихідного "
                "буде скасовано один із твоїх "
                "майбутніх вихідних.\n\n"
                "⬇️ Обери САМ, який саме "
                "майбутній вихідний скасувати:"
            ),
            reply_markup=InlineKeyboardMarkup(
                keyboard
            ),
        )

        await update.message.reply_text(
            f"⚠️ Прогул {username} зафіксовано.\n\n"
            "Працівнику надіслано повідомлення "
            "для самостійного вибору вихідного."
        )

    except Exception:
        logger.exception(
            "Не вдалося повідомити працівника"
        )

        await update.message.reply_text(
            "❌ Не вдалося надіслати "
            "повідомлення працівнику."
        )

async def absence_select_callback(update, context):
    query = update.callback_query
    username = username_from_user(
        query.from_user
    )

    if not username or not employee_exists(username):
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

    _, case_id, date_value = parts

    case = absence_cases.get(case_id)

    if (
        not case
        or case.get("status")
        != "waiting_employee"
    ):
        await query.answer(
            "ℹ️ Цей прогул уже оброблено.",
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

    if (
        not d
        or username not in days_off.get(
            date_key(d),
            [],
        )
    ):
        await query.answer(
            "❌ Цей вихідний вже недоступний.",
            show_alert=True,
        )
        return

    key = date_key(d)

    days_off[key].remove(username)

    if not days_off[key]:
        days_off.pop(key, None)

    remove_booking_history(
        username,
        d,
    )

    case["status"] = "completed"
    case["cancelled_date"] = key
    case["completed_at"] = now().isoformat()

    save_data()

    await query.answer(
        "✅ Вихідний скасовано.",
        show_alert=True,
    )

    await query.edit_message_text(
        "⚠️ ПРОГУЛ ЗАФІКСОВАНО\n\n"
        f"Скасовано твій вихідний: "
        f"{format_date(d)}\n\n"
        "Ти сам обрав дату, яка була скасована."
    )

    try:
        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=(
                "⚠️ ПРОГУЛ ОБРОБЛЕНО\n\n"
                f"Працівник: {username}\n"
                f"Скасований вихідний: "
                f"{format_date(d)}"
            ),
        )
    except Exception:
        logger.exception(
            "Не вдалося повідомити адміністратора"
        )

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
        text += "\n".join(
            f"• {u}"
            for u in off
        )
    else:
        text += "• Ніхто"

    text += "\n\n💼 В РОБОТІ:\n"

    if working:
        text += "\n".join(
            f"• {u}"
            for u in working
        )
    else:
        text += "• Ніхто"

    return text

async def schedule(update, context):
    remember_chat(update)

    if not is_admin(update):
        username = username_from_user(
            update.effective_user
        )

        if (
            not username
            or not employee_exists(username)
        ):
            await update.message.reply_text(
                "❌ Ти не є працівником."
            )
            return

    await update.message.reply_text(
        schedule_text(
            today() + timedelta(days=1)
        )
    )

async def today_command(update, context):
    if not is_admin(update):
        await update.message.reply_text(
            "❌ Ця команда тільки "
            "для адміністратора."
        )
        return

    await update.message.reply_text(
        schedule_text(today())
    )

def cleanup_old_data():
    cutoff = today() - timedelta(days=60)

    for key in list(days_off.keys()):
        d = parse_date(key)
        if d and d < cutoff:
            days_off.pop(key, None)

    for key in list(pending.keys()):
        d = parse_date(key)
        if d and d < cutoff:
            pending.pop(key, None)

    for key in list(daily_bookings.keys()):
        if "|" in str(key):
            try:
                d = parse_date(
                    str(key).split("|", 1)[1]
                )
                if d and d < cutoff:
                    daily_bookings.pop(
                        key,
                        None,
                    )
            except Exception:
                pass

    for username in list(
        booking_history.keys()
    ):
        history = booking_history[username]

        filtered = []

        for item in history:
            d = parse_date(
                item.get("off_date", "")
            )

            if d and d >= cutoff:
                filtered.append(item)

        if filtered:
            booking_history[username] = filtered
        else:
            booking_history.pop(
                username,
                None,
            )

    for req_id in list(requests.keys()):
        created = requests[req_id].get(
            "created_at"
        )

        if created:
            try:
                created_dt = datetime.fromisoformat(
                    created
                )

                if (
                    now() - created_dt
                    > timedelta(days=30)
                ):
                    requests.pop(
                        req_id,
                        None,
                    )
            except Exception:
                pass

    save_data()

async def daily_report(context):
    try:
        cleanup_old_data()

        tomorrow = today() + timedelta(days=1)

        text = (
            "📢 ЩОДЕННИЙ ЗВІТ 22:40\n\n"
            f"{schedule_text(tomorrow)}\n\n"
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
            "Ти ще не доданий "
            "до списку працівників."
        )

async def help_command(update, context):
    await start(update, context)

async def callback_router(update, context):
    query = update.callback_query
    value = query.data or ""

    if (
        value == "noop"
        or value.startswith("month:")
        or value.startswith("day:")
    ):
        await calendar_callback(
            update,
            context,
        )
        return

    if value.startswith("book:"):
        await book_callback(
            update,
            context,
        )
        return

    if value.startswith("cancel:"):
        await cancel_callback(
            update,
            context,
        )
        return

    if value.startswith("approve:"):
        await approve_callback(
            update,
            context,
        )
        return

    if value.startswith("reject:"):
        await reject_callback(
            update,
            context,
        )
        return

    if value.startswith("absence_select:"):
        await absence_select_callback(
            update,
            context,
        )
        return

    await query.answer()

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

    application.add_handler(
        CommandHandler("start", start)
    )
    application.add_handler(
        CommandHandler("help", help_command)
    )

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

    application.add_handler(
        CallbackQueryHandler(callback_router)
    )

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

    print("Бот запущено...")
    application.run_polling()

if __name__ == "__main__":
    main()
