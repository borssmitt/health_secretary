from django.contrib import admin
from .models import TelegramLinkToken, Feedback


@admin.register(Feedback)
class FeedbackAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "name", "email", "created_at")
    readonly_fields = ("created_at",)


@admin.register(TelegramLinkToken)
class TelegramLinkTokenAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "token", "used", "created_at")
    list_filter = ("used",)
