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
