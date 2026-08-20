import os
import json
import logging
import calendar
from datetime import date, datetime, timedelta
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

# Максимум працівників, які можуть мати вихідний в один день
MAX_DAY_OFF = 4

# Максимальна загальна кількість вихідних працівника
MAX_EMPLOYEE_DAYS_OFF = 6

# Скільки дат працівник може забронювати за одну добу
DAILY_BOOKING_LIMIT = 2

# О 22:40 адміну надсилається розклад
DAILY_REPORT_HOUR = 22
DAILY_REPORT_MINUTE = 40


# ============================================================
# ЛОГУВАННЯ
# ============================================================

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)

logger = logging.getLogger(__name__)


# ============================================================
# ДАНІ
# ============================================================

def default_data():
    return {
        "employees": {},
        "days_off": {},
        "pending_requests": {},
        "absence_pending": {},
        "booking_usage": {},
        "last_report_date": None,
    }


def load_data():
    if not os.path.exists(DATA_FILE):
        return default_data()

    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        base = default_data()

        for key in base:
            if key not in data:
                data[key] = base[key]

        return data

    except Exception:
        logger.exception("Помилка читання data.json")
        return default_data()


def save_data():
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(
                DATA,
                f,
                ensure_ascii=False,
                indent=2,
            )
    except Exception:
        logger.exception("Помилка запису data.json")


DATA = load_data()


# ============================================================
# ДОПОМІЖНІ ФУНКЦІЇ
# ============================================================

