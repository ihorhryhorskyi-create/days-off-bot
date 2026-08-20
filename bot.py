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

# Твій Telegram ID адміністратора
ADMIN_ID = 1050723278

TIMEZONE = ZoneInfo("Europe/Kyiv")
DATA_FILE = "data.json"

# Максимум працівників з вихідним в один день
MAX_OFF_PER_DAY = 4

# Перші 2 місця працівник може бронювати без дозволу
AUTO_OFF_PER_DAY = 2

# Максимум звичайних вихідних у працівника
MAX_EMPLOYEE_DAYS = 6

# Працівник може зробити максимум 2 БРОНЮВАННЯ за один календарний день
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
        return DEFAULT_DATA.copy()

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

    except Exception as e:
        logger.exception("Помилка читання data.json: %s", e)
        return DEFAULT_DATA.copy()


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
# ЧАС / ДАТИ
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

    last_day = calendar.monthrange(
        d.year,
        d.month,
    )[1]

    last = d.replace(day=last_day)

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
    user = update.effective_user

    return bool(
        user and
        user.id == ADMIN_ID
    )


def is_admin_query(query):
    user = query.from_user

    return bool(
        user and
        user.id == ADMIN_ID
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
    count = 0

    for users in days_off.values():
        if username in users:
            count += 1

    return count


def employee_pending_count(username):
    count = 0

    for users in pending.values():
        if username in users:
            count += 1

    return count


# ============================================================
# ЩОДЕННИЙ ЛІМІТ БРОНЮВАНЬ
# ============================================================

def daily_booking_key(username, booking_day=None):
    if booking_day is None:
        booking_day = today()

    return f"{username}|{date_key(booking_day)}"


def daily_booking_count(username, booking_day=None):
    key = daily_booking_key(
        username,
        booking_day,
    )

    return int(
        daily_bookings.get(
            key,
            0,
        )
    )


def increment_daily_booking(
    username,
    booking_day=None,
):
    key = daily_booking_key(
        username,
        booking_day,
    )

    daily_bookings[key] = (
        daily_bookings.get(key, 0) + 1
    )


def decrement_daily_booking(
    username,
    booking_day=None,
):
    key = daily_booking_key(
        username,
        booking_day,
    )

    current = daily_bookings.get(
        key,
        0,
    )

    if current <= 1:
        daily_bookings.pop(
            key,
            None,
        )
    else:
        daily_bookings[key] = current - 1


# ============================================================
# ІСТОРІЯ БРОНЮВАНЬ
#
# Тут зберігаємо, В ЯКИЙ ДЕНЬ працівник зробив бронювання.
#
# Це головне виправлення:
#
# Якщо працівник сьогодні зробив 2 бронювання,
# а потім сьогодні скасував одне з них,
# одне денне бронювання повертається.
#
# Якщо він скасовує старе бронювання, зроблене вчора,
# сьогоднішній ліміт не змінюється.
# ============================================================

def add_booking_history(
    username,
    off_date,
    booking_day=None,
    source="employee",
):
    if booking_day is None:
        booking_day = today()

    item = {
        "off_date": date_key(off_date),
        "booking_day": date_key(booking_day),
        "source": source,
    }

    history = booking_history.setdefault(
        username,
        [],
    )

    history.append(item)


def remove_booking_history(
    username,
    off_date,
):
    history = booking_history.get(
        username,
        [],
    )

    target = date_key(off_date)

    for i in range(
        len(history) - 1,
        -1,
        -1,
    ):
        item = history[i]

        if item.get("off_date") == target:
            removed = history.pop(i)

            if not history:
                booking_history.pop(
                    username,
                    None,
                )

            return removed

    return None


def find_booking_history(
    username,
    off_date,
):
    history = booking_history.get(
        username,
        []

    )

    target = date_key(off_date)

    for item in history:
        if item.get("off_date") == target:
            return item

    return None


# ============================================================
# ПРАВИЛА САМОСТІЙНОГО БРОНЮВАННЯ
# ============================================================

def is_self_booking_date_allowed(d):
    current = today()

    # Тільки майбутня дата
    if d <= current:
        return False

    # Тільки поточний місяць
    if (
        d.year != current.year
        or d.month != current.month
    ):
        return False

    first, last = month_bounds(current)

    # Не можна перший день
    if d == first:
        return False

    # Не можна останній день
    if d == last:
        return False

    return True


# ============================================================
# REQUEST ID
# ============================================================

def create_request_id():
    return datetime.now(
        TIMEZONE
    ).strftime(
        "REQ-%Y%m%d-%H%M%S-%f"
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

    # Тільки майбутні дати
    if d <= current:
        return False, (
            "❌ Вихідний можна бронювати "
            "тільки на майбутню дату."
        )

    # Тільки поточний місяць
    if (
        d.year != current.year
        or d.month != current.month
    ):
        return False, (
            "❌ Працівники можуть самостійно "
            "бронювати тільки дати поточного місяця."
        )

    first, last = month_bounds(current)

    # Перший день
    if d == first:
        return False, (
            "❌ Перший день місяця "
            "недоступний для бронювання."
        )

    # Останній день
    if d == last:
        return False, (
            "❌ Останній день місяця "
            "недоступний для бронювання."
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

    # Уже має вихідний
    if username in off:
        return False, (
            f"ℹ️ {format_date(d)} "
            "вже заброньовано."
        )

    # Уже є заявка
    if username in waiting:
        return False, (
            f"⏳ Заявка на {format_date(d)} "
            "вже очікує рішення адміністратора."
        )

    # Максимум 6 власних вихідних
    if employee_off_count(username) >= MAX_EMPLOYEE_DAYS:
        return False, (
            "❌ У тебе вже 6 заброньованих "
            "вихідних.\n\n"
            "Додатковий вихідний може "
            "призначити тільки адміністратор."
        )

    # Максимум 2 бронювання саме СЬОГОДНІ
    #
    # ВАЖЛИВО:
    # після скасування бронювання, зробленого сьогодні,
    # цей лічильник буде зменшений.
    current_daily_count = daily_booking_count(
        username,
        current,
    )

    if current_daily_count >= DAILY_BOOKING_LIMIT:
        return False, (
            "❌ Сьогодні ти вже використав "
            "2 бронювання.\n\n"
            "Нові бронювання будуть доступні "
            "після 00:00."
        )

    # Загальна місткість дати
    if len(off) >= MAX_OFF_PER_DAY:
        return False, (
            "❌ На цю дату вже 4/4 працівники."
        )

    # Перші 2 місця — автоматично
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
            f"{employee_off_count(username)}/"
            f"{MAX_EMPLOYEE_DAYS}\n"
            f"Сьогоднішні бронювання: "
            f"{daily_booking_count(username, current)}/"
            f"{DAILY_BOOKING_LIMIT}"
        )

    # 3-тє та 4-те місце — тільки адмін
    request_id = create_request_id()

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

    keyboard = InlineKeyboardMarkup(
        [[
            InlineKeyboardButton(
                "✅ Підтвердити",
                callback_data=f"approve:{request_id}",
            ),
            InlineKeyboardButton(
                "❌ Відхилити",
                callback_data=f"reject:{request_id}",
            ),
        ]]
    )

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


# ============================================================
# СКАСУВАННЯ ПРАЦІВНИКОМ
# ============================================================

def cancel_employee_day(
    username,
    d,
):
    key = date_key(d)

    changed = False

    # --------------------------------------------
    # Підтверджений вихідний
    # --------------------------------------------

    if username in days_off.get(key, []):
        days_off[key].remove(username)

        if not days_off[key]:
            days_off.pop(
                key,
                None,
            )

        changed = True

        # Шукаємо, коли саме було зроблене бронювання
        history = remove_booking_history(
            username,
            d,
        )

        # ========================================
        # ГОЛОВНЕ ВИПРАВЛЕННЯ
        #
        # Якщо цей вихідний був заброньований
        # СЬОГОДНІ — повертаємо одне денне
        # бронювання.
        # ========================================

        if history:
            booking_day = parse_date(
                history.get("booking_day")
            )

            source = history.get(
                "source",
                "employee",
            )

            if (
                source == "employee"
                and booking_day == today()
            ):
                decrement_daily_booking(
                    username,
                    today(),
                )

        save_data()

        return True

    # --------------------------------------------
    # Заявка, яка ще очікує адміна
    # --------------------------------------------

    if username in pending.get(key, []):
        pending[key].remove(username)

        if not pending[key]:
            pending.pop(
                key,
                None,
            )

        # Позначаємо відповідну заявку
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


async def cancel_command(
    update,
    context,
):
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
    )

    if changed:
        await update.message.reply_text(
            "✅ Вихідний скасовано.\n\n"
            f"Дата: {format_date(d)}\n\n"
            "Якщо це було бронювання, "
            "зроблене сьогодні, одне денне "
            "бронювання тобі повернуто.\n\n"
            f"Сьогодні використано: "
            f"{daily_booking_count(username)}/"
            f"{DAILY_BOOKING_LIMIT}"
        )
    else:
        await update.message.reply_text(
            "ℹ️ На цю дату немає твого "
            "вихідного або заявки."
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

    if not username or not employee_exists(username):
        await query.answer(
            "❌ Ти не є працівником.",
            show_alert=True,
        )
        return

    _, value = query.data.split(
        ":",
        1,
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
    )

    if changed:
        await query.answer(
            "✅ Скасовано. Одне денне бронювання повернуто, якщо воно було зроблене сьогодні.",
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
# КАЛЕНДАР
#
# 🟢 = 0/4
# 🟡 = 1/4
# 🟠 = 2/4
# 🔴 = 3/4
# ⚪ = 4/4 або недоступна дата
#
# Минулі дати та сьогодні — сірі.
# Перший і останній день місяця — сірі.
# Працівники можуть бронювати тільки
# майбутні дати поточного місяця.
# ============================================================

def calendar_day_status(
    d,
    current_month=True,
):
    current = today()

    # --------------------------------------------------------
    # Минулі дати та сьогодні
    # --------------------------------------------------------
    if d <= current:
        return "gray"

    # --------------------------------------------------------
    # Перший та останній день будь-якого місяця
    # бронювати не можна
    # --------------------------------------------------------
    first = d.replace(day=1)

    last = d.replace(
        day=calendar.monthrange(
            d.year,
            d.month,
        )[1]
    )

    if d == first or d == last:
        return "gray"

    # --------------------------------------------------------
    # Кількість уже заброньованих вихідних
    # --------------------------------------------------------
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


def calendar_button_text(
    d,
    current_month=True,
):
    status = calendar_day_status(
        d,
        current_month,
    )

    # ВАЖЛИВО:
    # число ставимо ПЕРЕД emoji,
    # щоб Telegram на телефоні
    # не обрізав номер дати.

    if status == "green":
        icon = "🟢"

    elif status == "yellow":
        icon = "🟡"

    elif status == "orange":
        icon = "🟠"

    elif status == "red":
        icon = "🔴"

    else:
        icon = "⚪"

    return f"{d.day}{icon}"


def calendar_keyboard(
    year,
    month,
):
    current = today()

    keyboard = []

    # --------------------------------------------------------
    # Назва місяця
    # --------------------------------------------------------
    keyboard.append([
        InlineKeyboardButton(
            f"📅 {month_name_uk(month)} {year}",
            callback_data="noop",
        )
    ])

    # --------------------------------------------------------
    # Дні тижня
    # --------------------------------------------------------
    keyboard.append([
        InlineKeyboardButton(
            "Пн",
            callback_data="noop",
        ),
        InlineKeyboardButton(
            "Вт",
            callback_data="noop",
        ),
        InlineKeyboardButton(
            "Ср",
            callback_data="noop",
        ),
        InlineKeyboardButton(
            "Чт",
            callback_data="noop",
        ),
        InlineKeyboardButton(
            "Пт",
            callback_data="noop",
        ),
        InlineKeyboardButton(
            "Сб",
            callback_data="noop",
        ),
        InlineKeyboardButton(
            "Нд",
            callback_data="noop",
        ),
    ])

    # --------------------------------------------------------
    # Календар
    # --------------------------------------------------------
    cal = calendar.monthcalendar(
        year,
        month,
    )

    is_current_month = (
        year == current.year
        and month == current.month
    )

    for week in cal:
        row = []

        for day_number in week:

            # Порожня клітинка
            if day_number == 0:
                row.append(
                    InlineKeyboardButton(
                        " ",
                        callback_data="noop",
                    )
                )
                continue

            d = date(
                year,
                month,
                day_number,
            )

            status = calendar_day_status(
                d,
                is_current_month,
            )

            # ------------------------------------------------
            # СІРІ / НЕДОСТУПНІ ДАТИ
            # ------------------------------------------------
            if status == "gray":
                row.append(
                    InlineKeyboardButton(
                        f"{day_number}⚪",
                        callback_data="noop",
                    )
                )

            # ------------------------------------------------
            # АКТИВНІ ДАТИ
            # ------------------------------------------------
            else:
                row.append(
                    InlineKeyboardButton(
                        calendar_button_text(
                            d,
                            is_current_month,
                        ),
                        callback_data=(
                            f"day:"
                            f"{year}:"
                            f"{month}:"
                            f"{day_number}"
                        ),
                    )
                )

        keyboard.append(row)

    # --------------------------------------------------------
    # Навігація по місяцях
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


async def calendar_command(
    update,
    context,
):
    remember_chat(update)

    username = username_from_user(
        update.effective_user
    )

    if not is_admin(update):
        if (
            not username
            or not employee_exists(username)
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
        "⚪ — 4/4 або дата недоступна",
        reply_markup=calendar_keyboard(
            current.year,
            current.month,
        ),
    )


async def calendar_callback(
    update,
    context,
):
    query = update.callback_query

    username = username_from_user(
        query.from_user
    )

    if not is_admin_query(query):
        if (
            not username
            or not employee_exists(username)
        ):
            await query.answer(
                "❌ Ти не є працівником.",
                show_alert=True,
            )
            return

    await query.answer()

    value = query.data

    if value == "noop":
        return

    if value.startswith("month:"):
        _, y, m = value.split(":")

        await query.edit_message_reply_markup(
            reply_markup=calendar_keyboard(
                int(y),
                int(m),
            )
        )

        return

    if value.startswith("day:"):
        _, y, m, day_number = value.split(":")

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


# ============================================================
# ДЕНЬ
# ============================================================

async def show_day(
    query,
    d,
    username,
    admin,
):
    off = get_off_users(d)
    waiting = get_pending_users(d)

    text = (
        f"📅 {format_date(d)}\n\n"
        f"🏖 ВИХІДНИЙ: "
        f"{len(off)}/{MAX_OFF_PER_DAY}\n"
    )

    if off:
        text += "\n".join(
            f"• {u}"
            for u in off
        )
    else:
        text += "• Ніхто"

    if waiting:
        text += (
            "\n\n⏳ ОЧІКУЮТЬ РІШЕННЯ:\n"
            + "\n".join(
                f"• {u}"
                for u in waiting
            )
        )

    keyboard = []

    # --------------------------------------------
    # АДМІН
    # --------------------------------------------

    if admin:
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

        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(
                keyboard
            ),
        )

        return

    # --------------------------------------------
    # ПРАЦІВНИК
    # --------------------------------------------

    if username in off:
        keyboard.append([
            InlineKeyboardButton(
                "❌ Скасувати мій вихідний",
                callback_data=(
                    f"cancel:{date_key(d)}"
                ),
            )
        ])

    elif username in waiting:
        keyboard.append([
            InlineKeyboardButton(
                "❌ Скасувати заявку",
                callback_data=(
                    f"cancel:{date_key(d)}"
                ),
            )
        ])

    elif (
        is_self_booking_date_allowed(d)
        and len(off) < MAX_OFF_PER_DAY
        and employee_off_count(username)
        < MAX_EMPLOYEE_DAYS
        and daily_booking_count(username)
        < DAILY_BOOKING_LIMIT
    ):
        if len(off) < AUTO_OFF_PER_DAY:
            button_text = "🏖 Забронювати"
        else:
            button_text = (
                "📩 Подати заявку адміну"
            )

        keyboard.append([
            InlineKeyboardButton(
                button_text,
                callback_data=(
                    f"book:{date_key(d)}"
                ),
            )
        ])

    # --------------------------------------------
    # ПОЯСНЕННЯ
    # --------------------------------------------

    current = today()

    if d <= current:
        text += (
            "\n\n⚪ Ця дата вже минула "
            "або сьогодні."
        )

    elif (
        d.year != current.year
        or d.month != current.month
    ):
        text += (
            "\n\n⚪ Працівники можуть "
            "самостійно бронювати тільки "
            "дати поточного місяця."
        )

    else:
        first, last = month_bounds(current)

        if d == first:
            text += (
                "\n\n⬜ Перший день місяця "
                "заборонений."
            )

        elif d == last:
            text += (
                "\n\n⬜ Останній день місяця "
                "заборонений."
            )

        elif len(off) >= MAX_OFF_PER_DAY:
            text += (
                "\n\n⚪ На цю дату вже 4/4."
            )

        elif (
            employee_off_count(username)
            >= MAX_EMPLOYEE_DAYS
        ):
            text += (
                "\n\n⚠️ У тебе вже 6 вихідних."
                "\nДодаткові — тільки через адміна."
            )

        elif (
            daily_booking_count(username)
            >= DAILY_BOOKING_LIMIT
        ):
            text += (
                "\n\n⚠️ Сьогодні вже "
                "використано 2 бронювання."
                "\nНові будуть доступні "
                "після 00:00."
            )

        elif len(off) >= AUTO_OFF_PER_DAY:
            text += (
                "\n\nℹ️ Перші 2 місця зайняті."
                "\nТретє/четверте місце потребує "
                "рішення адміністратора."
            )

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

    await query.edit_message_text(
        text,
        reply_markup=InlineKeyboardMarkup(
            keyboard
        ),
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

    _, value = query.data.split(
        ":",
        1,
    )

    d = parse_date(value)

    if not d:
        await query.answer(
            "❌ Помилка дати.",
            show_alert=True,
        )
        return

    chat_ids[username] = query.message.chat.id
    save_data()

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

    await update.message.reply_text(
        message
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
        f"Сьогодні використано: "
        f"{daily_booking_count(username)}/"
        f"{DAILY_BOOKING_LIMIT}\n"
    )

    if booked:
        text += "\n🏖 Заброньовані:\n"

        for d in booked:
            text += (
                f"• {format_date(d)}\n"
            )
    else:
        text += "\n🏖 Немає.\n"

    if waiting:
        text += "\n⏳ Очікують адміна:\n"

        for d in waiting:
            text += (
                f"• {format_date(d)}\n"
            )

    await update.message.reply_text(
        text
    )


# ============================================================
# ПРАЦІВНИКИ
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
            "Формат:\n/remove @username"
        )
        return

    username = normalize_username(
        context.args[0]
    )

    if not employee_exists(username):
        await update.message.reply_text(
            f"❌ {username} не знайдений."
        )
        return

    employees.remove(username)

    # Прибираємо його майбутні вихідні
    for key in list(days_off.keys()):
        if username in days_off[key]:
            days_off[key].remove(username)

            if not days_off[key]:
                days_off.pop(
                    key,
                    None,
                )

    # Прибираємо очікування
    for key in list(pending.keys()):
        if username in pending[key]:
            pending[key].remove(username)

            if not pending[key]:
                pending.pop(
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

    save_data()

    await update.message.reply_text(
        f"✅ Працівника {username} видалено."
    )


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
            "👥 Список працівників порожній."
        )
        return

    text = "👥 ПРАЦІВНИКИ\n\n"

    for username in sorted(employees):
        text += (
            f"• {username}\n"
        )

    await update.message.reply_text(
        text
    )


# ============================================================
# СТАТИСТИКА
# ============================================================

def stats_text():
    if not employees:
        return (
            "📊 Список працівників порожній."
        )

    result = [
        "📊 ВИХІДНІ ПРАЦІВНИКІВ\n"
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

        waiting = employee_pending_count(
            username
        )

        line = (
            f"{username} — {booked}"
        )

        if waiting:
            line += (
                f" (+{waiting} очікує)"
            )

        result.append(line)

    return "\n".join(result)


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
        schedule_text(today())
    )


# ============================================================
# АДМІН: ADMINOFF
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
            "/adminoff @username 25.08.2026"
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

    key = date_key(d)

    off = days_off.setdefault(
        key,
        [],
    )

    if username in off:
        await update.message.reply_text(
            "ℹ️ Цей працівник вже має "
            "вихідний."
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
        f"{username} — {format_date(d)}\n"
        f"Всього: "
        f"{employee_off_count(username)}"
    )


# ============================================================
# АДМІН: ADMIN CANCEL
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
            "/admincancel @username 25.08.2026"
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
            "ℹ️ Вихідного на цю дату немає."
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

    remove_booking_history(
        username,
        d,
    )

    save_data()

    await update.message.reply_text(
        "✅ Вихідний скасовано.\n\n"
        f"{username} — {format_date(d)}"
    )


# ============================================================
# ЗАЯВКИ
# ============================================================

async def approve_callback(
    update,
    context,
):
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

    req = requests.get(
        request_id
    )

    if (
        not req
        or req.get("status") != "pending"
    ):
        await query.edit_message_text(
            "ℹ️ Заявка вже оброблена."
        )
        return

    username = req["username"]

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

    chat_id = chat_ids.get(
        username
    )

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
        except Exception as e:
            logger.exception(
                "Помилка повідомлення "
                "працівнику: %s",
                e,
            )


async def reject_callback(
    update,
    context,
):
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

    req = requests.get(
        request_id
    )

    if (
        not req
        or req.get("status") != "pending"
    ):
        await query.edit_message_text(
            "ℹ️ Заявка вже оброблена."
        )
        return

    username = req["username"]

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

    req["status"] = "rejected"

    save_data()

    await query.edit_message_text(
        "❌ ЗАЯВКУ ВІДХИЛЕНО\n\n"
        f"Працівник: {username}\n"
        f"Дата: {format_date(d)}"
    )

    chat_id = chat_ids.get(
        username
    )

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
        except Exception as e:
            logger.exception(
                "Помилка повідомлення "
                "працівнику: %s",
                e,
            )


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
            "Формат:\n/approve ID"
        )
        return

    request_id = context.args[0]

    req = requests.get(
        request_id
    )

    if (
        not req
        or req.get("status") != "pending"
    ):
        await update.message.reply_text(
            "❌ Активної заявки з таким ID немає."
        )
        return

    username = req["username"]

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
        f"Всього: "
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
                    "✅ Адміністратор підтвердив "
                    "твій вихідний.\n\n"
                    f"Дата: {format_date(d)}"
                ),
            )
        except Exception as e:
            logger.exception(
                "Помилка повідомлення: %s",
                e,
            )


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
            "Формат:\n/reject ID"
        )
        return

    request_id = context.args[0]

    req = requests.get(
        request_id
    )

    if (
        not req
        or req.get("status") != "pending"
    ):
        await update.message.reply_text(
            "❌ Активної заявки з таким ID немає."
        )
        return

    username = req["username"]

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

    req["status"] = "rejected"

    save_data()

    await update.message.reply_text(
        "❌ Заявку відхилено.\n\n"
        f"{username} — {format_date(d)}"
    )

    chat_id = chat_ids.get(
        username
    )

    if chat_id:
        try:
            await context.bot.send_message(
                chat_id=chat_id,
                text=(
                    "❌ Адміністратор відхилив "
                    "твою заявку.\n\n"
                    f"Дата: {format_date(d)}"
                ),
            )
        except Exception as e:
            logger.exception(
                "Помилка повідомлення: %s",
                e,
            )


