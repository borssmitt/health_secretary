import uuid
from datetime import time as dt_time
from django.conf import settings
from django.db import models


CATEGORY_CHOICES = [
    ("nutrition", "🍽 Питание"),
    ("exercise", "🏃 Занятия"),
    ("medicine", "💊 Медицина"),
    ("pressure", "❤️ Давление"),
    ("weight", "⚖️ Вес"),
    ("mood", "😊 Настроение"),
    ("other", "Другое"),
]

CATEGORY_LABELS = dict(CATEGORY_CHOICES)


class TelegramUser(models.Model):
    SEX_CHOICES = [("male", "Мужской"), ("female", "Женский")]
    GOAL_CHOICES = [("lose", "Похудение"), ("maintain", "Поддержание веса"), ("gain", "Набор массы")]

    telegram_id = models.BigIntegerField(unique=True)
    username = models.CharField(max_length=255, blank=True, null=True)
    full_name = models.CharField(max_length=255, blank=True, null=True)
    active_category = models.CharField(
        max_length=20, blank=True, null=True,
        help_text="Раздел, в который сейчас идёт запись (выбран последней нажатой кнопкой)",
    )
    target_weight = models.FloatField(blank=True, null=True, help_text="Целевой вес в кг")
    checkin_enabled = models.BooleanField(default=True)
    checkin_time = models.TimeField(default=dt_time(21, 0), help_text="Время вечернего чек-ина")
    sex = models.CharField(max_length=10, choices=SEX_CHOICES, blank=True, null=True)
    height_cm = models.FloatField(blank=True, null=True)
    age = models.PositiveIntegerField(blank=True, null=True)
    goal = models.CharField(max_length=10, choices=GOAL_CHOICES, blank=True, null=True)
    city = models.CharField(
        max_length=120,
        blank=True,
        default="",
        help_text="Город пользователя для погоды и локальных данных",
    )

    weather_enabled = models.BooleanField(
        default=True,
        help_text="Показывать погоду на экране Сегодня",
    )
    web_user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="telegram_profile",
        help_text="Веб-аккаунт (email+пароль), привязанный к этому Telegram-пользователю",
    )
    api_key = models.UUIDField(
        default=uuid.uuid4, unique=True, editable=False,
        help_text="Личный ключ для синхронизации активности с часов/Health Connect (Tasker и т.п.)",
    )
    is_blocked = models.BooleanField(
        default=False, help_text="Пользователь заблокировал бота — не пытаться писать ему до /start",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def profile_complete(self) -> bool:
        return all([self.sex, self.height_cm, self.age, self.goal])

    def __str__(self):
        return self.username or str(self.telegram_id)


class Entry(models.Model):
    """Одна запись показаний — голосом или текстом."""

    SOURCE_CHOICES = [
        ("voice", "Голосовое сообщение"),
        ("text", "Текст"),
        ("photo", "Фото блюда"),
    ]

    user = models.ForeignKey(TelegramUser, on_delete=models.CASCADE, related_name="entries")
    text = models.TextField(help_text="Расшифрованный или введённый текст")
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES, default="text")
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default="other")
    value = models.FloatField(
        blank=True, null=True,
        help_text="Числовое значение, если применимо: вес в кг, верхнее давление",
    )
    value_secondary = models.FloatField(
        blank=True, null=True, help_text="Второе числовое значение: нижнее давление",
    )
    calories = models.PositiveIntegerField(blank=True, null=True, help_text="Оценка калорийности, если это фото еды")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user} — {self.created_at:%d.%m.%Y %H:%M}"


class Medication(models.Model):
    """Лекарство / витамин с расписанием приёма."""

    user = models.ForeignKey(TelegramUser, on_delete=models.CASCADE, related_name="medications")
    name = models.CharField(max_length=255)
    dosage = models.CharField(max_length=255, blank=True, null=True, help_text="Например: 1 таблетка, 500мг")
    time = models.TimeField(help_text="Время приёма, например 09:00")
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} в {self.time.strftime('%H:%M')} ({self.user})"


class ReminderLog(models.Model):
    """Чтобы не слать одно и то же напоминание дважды в один день,
    а также чтобы отслеживать, отметил ли пользователь фактический приём."""

    medication = models.ForeignKey(Medication, on_delete=models.CASCADE, related_name="logs")
    date = models.DateField()
    sent = models.BooleanField(default=True)
    taken = models.BooleanField(default=False, help_text="Отметил ли пользователь приём кнопкой «Принял»")
    taken_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        unique_together = ("medication", "date")


