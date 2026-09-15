from aiogram.types import (
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    WebAppInfo,
)
from django.conf import settings

# Текст кнопки -> код категории в базе (совпадает с CATEGORY_CHOICES в diary/models.py)
# Разделы «Занятия», «Настроение» и «Настройки» обрабатываются отдельной логикой
# (не просто «жди диктовку»), поэтому их тут нет — см. handlers.py
BUTTON_TO_CATEGORY = {
    "🍽 Питание": "nutrition",
    "💊 Медицина": "medicine",
    "❤️ Давление": "pressure",
    "⚖️ Вес": "weight",
}

EXERCISE_BUTTON = "🏃 Занятия"
MOOD_BUTTON = "😊 Настроение"
CALENDAR_BUTTON = "📅 Календарь"
SETTINGS_BUTTON = "⚙️ Настройки"
AI_BUTTON = "🤖 AI-консультант"
TODAY_BUTTON = "📋 Сегодня"
METRICS_BUTTON = "📊 Показатели"

CATEGORY_ICONS = {
    "nutrition": "🍽",
    "exercise": "🏃",
    "medicine": "💊",
    "pressure": "❤️",
    "weight": "⚖️",
    "mood": "😊",
    "other": "📝",
}

WEEKDAYS_SHORT = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def main_keyboard() -> ReplyKeyboardMarkup:
    """Постоянная клавиатура внизу экрана."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text=TODAY_BUTTON),
            ],
            [
                KeyboardButton(text="💊 Медицина"),
                KeyboardButton(text=METRICS_BUTTON),
            ],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


def today_webapp_keyboard() -> InlineKeyboardMarkup:
    """Открывает экран «Сегодня» как полноценный Telegram Mini App."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📋 Открыть Сегодня",
                    web_app=WebAppInfo(
                        url=f"{settings.SITE_BASE_URL.rstrip('/')}/telegram/today/?v=2"
                    ),
                )
            ]
        ]
    )

def metrics_keyboard() -> InlineKeyboardMarkup:
    """Выбор показателя для быстрого ввода."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="❤️ Давление",
                    callback_data="metric:pressure",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⚖️ Вес",
                    callback_data="metric:weight",
                )
            ],
            [
                InlineKeyboardButton(
                    text="😊 Настроение",
                    callback_data="metric:mood",
                )
            ],
        ]
    )

def calendar_categories_keyboard() -> InlineKeyboardMarkup:
    """Inline-меню выбора раздела для просмотра прогресса за 30 дней."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🍽 Питание", callback_data="catview:nutrition")],
            [InlineKeyboardButton(text="🏃 Занятия", callback_data="catview:exercise")],
            [InlineKeyboardButton(text="💊 Медицина", callback_data="catview:medicine")],
            [InlineKeyboardButton(text="❤️ Давление", callback_data="catview:pressure")],
            [InlineKeyboardButton(text="⚖️ Вес", callback_data="catview:weight")],
            [InlineKeyboardButton(text="😊 Настроение", callback_data="catview:mood")],
            [InlineKeyboardButton(text="📋 Всё вместе", callback_data="catview:all")],
        ]
    )


def medicine_extra_keyboard() -> InlineKeyboardMarkup:
    """Дополнительные действия раздела «Медицина»."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="💊 Мои лекарства",
                    callback_data="meds:list",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⚙️ Настроить приём (расписание)",
                    callback_data="medsetup:start",
                )
            ],
        ]
    )

def medication_confirmation_keyboard() -> InlineKeyboardMarkup:
    """
    Подтверждение разобранного плана лекарства.

    До нажатия «Сохранить» Medication в базе создаваться не должен.
    """
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Сохранить",
                    callback_data="medproposal:save",
                )
            ],
            [
                InlineKeyboardButton(
                    text="✏️ Изменить",
                    callback_data="medproposal:edit",
                ),
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data="medproposal:cancel",
                ),
            ],
        ]
    )


def med_taken_keyboard(
    medication_id: int,
    date_str: str,
) -> InlineKeyboardMarkup:
    """Действия под напоминанием о лекарстве."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Принял",
                    callback_data=f"medtaken:{medication_id}:{date_str}",
                ),
                InlineKeyboardButton(
                    text="⏰ +10 мин",
                    callback_data=f"medsnooze:{medication_id}:{date_str}",
                ),
            ],
        ]
    )