# ============================================================
# ПРОГУЛ
#
# АДМІН:
# /absence @username
#
# Адмін НЕ вибирає дату.
#
# Працівник отримує повідомлення
# і САМ вибирає майбутній вихідний,
# який буде скасований.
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
            f"⚠️ У {username} немає "
            "майбутніх вихідних для скасування."
        )
        return

    # Створюємо case
    case_id = (
        f"ABS-"
        f"{datetime.now(TIMEZONE).strftime('%Y%m%d%H%M%S%f')}"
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

    chat_id = chat_ids.get(
        username
    )

    # Якщо працівник ще не відкривав бота,
    # бот не знає його chat_id.
    if not chat_id:
        await update.message.reply_text(
            "⚠️ Прогул створено, але я не можу "
            "надіслати повідомлення працівнику.\n\n"
            f"{username} має спочатку відкрити "
            "бота та натиснути /start."
        )
        return

    try:
        await context.bot.send_message(
            chat_id=chat_id,
            text=(
                "⚠️ ПРОПУСК РОБОЧОЇ ЗМІНИ\n\n"
                "Адміністратор зафіксував "
                "твій прогул.\n\n"
                "За пропуск робочої зміни без "
                "заздалегідь заброньованого "
                "вихідного буде скасовано один "
                "із твоїх майбутніх вихідних.\n\n"
                "⬇️ Обери сам, який саме "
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

    except Exception as e:
        logger.exception(
            "Не вдалося повідомити працівника: %s",
            e,
        )

        await update.message.reply_text(
            "❌ Не вдалося надіслати "
            "повідомлення працівнику."
        )


async def absence_select_callback(
    update,
    context,
):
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

    await query.answer()

    parts = query.data.split(
        ":",
        2,
    )

    if len(parts) != 3:
        await query.edit_message_text(
            "❌ Помилка."
        )
        return

    _, case_id, date_value = parts

    case = absence_cases.get(
        case_id
    )

    if not case:
        await query.edit_message_text(
            "ℹ️ Ця заявка вже недоступна."
        )
        return

    if case.get("status") != "waiting_employee":
        await query.edit_message_text(
            "ℹ️ Ця дія вже виконана."
        )
        return

    if case.get("username") != username:
        await query.answer(
            "❌ Це не твоя заявка.",
            show_alert=True,
        )
        return

    d = parse_date(
        date_value
    )

    if not d or d <= today():
        await query.edit_message_text(
            "❌ Цей вихідний уже не можна "
            "скасувати через прогул."
        )
        return

    key = date_key(d)

    if username not in days_off.get(
        key,
        [],
    ):
        await query.edit_message_text(
            "ℹ️ Цей вихідний уже був скасований."
        )
        return

    # Скасовуємо саме обраний працівником
    # майбутній вихідний.
    days_off[key].remove(
        username
    )

    if not days_off[key]:
        days_off.pop(
            key,
            None,
        )

    # Видаляємо історію цього бронювання
    remove_booking_history(
        username,
        d,
    )

    case["status"] = "completed"
    case["cancelled_date"] = key
    case["completed_at"] = now().isoformat()

    save_data()

    await query.edit_message_text(
        "⚠️ ПРОГУЛ ЗАФІКСОВАНО\n\n"
        "Ти сам обрав вихідний, "
        "який буде скасовано.\n\n"
        f"Скасовано: {format_date(d)}\n\n"
        "Твій інший вихідний не змінено."
    )

    # Повідомлення адміну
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
    except Exception as e:
        logger.exception(
            "Не вдалося повідомити адміна: %s",
            e,
        )


# ============================================================
# ЩОДЕННИЙ ЗВІТ О 22:40
# ============================================================

async def daily_report(
    context,
):
    try:
        d = today() + timedelta(
            days=1
        )

        text = (
            "📢 ЩОДЕННИЙ ЗВІТ\n\n"
            f"{schedule_text(d)}\n\n"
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

    except Exception as e:
        logger.exception(
            "Помилка щоденного звіту: %s",
            e,
        )


# ============================================================
# ОЧИЩЕННЯ СТАРИХ ЛІЧИЛЬНИКІВ
# ============================================================

def cleanup_old_data():
    current = today()

    # daily bookings
    for key in list(
        daily_bookings.keys()
    ):
        try:
            parts = key.split(
                "|",
                1,
            )

            if len(parts) != 2:
                daily_bookings.pop(
                    key,
                    None,
                )
                continue

            d = parse_date(
                parts[1]
            )

            if (
                d is None
                or d < current - timedelta(days=7)
            ):
                daily_bookings.pop(
                    key,
                    None,
                )

        except Exception:
            daily_bookings.pop(
                key,
                None,
            )

    # Старі заявки
    for req_id in list(
        requests.keys()
    ):
        req = requests[req_id]

        if req.get("status") != "pending":
            created = req.get(
                "created_at"
            )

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


# ============================================================
# START
# ============================================================

async def start(
    update,
    context,
):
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


async def help_command(
    update,
    context,
):
    await start(
        update,
        context,
    )


# ============================================================
# CALLBACK ROUTER
# ============================================================

async def callback_router(
    update,
    context,
):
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


# ============================================================
# MAIN
# ============================================================

def main():
    if not TOKEN:
        raise RuntimeError(
            "BOT_TOKEN не заданий.\n"
            "Додай BOT_TOKEN у Secrets / "
            "Environment Variables."
        )

    application = (
        Application.builder()
        .token(TOKEN)
        .build()
    )

    # --------------------------------------------
    # Основні
    # --------------------------------------------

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

    # --------------------------------------------
    # Працівники
    # --------------------------------------------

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

    # --------------------------------------------
    # Працівник
    # --------------------------------------------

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

    # --------------------------------------------
    # Адмін
    # --------------------------------------------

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

    # --------------------------------------------
    # Усі inline-кнопки
    # --------------------------------------------

    application.add_handler(
        CallbackQueryHandler(
            callback_router
        )
    )

    # --------------------------------------------
    # Щоденний звіт о 22:40
    # --------------------------------------------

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