class WeeklyPlan(models.Model):
    """План тренировок по дням недели, например: вторник — ноги, руки."""

    WEEKDAY_CHOICES = [
        (0, "Понедельник"), (1, "Вторник"), (2, "Среда"), (3, "Четверг"),
        (4, "Пятница"), (5, "Суббота"), (6, "Воскресенье"),
    ]

    user = models.ForeignKey(TelegramUser, on_delete=models.CASCADE, related_name="weekly_plans")
    weekday = models.SmallIntegerField(choices=WEEKDAY_CHOICES)
    description = models.CharField(max_length=255, help_text="Например: ноги, руки")

    class Meta:
        unique_together = ("user", "weekday")
        ordering = ["weekday"]

    def __str__(self):
        return f"{self.get_weekday_display()}: {self.description}"


class CheckinLog(models.Model):
    """Чтобы не слать вечерний чек-ин дважды в один день."""

    user = models.ForeignKey(TelegramUser, on_delete=models.CASCADE, related_name="checkin_logs")
    date = models.DateField()

    class Meta:
        unique_together = ("user", "date")


class DailyActivity(models.Model):
    """Данные с часов/Health Connect за один день — шаги, калории, дистанция.
    В отличие от Entry, тут одна запись на день, которая перезаписывается
    по мере поступления новых данных (Tasker шлёт нарастающий итог за день,
    не отдельные события)."""

    user = models.ForeignKey(TelegramUser, on_delete=models.CASCADE, related_name="daily_activities")
    date = models.DateField()
    steps = models.PositiveIntegerField(blank=True, null=True)
    calories_burned = models.PositiveIntegerField(blank=True, null=True)
    distance_km = models.FloatField(blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("user", "date")
        ordering = ["-date"]

    def __str__(self):
        return f"{self.user} — {self.date} — {self.steps} шагов"

class PlanItem(models.Model):
    """Повторяющийся элемент личного плана пользователя."""

    KIND_CHOICES = [
        ("measurement", "Показатель"),
        ("medication", "Лекарство / витамин"),
        ("activity", "Активность"),
        ("workout", "Тренировка"),
        ("checkin", "Чек-ин"),
        ("habit", "Привычка"),
        ("custom", "Другое"),
    ]

    REMINDER_MODE_CHOICES = [
        ("none", "Не напоминать"),
        ("once", "Один раз"),
        ("repeat", "Повторять"),
        ("until_done", "До подтверждения"),
    ]

    user = models.ForeignKey(
        TelegramUser,
        on_delete=models.CASCADE,
        related_name="plan_items",
    )

    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    title = models.CharField(max_length=255)
    time = models.TimeField()

    # 0 = понедельник ... 6 = воскресенье.
    # [] означает каждый день.
    weekdays = models.JSONField(default=list, blank=True)

    active = models.BooleanField(default=True)

    start_date = models.DateField(blank=True, null=True)
    end_date = models.DateField(blank=True, null=True)

    reminder_mode = models.CharField(
        max_length=20,
        choices=REMINDER_MODE_CHOICES,
        default="once",
    )
    reminder_interval_minutes = models.PositiveIntegerField(
        default=10,
    )
    reminder_max_count = models.PositiveIntegerField(
        default=1,
    )

    # Специфические параметры:
    # dosage, metric, distance_m, exercises и т.д.
    config = models.JSONField(default=dict, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["time", "id"]

    def __str__(self):
        return f"{self.title} — {self.time:%H:%M}"


class DailyTask(models.Model):
    """Конкретная задача пользователя на конкретный день."""

    STATUS_CHOICES = [
        ("planned", "Запланировано"),
        ("due", "Пора выполнить"),
        ("overdue", "Просрочено"),
        ("completed", "Выполнено"),
        ("skipped", "Пропущено"),
        ("cancelled", "Отменено"),
    ]

    user = models.ForeignKey(
        TelegramUser,
        on_delete=models.CASCADE,
        related_name="daily_tasks",
    )

    plan_item = models.ForeignKey(
        PlanItem,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="daily_tasks",
    )

    date = models.DateField()
    kind = models.CharField(max_length=20, choices=PlanItem.KIND_CHOICES)
    title = models.CharField(max_length=255)

    planned_at = models.DateTimeField()
    original_planned_at = models.DateTimeField(blank=True, null=True)

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="planned",
    )

    completed_at = models.DateTimeField(blank=True, null=True)
    skipped_at = models.DateTimeField(blank=True, null=True)

    result_entry = models.ForeignKey(
        Entry,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="completed_tasks",
    )

    result_data = models.JSONField(default=dict, blank=True)

    reminder_count = models.PositiveIntegerField(default=0)
    last_reminded_at = models.DateTimeField(blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["planned_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["plan_item", "date"],
                name="unique_plan_item_daily_task",
            ),
        ]

    def __str__(self):
        return f"{self.date} {self.planned_at:%H:%M} — {self.title}"