MONTHS_UA = [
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


def now():
    return datetime.now(TIMEZONE)


def today():
    return now().date()


def date_key(d):
    return d.strftime("%Y-%m-%d")


def parse_date(value):
    return datetime.strptime(
        value,
        "%Y-%m-%d",
    ).date()


def format_date(d):
    return d.strftime("%d.%m.%Y")


def month_name_uk(month):
    return MONTHS_UA[month]


def month_bounds(d):
    first = d.replace(day=1)

    last_day = calendar.monthrange(
        d.year,
        d.month,
    )[1]

    last = d.replace(day=last_day)

    return first, last


def is_last_day_of_month(d):
    return d.day == calendar.monthrange(
        d.year,
        d.month,
    )[1]


def is_first_day_of_month(d):
    return d.day == 1


def is_blocked_calendar_date(d):
    """
    Заборонені:
    - усі минулі дати
    - сьогодні
    - перший день місяця
    - останній день місяця
    """

    if d <= today():
        return True

    if is_first_day_of_month(d):
        return True

    if is_last_day_of_month(d):
        return True

    return False


def username_of(user_id):
    employee = DATA["employees"].get(str(user_id))

    if not employee:
        return None

    return employee.get("username")


def display_name(user_id):
    employee = DATA["employees"].get(str(user_id))

    if not employee:
        return str(user_id)

    username = employee.get("username")

    if username:
        return f"@{username.lstrip('@')}"

    name = employee.get("name")

    if name:
        return name

    return str(user_id)


def all_bookings_for_employee(user_id):
    result = []

    for d_key, users in DATA["days_off"].items():
        if str(user_id) in [str(x) for x in users]:
            try:
                result.append(parse_date(d_key))
            except Exception:
                pass

    return sorted(result)


def future_bookings_for_employee(user_id):
    current = today()

    return [
        d
        for d in all_bookings_for_employee(user_id)
        if d > current
    ]


def employee_total_days(user_id):
    return len(
        all_bookings_for_employee(user_id)
    )


def day_bookings(d):
    return DATA["days_off"].get(
        date_key(d),
        [],
    )


def day_booking_count(d):
    return len(day_bookings(d))


def is_employee_booked(user_id, d):
    users = day_bookings(d)

    return str(user_id) in [
        str(x) for x in users
    ]


def add_booking(user_id, d):
    key = date_key(d)

    if key not in DATA["days_off"]:
        DATA["days_off"][key] = []

    if str(user_id) not in [
        str(x) for x in DATA["days_off"][key]
    ]:
        DATA["days_off"][key].append(
            str(user_id)
        )

    save_data()


def remove_booking(user_id, d):
    key = date_key(d)

    if key not in DATA["days_off"]:
        return

    DATA["days_off"][key] = [
        str(x)
        for x in DATA["days_off"][key]
        if str(x) != str(user_id)
    ]

    if not DATA["days_off"][key]:
        del DATA["days_off"][key]

    save_data()


# ============================================================
# ЛІМІТ ДВОХ БРОНЮВАНЬ НА ДОБУ
# ============================================================

def booking_usage_key(user_id):
    return f"{user_id}:{date_key(today())}"


def get_today_booking_usage(user_id):
    key = booking_usage_key(user_id)

    return int(
        DATA["booking_usage"].get(
            key,
            0,
        )
    )


def increase_booking_usage(user_id):
    key = booking_usage_key(user_id)

    DATA["booking_usage"][key] = (
        get_today_booking_usage(user_id) + 1
    )

    save_data()


def decrease_booking_usage(user_id):
    key = booking_usage_key(user_id)

    current = get_today_booking_usage(
        user_id
    )

    DATA["booking_usage"][key] = max(
        0,
        current - 1,
    )

    save_data()


def can_make_new_booking(user_id):
    return (
        get_today_booking_usage(user_id)
        < DAILY_BOOKING_LIMIT
    )


# ============================================================
# ПЕРЕВІРКА МОЖЛИВОСТІ БРОНЮВАННЯ
# ============================================================

def booking_error(user_id, d):
    current = today()

    if d <= current:
        return "Не можна бронювати сьогодні або минулу дату."

    # Не можна бронювати перший/останній день
    if is_first_day_of_month(d):
        return (
            "Не можна бронювати перший день місяця."
        )

    if is_last_day_of_month(d):
        return (
            "Не можна бронювати останній день місяця."
        )

    # Не можна бронювати наступний місяць
    if (
        d.year != current.year
        or d.month != current.month
    ):
        return (
            "Вихідні можна бронювати тільки "
            "в поточному календарному місяці."
        )

    # Вже заброньовано цим працівником
    if is_employee_booked(user_id, d):
        return (
            "Цей вихідний уже заброньований тобою."
        )

    # Максимум 4 людини на одну дату
    if day_booking_count(d) >= MAX_DAY_OFF:
        return (
            "На цю дату вже заброньовано "
            "максимальні 4 вихідні."
        )

    # Максимум 6 загалом
    if (
        employee_total_days(user_id)
        >= MAX_EMPLOYEE_DAYS_OFF
    ):
        return (
            "У тебе вже є максимальні "
            "6 заброньованих вихідних."
        )

    # Два бронювання на добу
    if not can_make_new_booking(user_id):
        return (
            "⚠️ Сьогодні вже використано 2 "
            "бронювання.\n\n"
            "Нові будуть доступні після 00:00."
        )

    return None


# ============================================================
# КАЛЕНДАР
# ============================================================

def calendar_color(d):
    """
    🟢 0/4
    🟡 1/4
    🟠 2/4
    🔴 3/4
    ⚪ 4/4 або недоступна дата
    """

    if is_blocked_calendar_date(d):
        return "⚪"

    count = day_booking_count(d)

    if count == 0:
        return "🟢"

    if count == 1:
        return "🟡"

    if count == 2:
        return "🟠"

    if count == 3:
        return "🔴"

    return "⚪"


def calendar_button(d):
    color = calendar_color(d)

    # Число ПЕРЕД емодзі.
    # Це виправляє проблему на iPhone,
    # де число після емодзі могло обрізатися.
    text = f"{d.day} {color}"

    if is_blocked_calendar_date(d):
        return InlineKeyboardButton(
            text,
            callback_data="noop",
        )

    if day_booking_count(d) >= MAX_DAY_OFF:
        return InlineKeyboardButton(
            text,
            callback_data="noop",
        )

    return InlineKeyboardButton(
        text,
        callback_data=(
            f"day:{d.year}:{d.month}:{d.day}"
        ),
    )


def calendar_keyboard(
    year,
    month,
):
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

    weeks = calendar.monthcalendar(
        year,
        month,
    )

    for week in weeks:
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

            d = date(
                year,
                month,
                day_number,
            )

            row.append(
                calendar_button(d)
            )

        keyboard.append(row)

    previous = (
        date(year, month, 1)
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
                f"month:{previous.year}:"
                f"{previous.month}"
            ),
        ),
        InlineKeyboardButton(
            "📍 Поточний",
            callback_data=(
                f"month:{current.year}:"
                f"{current.month}"
            ),
        ),
        InlineKeyboardButton(
            "▶️",
            callback_data=(
                f"month:{next_month.year}:"
                f"{next_month.month}"
            ),
        ),
    ])

    return InlineKeyboardMarkup(
        keyboard
    )


# ============================================================
# КАЛЕНДАР ТЕКСТ
# ============================================================

def calendar_legend():
    return (
        "🟢 — 0/4, всі місця вільні\n"
        "🟡 — 1/4, зайняте 1 місце\n"
        "🟠 — 2/4, зайнято 2 місця\n"
        "🔴 — 3/4, зайнято 3 місця\n"
        "⚪ — 4/4 або дата недоступна\n\n"
        "⚪ Минулі дати, сьогодні, "
        "1-е та останнє число місяця "
        "недоступні."
    )


