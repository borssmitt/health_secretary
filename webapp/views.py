import base64
import io
import json

import qrcode
from django.conf import settings
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.views import LoginView
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import render, redirect
from django.utils import timezone
from urllib.parse import urlencode
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .forms import RegisterForm, EmailLoginForm, FeedbackForm
from .models import TelegramLinkToken, Feedback, UserProfile
from diary.models import TelegramUser, DailyActivity


def _make_qr_data_uri(url: str) -> str:
    """Генерирует QR-код в цветах бренда и отдаёт как data URI для <img src>."""
    qr = qrcode.QRCode(border=1, box_size=8)
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0F1A2E", back_color="#F4EFE3")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def landing(request):
    return render(request, "webapp/landing.html")


def features(request):
    return render(request, "webapp/features.html")


def register(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        form = RegisterForm(request.POST)
        if form.is_valid():
            name = form.cleaned_data["name"].strip()
            email = form.cleaned_data["email"]
            password = form.cleaned_data["password"]

            user = User.objects.create_user(
                username=email,
                email=email,
                password=password,
                first_name=name,
            )

            login(request, user)
            return redirect("onboarding_about")
    else:
        form = RegisterForm()

    return render(request, "webapp/register.html", {"form": form})


class EmailLoginView(LoginView):
    template_name = "webapp/login.html"
    authentication_form = EmailLoginForm

    def get_success_url(self):
        return "/dashboard/"


def logout_view(request):
    logout(request)
    return redirect("landing")


@login_required
def dashboard(request):
    telegram_profile = getattr(request.user, "telegram_profile", None)

    link_url = None
    qr_data_uri = None

    android_link = None
    android_qr_data_uri = None
    if telegram_profile:
        params = urlencode({
            "server": settings.SITE_BASE_URL.rstrip("/"),
            "api_key": str(telegram_profile.api_key),
        })
        android_link = f"healthsecretary://connect?{params}"
        android_qr_data_uri = _make_qr_data_uri(android_link)

    return render(request, "webapp/dashboard.html", {
        "telegram_profile": telegram_profile,
        "link_url": link_url,
        "qr_data_uri": qr_data_uri,
        "bot_username_configured": bool(settings.TELEGRAM_BOT_USERNAME),
        "android_link": android_link,
        "android_qr_data_uri": android_qr_data_uri,
    })


def feedback_view(request):
    if request.method == "POST":
        form = FeedbackForm(request.POST)
        if form.is_valid():
            fb = form.save(commit=False)
            if request.user.is_authenticated:
                fb.user = request.user
                fb.email = fb.email or request.user.email
            fb.save()
            messages.success(request, "Спасибо! Сообщение получено.")
            return redirect("feedback")
    else:
        initial = {}
        if request.user.is_authenticated:
            initial["email"] = request.user.email
        form = FeedbackForm(initial=initial)

    return render(request, "webapp/feedback.html", {"form": form})


@csrf_exempt
@require_POST
def sync_activity(request):
    """Принимает частичное обновление активности по персональному Bearer API key.

    JSON: {"date": "YYYY-MM-DD", "steps": 5230}
    Поля calories_burned и distance_km можно добавлять позже. Если поле не
    передано, существующее значение за этот день не затирается.
    """
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return JsonResponse({"error": "Нужен заголовок Authorization: Bearer <api_key>"}, status=401)

    api_key = auth_header.removeprefix("Bearer ").strip()
    try:
        user = TelegramUser.objects.get(api_key=api_key)
    except (TelegramUser.DoesNotExist, ValueError):
        return JsonResponse({"error": "Неверный api_key"}, status=401)

    try:
        payload = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "Тело запроса должно быть валидным JSON"}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({"error": "JSON должен быть объектом"}, status=400)

    date_str = payload.get("date")
    if date_str:
        try:
            activity_date = timezone.datetime.strptime(str(date_str), "%Y-%m-%d").date()
        except ValueError:
            return JsonResponse({"error": "date должен быть в формате YYYY-MM-DD"}, status=400)
    else:
        activity_date = timezone.localtime(timezone.now()).date()

    allowed = ("steps", "calories_burned", "distance_km")
    if not any(field in payload for field in allowed):
        return JsonResponse({"error": "Передайте хотя бы одно поле активности"}, status=400)

    defaults = {}
    for field in allowed:
        if field not in payload:
            continue
        value = payload[field]
        if value is None:
            defaults[field] = None
            continue
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0:
            return JsonResponse({"error": f"{field} должен быть неотрицательным числом"}, status=400)
        if field in ("steps", "calories_burned"):
            defaults[field] = int(value)
        else:
            defaults[field] = float(value)

    activity, _ = DailyActivity.objects.update_or_create(
        user=user,
        date=activity_date,
        defaults=defaults,
    )

    return JsonResponse({
        "status": "ok",
        "date": str(activity.date),
        "steps": activity.steps,
        "calories_burned": activity.calories_burned,
        "distance_km": activity.distance_km,
        "updated_at": activity.updated_at.isoformat(),
    })


