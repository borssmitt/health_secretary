from django.contrib import admin
from .models import TelegramUser, Entry, Medication, ReminderLog, WeeklyPlan, CheckinLog, DailyActivity


@admin.register(DailyActivity)
class DailyActivityAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "date", "steps", "calories_burned", "distance_km", "updated_at")
    list_filter = ("date",)


@admin.register(CheckinLog)
class CheckinLogAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "date")


@admin.register(WeeklyPlan)
class WeeklyPlanAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "weekday", "description")
    list_filter = ("weekday",)


@admin.register(TelegramUser)
class TelegramUserAdmin(admin.ModelAdmin):
    list_display = ("id", "telegram_id", "username", "full_name", "is_blocked", "target_weight", "checkin_enabled", "checkin_time", "created_at")
    list_filter = ("is_blocked",)


@admin.register(Entry)
class EntryAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "category", "source", "value", "value_secondary", "created_at")
    list_filter = ("category", "source", "created_at")
    search_fields = ("text",)


@admin.register(Medication)
class MedicationAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "name", "dosage", "time", "active")
    list_filter = ("active",)


@admin.register(ReminderLog)
class ReminderLogAdmin(admin.ModelAdmin):
    list_display = ("id", "medication", "date", "sent")