def medication_list_keyboard(medications) -> InlineKeyboardMarkup:
    """Список лекарств: данные слева, удаление справа."""
    rows = []

    for medication in medications:
        parts = [medication.name]

        if medication.dosage:
            parts.append(medication.dosage)

        parts.append(f"{medication.time:%H:%M}")

        label = " — ".join(parts)

        rows.append(
            [
                InlineKeyboardButton(
                    text=label,
                    callback_data=f"medinfo:{medication.id}",
                ),
                InlineKeyboardButton(
                    text="🗑",
                    callback_data=f"meddelete:ask:{medication.id}",
                ),
            ]
        )

    if medications:
        rows.append(
            [
                InlineKeyboardButton(
                    text="🧹 Удалить все лекарства",
                    callback_data="meddeleteall:ask",
                )
            ]
        )

    return InlineKeyboardMarkup(
        inline_keyboard=rows
    )

def medication_delete_confirm_keyboard(
    medication_id: int,
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Удалить",
                    callback_data=f"meddelete:confirm:{medication_id}",
                ),
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data="meddelete:cancel",
                ),
            ]
        ]
    )


def medication_delete_all_confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🗑 Да, удалить всё",
                    callback_data="meddeleteall:confirm",
                ),
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data="meddelete:cancel",
                ),
            ]
        ]
    )


def scale_keyboard(prefix: str) -> InlineKeyboardMarkup:
    """
    Шкала 1-10 одним тапом.

    prefix определяет, куда пойдёт ответ
    (например 'mood' для настроения, 'exrate' для оценки тренировки).
    """
    row1 = [
        InlineKeyboardButton(
            text=str(n),
            callback_data=f"{prefix}:{n}",
        )
        for n in range(1, 6)
    ]

    row2 = [
        InlineKeyboardButton(
            text=str(n),
            callback_data=f"{prefix}:{n}",
        )
        for n in range(6, 11)
    ]

    return InlineKeyboardMarkup(
        inline_keyboard=[
            row1,
            row2,
        ]
    )


def exercise_menu_keyboard() -> InlineKeyboardMarkup:
    """Меню раздела «Занятия»."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📋 Мой план на сегодня",
                    callback_data="ex:today",
                )
            ],
            [
                InlineKeyboardButton(
                    text="✏️ Настроить план на неделю",
                    callback_data="ex:setplan",
                )
            ],
            [
                InlineKeyboardButton(
                    text="✅ Тренировка выполнена",
                    callback_data="ex:done",
                )
            ],
        ]
    )


def chart_period_keyboard(category: str) -> InlineKeyboardMarkup:
    """Выбор периода для графика после просмотра прогресса по разделу."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Неделя",
                    callback_data=f"chart:{category}:7",
                ),
                InlineKeyboardButton(
                    text="Месяц",
                    callback_data=f"chart:{category}:30",
                ),
                InlineKeyboardButton(
                    text="Год",
                    callback_data=f"chart:{category}:365",
                ),
            ]
        ]
    )


def sex_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Мужской",
                    callback_data="profile:sex:male",
                ),
                InlineKeyboardButton(
                    text="Женский",
                    callback_data="profile:sex:female",
                ),
            ]
        ]
    )


def goal_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📉 Похудение",
                    callback_data="profile:goal:lose",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⚖️ Поддержание веса",
                    callback_data="profile:goal:maintain",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📈 Набор массы",
                    callback_data="profile:goal:gain",
                )
            ],
        ]
    )


def profile_edit_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✏️ Изменить профиль",
                    callback_data="profile:restart",
                )
            ]
        ]
    )


def checkin_settings_keyboard(
    enabled: bool,
) -> InlineKeyboardMarkup:
    toggle_text = "⛔ Выключить" if enabled else "✅ Включить"

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=toggle_text,
                    callback_data="checkin:toggle",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⏰ Изменить время",
                    callback_data="checkin:settime",
                )
            ],
        ]
    )


def settings_menu_keyboard() -> InlineKeyboardMarkup:
    """Меню раздела «Настройки»."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="👤 Профиль и норма калорий",
                    callback_data="settings:profile",
                )
            ],
            [
                InlineKeyboardButton(
                    text="💊 Расписание лекарств",
                    callback_data="medsetup:start",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🎯 Цель по весу",
                    callback_data="settings:goal",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⌚ Синхронизация с часами",
                    callback_data="settings:sync",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⏰ Опорное время (скоро)",
                    callback_data="settings:anchor",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🌙 Вечерний чек-ин",
                    callback_data="settings:checkin",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🕐 Часовой пояс (скоро)",
                    callback_data="settings:tz",
                )
            ],
        ]
    )


def sync_settings_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔄 Обновить ключ",
                    callback_data="sync:regenerate",
                )
            ]
        ]
    )