async def show_calendar(
    update,
    context,
    year=None,
    month=None,
):
    current = today()

    if year is None:
        year = current.year

    if month is None:
        month = current.month

    text = (
        "📅 КАЛЕНДАР ВИХІДНИХ\n\n"
        + calendar_legend()
    )

    keyboard = calendar_keyboard(
        year,
        month,
    )

    if update.callback_query:
        try:
            await update.callback_query.edit_message_text(
                text,
                reply_markup=keyboard,
            )
        except Exception:
            pass
    else:
        await update.message.reply_text(
            text,
            reply_markup=keyboard,
        )


# ============================================================
# /START
# ============================================================

async def start_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    user = update.effective_user

    if str(user.id) not in DATA["employees"]:
        if user.id == ADMIN_ID:
            pass
        else:
            await update.message.reply_text(
                "Ти ще не доданий до списку працівників.\n\n"
                "Звернися до адміністратора."
            )
            return

    await update.message.reply_text(
        f"Привіт, {user.first_name}!\n\n"
        "📅 Це бот для бронювання вихідних.\n\n"
        "/calendar — календар\n"
        "/mydays — мої вихідні\n"
        "/help — допомога"
    )


# ============================================================
# /CALENDAR
# ============================================================

async def calendar_command(
    update,
    context,
):
    if (
        update.effective_user.id != ADMIN_ID
        and str(update.effective_user.id)
        not in DATA["employees"]
    ):
        await update.message.reply_text(
            "Ти не доданий як працівник."
        )
        return

    await show_calendar(
        update,
        context,
    )


# ============================================================
# КЛІК ПО КАЛЕНДАРЮ
# ============================================================

async def calendar_callback(
    update,
    context,
):
    query = update.callback_query

    await query.answer()

    user_id = query.from_user.id

    data = query.data

    if data == "noop":
        return

    if data.startswith("month:"):
        _, year, month = data.split(":")

        await show_calendar(
            update,
            context,
            int(year),
            int(month),
        )

        return

    if data.startswith("day:"):
        _, year, month, day_number = data.split(":")

        d = date(
            int(year),
            int(month),
            int(day_number),
        )

        await process_booking_click(
            query,
            user_id,
            d,
        )


# ============================================================
# БРОНЮВАННЯ
# ============================================================

async def process_booking_click(
    query,
    user_id,
    d,
):
    if (
        user_id != ADMIN_ID
        and str(user_id) not in DATA["employees"]
    ):
        await query.answer(
            "Ти не є працівником.",
            show_alert=True,
        )
        return

    # --------------------------------------------------------
    # АДМІН
    # --------------------------------------------------------

    if user_id == ADMIN_ID:
        await query.answer(
            "Адмін не бронює вихідні через календар.",
            show_alert=True,
        )
        return

    error = booking_error(
        user_id,
        d,
    )

    if error:
        await query.answer(
            error,
            show_alert=True,
        )
        return

    # --------------------------------------------------------
    # Перевірка ще раз перед записом
    # --------------------------------------------------------

    if day_booking_count(d) >= MAX_DAY_OFF:
        await query.answer(
            "На цю дату вже 4 працівники.",
            show_alert=True,
        )
        return

    if employee_total_days(user_id) >= MAX_EMPLOYEE_DAYS_OFF:
        await query.answer(
            "У тебе вже 6 вихідних.",
            show_alert=True,
        )
        return

    # --------------------------------------------------------
    # Бронювання
    # --------------------------------------------------------

    add_booking(
        user_id,
        d,
    )

    increase_booking_usage(
        user_id
    )

    await query.answer(
        f"Вихідний {format_date(d)} заброньовано.",
        show_alert=True,
    )

    # Оновлюємо календар
    current = today()

    try:
        await query.edit_message_text(
            "📅 КАЛЕНДАР ВИХІДНИХ\n\n"
            + calendar_legend(),
            reply_markup=calendar_keyboard(
                current.year,
                current.month,
            ),
        )
    except Exception:
        pass


# ============================================================
# /MYDAYS
# ============================================================

async def mydays_command(
    update,
    context,
):
    user_id = update.effective_user.id

    if (
        user_id != ADMIN_ID
        and str(user_id) not in DATA["employees"]
    ):
        await update.message.reply_text(
            "Ти не доданий як працівник."
        )
        return

    days = future_bookings_for_employee(
        user_id
    )

    if not days:
        await update.message.reply_text(
            "У тебе немає майбутніх вихідних."
        )
        return

    text = (
        f"📅 Твої майбутні вихідні: "
        f"{len(days)}/{MAX_EMPLOYEE_DAYS_OFF}\n\n"
    )

    for d in days:
        text += (
            f"• {format_date(d)}\n"
        )

    text += (
        "\nНатисни дату, якщо хочеш її скасувати."
    )

    keyboard = []

    for d in days:
        keyboard.append([
            InlineKeyboardButton(
                format_date(d),
                callback_data=(
                    f"cancel_my:{d.year}:"
                    f"{d.month}:{d.day}"
                ),
            )
        ])

    await update.message.reply_text(
        text,
        reply_markup=InlineKeyboardMarkup(
            keyboard
        ),
    )


