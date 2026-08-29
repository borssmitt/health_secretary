import uuid

from django.conf import settings
from django.db import models


class TelegramLinkToken(models.Model):
    """Одноразовый токен для бесшовной привязки веб-аккаунта к Telegram
    через deep-link вида t.me/bot?start=TOKEN."""

    token = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="link_tokens")
    used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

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