@csrf_exempt
def activity_today(request):
    """Возвращает сегодняшнюю активность Android-клиенту по тому же Bearer key."""
    if request.method != "GET":
        return JsonResponse({"error": "Метод не поддерживается"}, status=405)
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return JsonResponse({"error": "Нужен Bearer api_key"}, status=401)
    api_key = auth_header.removeprefix("Bearer ").strip()
    try:
        user = TelegramUser.objects.get(api_key=api_key)
    except (TelegramUser.DoesNotExist, ValueError):
        return JsonResponse({"error": "Неверный api_key"}, status=401)

    today = timezone.localtime(timezone.now()).date()
    activity = DailyActivity.objects.filter(user=user, date=today).first()
    return JsonResponse({
        "date": str(today),
        "steps": activity.steps if activity else 0,
        "calories_burned": activity.calories_burned if activity else None,
        "distance_km": activity.distance_km if activity else None,
    })

def health(request):
    return JsonResponse({"status": "ok"})


# ============================================================
# Onboarding
# ============================================================

@login_required
def onboarding_about(request):
    profile, _ = UserProfile.objects.get_or_create(user=request.user)

    if request.method == "POST":
        profile.age = request.POST.get("age") or None
        profile.height_cm = request.POST.get("height") or None
        profile.weight_kg = request.POST.get("weight") or None
        profile.sex = request.POST.get("sex") or None
        profile.goal = request.POST.get("goal") or None
        profile.activity_level = request.POST.get("activity", "")
        profile.priorities = request.POST.getlist("priorities")
        profile.reminder_level = request.POST.get("reminders", "")
        profile.onboarding_completed = True
        profile.save()

        return redirect("onboarding_complete")

    return render(
        request,
        "webapp/onboarding/about.html",
        {"profile": profile},
    )


@login_required
def onboarding_telegram(request):
    return render(request, "webapp/onboarding/telegram.html")


@login_required
def onboarding_phone(request):
    return render(request, "webapp/onboarding/phone.html")


@login_required
def onboarding_complete(request):
    telegram_profile = getattr(request.user, "telegram_profile", None)

    link_url = None
    qr_data_uri = None

    if not telegram_profile:
        valid_after = timezone.now() - TelegramLinkToken.LIFETIME

        token = (
            TelegramLinkToken.objects
            .filter(
                user=request.user,
                used=False,
                created_at__gt=valid_after,
            )
            .order_by("-created_at")
            .first()
        )

        if token is None:
            token = TelegramLinkToken.objects.create(user=request.user)

        bot_username = settings.TELEGRAM_BOT_USERNAME

        if bot_username:
            link_url = f"https://t.me/{bot_username}?start={token.token}"
            qr_data_uri = _make_qr_data_uri(link_url)

    return render(
        request,
        "webapp/onboarding/complete.html",
        {
            "telegram_profile": telegram_profile,
            "link_url": link_url,
            "qr_data_uri": qr_data_uri,
            "bot_username_configured": bool(settings.TELEGRAM_BOT_USERNAME),
        },
    )