# ============================================================
# СКАСУВАННЯ ВИХІДНОГО
# ============================================================

async def cancel_my_callback(
    update,
    context,
):
    query = update.callback_query

    await query.answer()

    user_id = query.from_user.id

    _, year, month, day_number = (
        query.data.split(":")
    )

    d = date(
        int(year),
        int(month),
        int(day_number),
    )

    if not is_employee_booked(
        user_id,
        d,
    ):
        await query.edit_message_text(
            "Цей вихідний уже скасований."
        )
        return

    # --------------------------------------------------------
    # ВАЖЛИВА ЛОГІКА:
    #
    # Якщо працівник скасовує бронювання,
    # яке він зробив СЬОГОДНІ,
    # йому повертається одне денне бронювання.
    #
    # Тобто він може одразу забронювати іншу дату.
    # --------------------------------------------------------

    made_today = (
        d > today()
    )

    remove_booking(
        user_id,
        d,
    )

    # Якщо скасовано сьогоднішнє бронювання,
    # повертаємо одне використане бронювання.
    #
    # booking_usage рахує саме кількість бронювань,
    # зроблених протягом поточної доби.
    if made_today:
        decrease_booking_usage(
            user_id
        )

    await query.edit_message_text(
        f"✅ Вихідний {format_date(d)} скасовано.\n\n"
        "Ти можеш забронювати іншу дату "
        "замість скасованої."
    )


# ============================================================
# /MYDAYS З КНОПКАМИ
# ============================================================

async def mydays_buttons(
    update,
    context,
):
    query = update.callback_query

    await query.answer()

    user_id = query.from_user.id

    days = future_bookings_for_employee(
        user_id
    )

    if not days:
        await query.edit_message_text(
            "У тебе немає майбутніх вихідних."
        )
        return

    keyboard = []

    for d in days:
        keyboard.append([
            InlineKeyboardButton(
                format_date(d),
                callback_data=(
                    f"cancel_my:{d.year}:"
                    f"{d.month}:{d.day}"
                ),
            )
        ])

    await query.edit_message_text(
        "Обери вихідний, який хочеш скасувати:",
        reply_markup=InlineKeyboardMarkup(
            keyboard
        ),
    )


# ============================================================
# АДМІН: ДОДАТИ ПРАЦІВНИКА
# ============================================================

async def add_employee_command(
    update,
    context,
):
    if update.effective_user.id != ADMIN_ID:
        return

    if not context.args:
        await update.message.reply_text(
            "Використання:\n"
            "/add @username"
        )
        return

    username = context.args[0].lstrip("@")

    # Якщо передали ID
    if len(context.args) >= 2:
        try:
            user_id = int(context.args[1])
        except ValueError:
            user_id = None
    else:
        user_id = None

    if user_id is None:
        await update.message.reply_text(
            "Потрібно вказати Telegram ID працівника.\n\n"
            "Наприклад:\n"
            "/add @username 123456789"
        )
        return

    DATA["employees"][str(user_id)] = {
        "username": username,
        "name": username,
        "added_at": datetime.now(
            TIMEZONE
        ).isoformat(),
    }

    save_data()

    await update.message.reply_text(
        f"✅ Працівника @{username} додано.\n"
        f"ID: {user_id}"
    )


# ============================================================
# АДМІН: ВИДАЛИТИ ПРАЦІВНИКА
# ============================================================

async def remove_employee_command(
    update,
    context,
):
    if update.effective_user.id != ADMIN_ID:
        return

    if not context.args:
        await update.message.reply_text(
            "Використання:\n"
            "/remove @username"
        )
        return

    target = context.args[0].lstrip("@")

    found_id = None

    for user_id, employee in DATA["employees"].items():
        if (
            employee.get("username", "").lstrip("@").lower()
            == target.lower()
        ):
            found_id = user_id
            break

    if found_id is None:
        await update.message.reply_text(
            "Працівника не знайдено."
        )
        return

    # Видаляємо працівника
    del DATA["employees"][found_id]

    # Видаляємо його майбутні вихідні
    for key in list(DATA["days_off"].keys()):
        DATA["days_off"][key] = [
            x
            for x in DATA["days_off"][key]
            if str(x) != str(found_id)
        ]

        if not DATA["days_off"][key]:
            del DATA["days_off"][key]

    save_data()

    await update.message.reply_text(
        f"✅ Працівника @{target} видалено."
    )


