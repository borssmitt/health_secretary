import uuid

from django.conf import settings
from django.db import models
from datetime import timedelta
from django.utils import timezone

class TelegramLinkToken(models.Model):
    """Одноразовый токен для бесшовной привязки веб-аккаунта к Telegram
    через deep-link вида t.me/bot?start=TOKEN."""

    token = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="link_tokens")
    used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    LIFETIME = timedelta(minutes=10)

    @property
    def is_expired(self):
        return timezone.now() >= self.created_at + self.LIFETIME

    @property
    def is_valid(self):
        return not self.used and not self.is_expired

    def __str__(self):
        return f"{self.user} — {'использован' if self.used else 'активен'}"


class Feedback(models.Model):
    """Обратная связь с сайта. Доступна и без входа в аккаунт."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="feedback_messages"
    )
    name = models.CharField(max_length=255, blank=True)
    email = models.EmailField(blank=True)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        who = self.user or self.email or self.name or "Аноним"
        return f"{who} — {self.created_at:%d.%m.%Y}"


class UserProfile(models.Model):
    """Общий профиль пользователя Health Secretary.

    Не зависит от Telegram или Android.
    Это персональные данные и предпочтения основного Django-аккаунта.
    """

    SEX_CHOICES = [
        ("male", "Мужской"),
        ("female", "Женский"),
    ]

    GOAL_CHOICES = [
        ("lose", "Похудение"),
        ("maintain", "Поддержание веса"),
        ("gain", "Набор массы"),
    ]

    ACTIVITY_CHOICES = [
        ("low", "Низкая"),
        ("moderate", "Умеренная"),
        ("active", "Активная"),
        ("very_active", "Очень активная"),
        ("professional", "Профессиональная"),
    ]

    REMINDER_CHOICES = [
        ("minimum", "Минимум"),
        ("moderate", "Умеренно"),
        ("enough", "Достаточно"),
        ("maximum", "Максимум"),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="health_profile",
    )

    age = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
    )

    height_cm = models.FloatField(
        null=True,
        blank=True,
    )

    weight_kg = models.FloatField(
        null=True,
        blank=True,
    )

    sex = models.CharField(
        max_length=10,
        choices=SEX_CHOICES,
        blank=True,
        null=True,
    )

    goal = models.CharField(
        max_length=10,
        choices=GOAL_CHOICES,
        blank=True,
        null=True,
    )

    target_weight = models.FloatField(
        null=True,
        blank=True,
    )

    activity_level = models.CharField(
        max_length=20,
        choices=ACTIVITY_CHOICES,
        blank=True,
    )

    priorities = models.JSONField(
        default=list,
        blank=True,
    )

    reminder_level = models.CharField(
        max_length=20,
        choices=REMINDER_CHOICES,
        blank=True,
    )

    onboarding_completed = models.BooleanField(
        default=False,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    def __str__(self):
        return f"Профиль {self.user}"
