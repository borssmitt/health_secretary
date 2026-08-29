import calendar
from datetime import date

from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

MONTHS_RU = [
    "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
    "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
]
WEEKDAYS_RU = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def build_month_keyboard(year: int, month: int, days_with_data: set) -> InlineKeyboardMarkup:
    """Сетка дней месяца. Дни с записями помечены точкой, сегодняшний день — ромбиком."""
    cal = calendar.Calendar(firstweekday=0)  # неделя начинается с понедельника
    weeks = cal.monthdayscalendar(year, month)
    today = date.today()

    rows = [
        [
            InlineKeyboardButton(text="‹", callback_data=f"calnav:{year}-{month:02d}:prev"),
            InlineKeyboardButton(text=f"{MONTHS_RU[month - 1]} {year}", callback_data="noop"),
            InlineKeyboardButton(text="›", callback_data=f"calnav:{year}-{month:02d}:next"),
        ],
        [InlineKeyboardButton(text=wd, callback_data="noop") for wd in WEEKDAYS_RU],
    ]

    for week in weeks:
        row = []
        for day in week:
            if day == 0:
                row.append(InlineKeyboardButton(text=" ", callback_data="noop"))
                continue
            is_today = (year, month, day) == (today.year, today.month, today.day)
            marker = "•" if day in days_with_data else ""
            label = f"{'🔹' if is_today else ''}{day}{marker}"
            row.append(InlineKeyboardButton(text=label, callback_data=f"calday:{year}-{month:02d}-{day:02d}"))
        rows.append(row)

    rows.append([InlineKeyboardButton(text="📊 Прогресс по разделам", callback_data="catmenu")])

    return InlineKeyboardMarkup(inline_keyboard=rows)


def shift_month(year: int, month: int, direction: str):
    if direction == "prev":
        month -= 1
        if month == 0:
            month, year = 12, year - 1
    else:
        month += 1
        if month == 13:
            month, year = 1, year + 1
    return year, month