# ============================================================
# АДМІН: СПИСОК ПРАЦІВНИКІВ
# ============================================================

async def people_command(
    update,
    context,
):
    if update.effective_user.id != ADMIN_ID:
        return

    if not DATA["employees"]:
        await update.message.reply_text(
            "Список працівників порожній."
        )
        return

    text = "👥 ПРАЦІВНИКИ\n\n"

    employees = []

    for user_id, employee in DATA["employees"].items():
        days = employee_total_days(
            user_id
        )

        username = employee.get(
            "username",
            user_id,
        )

        employees.append(
            (
                username.lower(),
                f"@{username} — {days}",
            )
        )

    employees.sort()

    for _, line in employees:
        text += line + "\n"

    await update.message.reply_text(
        text
    )


# ============================================================
# АДМІН: ПОВНИЙ КАЛЕНДАР МІСЯЦЯ
# ============================================================

async def admin_month_command(
    update,
    context,
):
    if update.effective_user.id != ADMIN_ID:
        return

    current = today()

    text = (
        f"📊 ВИХІДНІ ЗА "
        f"{month_name_uk(current.month)} "
        f"{current.year}\n\n"
    )

    for day_number in range(
        1,
        calendar.monthrange(
            current.year,
            current.month,
        )[1] + 1,
    ):
        d = date(
            current.year,
            current.month,
            day_number,
        )

        users = day_bookings(d)

        if not users:
            continue

        text += (
            f"📅 {format_date(d)} — "
            f"{len(users)}/{MAX_DAY_OFF}\n"
        )

        for user_id in users:
            text += (
                f"   • {display_name(user_id)}\n"
            )

        text += "\n"

    if text.endswith(
        f"{month_name_uk(current.month)} "
        f"{current.year}\n\n"
    ):
        text += "Вихідних ще немає."

    await update.message.reply_text(
        text
    )


# ============================================================
# АДМІН: ЗАЯВКИ
# ============================================================

async def request_day_command(
    update,
    context,
):
    user_id = update.effective_user.id

    if (
        user_id != ADMIN_ID
        and str(user_id) not in DATA["employees"]
    ):
        return

    if not context.args:
        await update.message.reply_text(
            "Використання:\n"
            "/request 25.08.2026"
        )
        return

    try:
        d = datetime.strptime(
            context.args[0],
            "%d.%m.%Y",
        ).date()
    except ValueError:
        await update.message.reply_text(
            "Неправильний формат дати.\n"
            "Приклад: /request 25.08.2026"
        )
        return

    if user_id == ADMIN_ID:
        await update.message.reply_text(
            "Адміну не потрібно створювати заявку."
        )
        return

    # Перевіряємо базові обмеження,
    # крім денного ліміту та загального ліміту,
    # бо заявка може бути передана адміну.
    if d <= today():
        await update.message.reply_text(
            "Не можна подавати заявку на минулу дату."
        )
        return

    if d.year != today().year or d.month != today().month:
        await update.message.reply_text(
            "Заявку можна подавати тільки "
            "на поточний календарний місяць."
        )
        return

    if is_first_day_of_month(d):
        await update.message.reply_text(
            "Перший день місяця недоступний."
        )
        return

    if is_last_day_of_month(d):
        await update.message.reply_text(
            "Останній день місяця недоступний."
        )
        return

    if is_employee_booked(
        user_id,
        d,
    ):
        await update.message.reply_text(
            "Цей вихідний уже заброньований."
        )
        return

    if day_booking_count(d) >= MAX_DAY_OFF:
        await update.message.reply_text(
            "На цю дату вже немає місця."
        )
        return

    if employee_total_days(user_id) >= MAX_EMPLOYEE_DAYS_OFF:
        await update.message.reply_text(
            "У тебе вже 6 вихідних."
        )
        return

    request_id = (
        f"{user_id}:{date_key(d)}"
    )

    DATA["pending_requests"][request_id] = {
        "user_id": str(user_id),
        "date": date_key(d),
        "created_at": now().isoformat(),
    }

    save_data()

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "✅ Схвалити",
                callback_data=(
                    f"approve:{request_id}"
                ),
            ),
            InlineKeyboardButton(
                "❌ Відхилити",
                callback_data=(
                    f"reject:{request_id}"
                ),
            ),
        ]
    ])

    await update.message.reply_text(
        f"📨 Заявку відправлено адміну.\n\n"
        f"Дата: {format_date(d)}"
    )

    await context.bot.send_message(
        ADMIN_ID,
        f"📨 НОВА ЗАЯВКА НА ВИХІДНИЙ\n\n"
        f"Працівник: {display_name(user_id)}\n"
        f"Заброньовано зараз: "
        f"{employee_total_days(user_id)}/"
        f"{MAX_EMPLOYEE_DAYS_OFF}\n"
        f"Дата: {format_date(d)}\n"
        f"На цю дату: "
        f"{day_booking_count(d)}/{MAX_DAY_OFF}",
        reply_markup=keyboard,
    )


