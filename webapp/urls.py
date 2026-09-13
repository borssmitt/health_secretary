from django.urls import path
from . import views

urlpatterns = [
    path("", views.landing, name="landing"),
    path("features/", views.features, name="features"),
    path("register/", views.register, name="register"),
    path("login/", views.EmailLoginView.as_view(), name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("dashboard/", views.dashboard, name="dashboard"),

    # Onboarding
    path("onboarding/about/", views.onboarding_about, name="onboarding_about"),
    path("onboarding/telegram/", views.onboarding_telegram, name="onboarding_telegram"),
    path("onboarding/phone/", views.onboarding_phone, name="onboarding_phone"),
    path("onboarding/complete/", views.onboarding_complete, name="onboarding_complete"),
    path("feedback/", views.feedback_view, name="feedback"),
    path("api/activity/sync/", views.sync_activity, name="sync_activity"),
    path("api/activity/today/", views.activity_today, name="activity_today"),
    # Telegram Mini App
    path(
        "telegram/today/",
        views.telegram_today,
        name="telegram_today",
    ),
        path(
        "telegram/settings/",
        views.telegram_settings,
        name="telegram_settings",
    ),
    path(
        "api/telegram/settings/",
        views.telegram_settings_api,
        name="telegram_settings_api",
    ),
    path(
        "api/telegram/today/",
        views.telegram_today_api,
        name="telegram_today_api",
    ),
    path("health/", views.health, name="health"),
]
