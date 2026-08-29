from django.urls import path
from . import views

urlpatterns = [
    path("", views.landing, name="landing"),
    path("features/", views.features, name="features"),
    path("register/", views.register, name="register"),
    path("login/", views.EmailLoginView.as_view(), name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("feedback/", views.feedback_view, name="feedback"),
    path("api/activity/sync/", views.sync_activity, name="sync_activity"),
    path("api/activity/today/", views.activity_today, name="activity_today"),
    path("health/", views.health, name="health"),
]