# ============================================================
# СХВАЛЕННЯ / ВІДХИЛЕННЯ ЗАЯВКИ
# ============================================================

async def request_callback(
    update,
    context,
):
    query = update.callback_query

    if query.from_user.id != ADMIN_ID:
        await query.answer(
            "Тільки адміністратор.",
            show_alert=True,
        )
        return

    await query.answer()

    action, request_id = query.data.split(
        ":",
        1,
    )

    request = DATA["pending_requests"].get(
        request_id
    )

    if not request:
        await query.edit_message_text(
            "Ця заявка вже оброблена."
        )
        return

    user_id = int(
        request["user_id"]
    )

    d = parse_date(
        request["date"]
    )

    if action == "approve":

        if is_employee_booked(
            user_id,
            d,
        ):
            del DATA["pending_requests"][
                request_id
            ]
            save_data()

            await query.edit_message_text(
                "Заявка вже була заброньована."
            )
            return

        if day_booking_count(d) >= MAX_DAY_OFF:
            await query.edit_message_text(
                "❌ Неможливо схвалити.\n"
                "На цю дату вже 4 працівники."
            )
            return

        if employee_total_days(user_id) >= MAX_EMPLOYEE_DAYS_OFF:
            await query.edit_message_text(
                "❌ Працівник уже має 6 вихідних."
            )
            return

        add_booking(
            user_id,
            d,
        )

        del DATA["pending_requests"][
            request_id
        ]

        save_data()

        await query.edit_message_text(
            f"✅ Заявку схвалено.\n\n"
            f"Працівник: {display_name(user_id)}\n"
            f"Дата: {format_date(d)}\n"
            f"Всього вихідних: "
            f"{employee_total_days(user_id)}/"
            f"{MAX_EMPLOYEE_DAYS_OFF}"
        )

        try:
            await context.bot.send_message(
                user_id,
                f"✅ Адмін схвалив твій вихідний.\n\n"
                f"📅 {format_date(d)}\n\n"
                f"Всього вихідних: "
                f"{employee_total_days(user_id)}/"
                f"{MAX_EMPLOYEE_DAYS_OFF}",
            )
        except Exception:
            pass

    elif action == "reject":

        del DATA["pending_requests"][
            request_id
        ]

        save_data()

        await query.edit_message_text(
            f"❌ Заявку відхилено.\n\n"
            f"Працівник: {display_name(user_id)}\n"
            f"Дата: {format_date(d)}"
        )

        try:
            await context.bot.send_message(
                user_id,
                f"❌ Твою заявку на вихідний "
                f"{format_date(d)} відхилено адміністратором.",
            )
        except Exception:
            pass


# ============================================================
# ПРОГУЛ
# ============================================================

async def absence_command(
    update,
    context,
):
    """
    Адмін лише фіксує прогул.

    /absence @username

    Після цього повідомлення отримує САМ ПРАЦІВНИК.
    Адмін не вибирає вихідний.
    Працівник сам натискає майбутній вихідний,
    який потрібно скасувати.
    """

    if update.effective_user.id != ADMIN_ID:
        return

    if not context.args:
        await update.message.reply_text(
            "Використання:\n"
            "/absence @username"
        )
        return

    username = context.args[0].lstrip("@")

    found_id = None

    for user_id, employee in DATA["employees"].items():
        if (
            employee.get("username", "")
            .lstrip("@")
            .lower()
            == username.lower()
        ):
            found_id = int(user_id)
            break

    if found_id is None:
        await update.message.reply_text(
            "Працівника не знайдено."
        )
        return

    future_days = future_bookings_for_employee(
        found_id
    )

    if not future_days:
        await update.message.reply_text(
            f"⚠️ Прогул зафіксовано для "
            f"@{username}, але майбутніх "
            f"вихідних для скасування немає."
        )

        try:
            await context.bot.send_message(
                found_id,
                "⚠️ ПРОГУЛ ЗАФІКСОВАНО\n\n"
                "Адміністратор зафіксував "
                "пропуск робочої зміни без вихідного.\n\n"
                "У тебе немає майбутніх "
                "заброньованих вихідних, "
                "тому скасувати зараз нічого.",
            )
        except Exception:
            pass

        return

    DATA["absence_pending"][
        str(found_id)
    ] = {
        "user_id": str(found_id),
        "created_at": now().isoformat(),
    }

    save_data()

    keyboard = []

    for d in future_days:
        keyboard.append([
            InlineKeyboardButton(
                f"📅 {format_date(d)}",
                callback_data=(
                    f"absence_cancel:"
                    f"{d.year}:"
                    f"{d.month}:"
                    f"{d.day}"
                ),
            )
        ])

    keyboard.append([
        InlineKeyboardButton(
            "❌ Не скасовувати",
            callback_data="absence_ignore",
        )
    ])

    # ВАЖЛИВО:
    # повідомлення йде працівнику, а не адміну.
    try:
        await context.bot.send_message(
            found_id,
            "⚠️ ПРОГУЛ ЗАФІКСОВАНО\n\n"
            "Адміністратор зафіксував "
            "пропуск робочої зміни без вихідного.\n\n"
            "За це один із твоїх майбутніх "
            "заброньованих вихідних має бути "
            "скасований.\n\n"
            "👉 Ти сам обираєш, який саме "
            "майбутній вихідний скасувати.",
            reply_markup=InlineKeyboardMarkup(
                keyboard
            ),
        )

        await update.message.reply_text(
            f"✅ Прогул @{username} зафіксовано.\n"
            "Працівнику відправлено повідомлення "
            "для самостійного вибору вихідного."
        )

    except Exception as e:
        logger.exception(
            "Не вдалося повідомити працівника"
        )

        await update.message.reply_text(
            f"⚠️ Прогул зафіксовано, але "
            f"не вдалося відправити повідомлення "
            f"@{username}.\n\n"
            f"Працівник повинен спочатку "
            f"запустити бота через /start."
        )


# ============================================================
# ПРАЦІВНИК ВИБИРАЄ ВИХІДНИЙ ПІСЛЯ ПРОГУЛУ
# ============================================================

async def absence_callback(
    update,
    context,
):
    query = update.callback_query

    user_id = query.from_user.id

    if (
        str(user_id)
        not in DATA["absence_pending"]
    ):
        await query.answer(
            "Для тебе немає активного повідомлення про прогул.",
            show_alert=True,
        )
        return

    data = query.data

    if data == "absence_ignore":
        del DATA["absence_pending"][
            str(user_id)
        ]

        save_data()

        await query.edit_message_text(
            "❌ Вибір скасовано.\n\n"
            "Прогул залишається зафіксованим."
        )

        return

    _, year, month, day_number = (
        data.split(":")
    )

    d = date(
        int(year),
        int(month),
        int(day_number),
    )

    if not is_employee_booked(
        user_id,
        d,
    ):
        await query.answer(
            "Цей вихідний уже недоступний.",
            show_alert=True,
        )
        return

    # --------------------------------------------------------
    # САМЕ ПРАЦІВНИК вибирає вихідний.
    # Адмін тільки фіксує прогул.
    # --------------------------------------------------------

    remove_booking(
        user_id,
        d,
    )

    del DATA["absence_pending"][
        str(user_id)
    ]

    save_data()

    await query.edit_message_text(
        "⚠️ ПРОГУЛ ЗАФІКСОВАНО\n\n"
        f"Скасовано твій вихідний: "
        f"{format_date(d)}\n\n"
        "Інші твої вихідні не змінені."
    )


# ============================================================
# АДМІН: РОЗКЛАД НА СЬОГОДНІ
# ============================================================

def schedule_text(d):
    workers_off = []

    for user_id in day_bookings(d):
        workers_off.append(
            display_name(user_id)
        )

    all_workers = []

    for user_id in DATA["employees"]:
        if (
            str(user_id)
            not in [
                str(x)
                for x in day_bookings(d)
            ]
        ):
            all_workers.append(
                display_name(user_id)
            )

    text = (
        f"📅 РОЗКЛАД НА {format_date(d)}\n\n"
        f"🌴 ВИХІДНИЙ ({len(workers_off)}):\n"
    )

    if workers_off:
        for user in workers_off:
            text += f"• {user}\n"
    else:
        text += "—\n"

    text += (
        f"\n💼 У РОБОТІ ({len(all_workers)}):\n"
    )

    if all_workers:
        for user in all_workers:
            text += f"• {user}\n"
    else:
        text += "—\n"

    return text


# ============================================================
# АДМІН: СЬОГОДНІ
# ============================================================

async def today_command(
    update,
    context,
):
    if update.effective_user.id != ADMIN_ID:
        return

    await update.message.reply_text(
        schedule_text(
            today()
        )
    )


# ============================================================
# АВТОМАТИЧНИЙ ЗВІТ 22:40
# ============================================================

async def daily_report(
    context: ContextTypes.DEFAULT_TYPE,
):
    d = today()

    text = (
        "🌙 ЩОДЕННИЙ ЗВІТ\n\n"
        + schedule_text(d)
    )

    try:
        await context.bot.send_message(
            ADMIN_ID,
            text,
        )
    except Exception:
        logger.exception(
            "Не вдалося відправити щоденний звіт"
        )


# ============================================================
# /HELP
# ============================================================

async def help_command(
    update,
    context,
):
    user_id = update.effective_user.id

    text = (
        "📖 КОМАНДИ\n\n"
        "/start — запустити бота\n"
        "/calendar — календар\n"
        "/mydays — мої вихідні\n"
        "/help — допомога\n"
    )

    if user_id == ADMIN_ID:
        text += (
            "\n👑 АДМІНІСТРАТОР:\n\n"
            "/add @username ID — додати працівника\n"
            "/remove @username — видалити працівника\n"
            "/people — список працівників\n"
            "/month — вихідні за місяць\n"
            "/today — розклад сьогодні\n"
            "/absence @username — зафіксувати прогул\n"
        )

    await update.message.reply_text(
        text
    )


# ============================================================
# ОЧИЩЕННЯ СТАРИХ ЛІМІТІВ
# ============================================================

async def cleanup_old_usage(
    context,
):
    current = date_key(today())

    for key in list(
        DATA["booking_usage"].keys()
    ):
        if not key.endswith(current):
            del DATA["booking_usage"][key]

    save_data()


# ============================================================
# ОБРОБНИК НЕВІДОМИХ КОМАНД
# ============================================================

async def unknown_command(
    update,
    context,
):
    await update.message.reply_text(
        "Невідома команда.\n"
        "Використай /help"
    )


# ============================================================
# MAIN
# ============================================================

def main():

    if not TOKEN:
        raise ValueError(
            "BOT_TOKEN не знайдено."
        )

    application = (
        Application.builder()
        .token(TOKEN)
        .build()
    )

    # --------------------------------------------------------
    # Команди працівника
    # --------------------------------------------------------

    application.add_handler(
        CommandHandler(
            "start",
            start_command,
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
            "mydays",
            mydays_command,
        )
    )

    application.add_handler(
        CommandHandler(
            "help",
            help_command,
        )
    )

    # --------------------------------------------------------
    # Заявки
    # --------------------------------------------------------

    application.add_handler(
        CommandHandler(
            "request",
            request_day_command,
        )
    )

    # --------------------------------------------------------
    # Адмін
    # --------------------------------------------------------

    application.add_handler(
        CommandHandler(
            "add",
            add_employee_command,
        )
    )

    application.add_handler(
        CommandHandler(
            "remove",
            remove_employee_command,
        )
    )

    application.add_handler(
        CommandHandler(
            "people",
            people_command,
        )
    )

    application.add_handler(
        CommandHandler(
            "month",
            admin_month_command,
        )
    )

    application.add_handler(
        CommandHandler(
            "today",
            today_command,
        )
    )

    application.add_handler(
        CommandHandler(
            "absence",
            absence_command,
        )
    )

    # --------------------------------------------------------
    # Callback-и
    # --------------------------------------------------------

    application.add_handler(
        CallbackQueryHandler(
            calendar_callback,
            pattern=r"^(month|day|noop):?",
        )
    )

    application.add_handler(
        CallbackQueryHandler(
            cancel_my_callback,
            pattern=r"^cancel_my:",
        )
    )

    application.add_handler(
        CallbackQueryHandler(
            request_callback,
            pattern=r"^(approve|reject):",
        )
    )

    application.add_handler(
        CallbackQueryHandler(
            absence_callback,
            pattern=r"^(absence_cancel|absence_ignore)",
        )
    )

    # --------------------------------------------------------
    # Щоденний звіт о 22:40
    # --------------------------------------------------------

    if application.job_queue:

        application.job_queue.run_daily(
            daily_report,
            time=datetime.strptime(
                "22:40",
                "%H:%M",
            ).time(),
            name="daily_report",
        )

        application.job_queue.run_daily(
            cleanup_old_usage,
            time=datetime.strptime(
                "00:01",
                "%H:%M",
            ).time(),
            name="cleanup_usage",
        )

    else:
        logger.error(
            "JobQueue недоступний. "
            "Встанови python-telegram-bot[job-queue]."
        )

    # --------------------------------------------------------
    # Запуск
    # --------------------------------------------------------

    logger.info(
        "Бот запускається..."
    )

    application.run_polling(
        drop_pending_updates=True
    )


if __name__ == "__main__":
    main()
