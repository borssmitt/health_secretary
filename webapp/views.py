import base64
import hashlib
import hmac
import io
import json
import time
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
from urllib.parse import parse_qsl, urlencode
from urllib.request import urlopen
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .forms import RegisterForm, EmailLoginForm, FeedbackForm
from .models import TelegramLinkToken, Feedback, UserProfile
from diary.models import TelegramUser, DailyActivity
from diary.services import (
    get_effective_task_status,
    get_or_generate_daily_tasks,
)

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

def _weather_description(code: int, is_day: bool = True):
    """
    Преобразует WMO weather code Open-Meteo
    в короткое русское описание и иконку.
    """

    if code == 0:
        return (
            "☀️" if is_day else "☾",
            "ясно",
        )

    if code in (1, 2):
        return (
            "🌤️" if is_day else "☁️",
            "переменная облачность",
        )

    if code == 3:
        return ("☁️", "облачно")

    if code in (45, 48):
        return ("🌫️", "туман")

    if code in (51, 53, 55, 56, 57):
        return ("🌦️", "морось")

    if code in (61, 63, 65, 66, 67):
        return ("🌧️", "дождь")

    if code in (71, 73, 75, 77):
        return ("❄️", "снег")

    if code in (80, 81, 82):
        return ("🌦️", "ливень")

    if code in (85, 86):
        return ("🌨️", "снегопад")

    if code in (95, 96, 99):
        return ("⛈️", "гроза")

    return ("☁️", "погода")


def _get_weather_for_city(city: str):
    """
    Получает текущую погоду для города через Open-Meteo.

    При любой внешней ошибке возвращает None,
    чтобы погода никогда не ломала экран «Сегодня».
    """

    city = (city or "").strip()

    if not city:
        return None

    try:
        geocoding_query = urlencode(
            {
                "name": city,
                "count": 1,
                "language": "ru",
                "format": "json",
            }
        )

        geocoding_url = (
            "https://geocoding-api.open-meteo.com"
            "/v1/search?"
            f"{geocoding_query}"
        )

        with urlopen(
            geocoding_url,
            timeout=4,
        ) as response:
            location_data = json.loads(
                response.read().decode("utf-8")
            )

        results = location_data.get(
            "results",
            [],
        )

        if not results:
            return None

        location = results[0]

        latitude = location.get("latitude")
        longitude = location.get("longitude")

        if latitude is None or longitude is None:
            return None

        weather_query = urlencode(
            {
                "latitude": latitude,
                "longitude": longitude,
                "current": (
                    "temperature_2m,"
                    "weather_code,"
                    "is_day"
                ),
                "timezone": "auto",
            }
        )

        weather_url = (
            "https://api.open-meteo.com"
            "/v1/forecast?"
            f"{weather_query}"
        )

        with urlopen(
            weather_url,
            timeout=4,
        ) as response:
            weather_data = json.loads(
                response.read().decode("utf-8")
            )

        current = weather_data.get(
            "current",
            {},
        )

        temperature = current.get(
            "temperature_2m"
        )

        weather_code = current.get(
            "weather_code"
        )

        is_day = bool(
            current.get(
                "is_day",
                1,
            )
        )

        if temperature is None:
            return None

        try:
            weather_code = int(
                weather_code
            )
        except (TypeError, ValueError):
            weather_code = -1

        icon, description = (
            _weather_description(
                weather_code,
                is_day=is_day,
            )
        )

        display_city = (
            location.get("name")
            or city
        )

        temperature = round(
            float(temperature)
        )

        sign = (
            "+"
            if temperature > 0
            else ""
        )

        return {
            "city": display_city,
            "temperature": (
                f"{sign}{temperature}°"
            ),
            "caption": (
                f"{sign}{temperature}° · "
                f"{description}"
            ),
            "icon": icon,
        }

    except Exception:
        return None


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

def _validate_telegram_init_data(init_data: str):
    """
    Проверяет initData, переданный Telegram Mini App.

    Возвращает словарь Telegram user при успешной проверке.
    При ошибке возвращает None.
    """
    if not init_data or not settings.TELEGRAM_BOT_TOKEN:
        return None

    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    except ValueError:
        return None

    received_hash = pairs.pop("hash", None)

    if not received_hash:
        return None

    data_check_string = "\n".join(
        f"{key}={value}"
        for key, value in sorted(pairs.items())
    )

    secret_key = hmac.new(
        b"WebAppData",
        settings.TELEGRAM_BOT_TOKEN.encode("utf-8"),
        hashlib.sha256,
    ).digest()

    calculated_hash = hmac.new(
        secret_key,
        data_check_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(calculated_hash, received_hash):
        return None

    try:
        auth_date = int(pairs.get("auth_date", "0"))
    except (TypeError, ValueError):
        return None

    # Не принимаем слишком старые данные авторизации.
    # 1 час для Mini App более чем достаточно.
    if auth_date <= 0 or abs(int(time.time()) - auth_date) > 3600:
        return None

    raw_user = pairs.get("user")

    if not raw_user:
        return None

    try:
        telegram_user = json.loads(raw_user)
    except (TypeError, json.JSONDecodeError):
        return None

    if not isinstance(telegram_user, dict):
        return None

    if not telegram_user.get("id"):
        return None

    return telegram_user

def telegram_today(request):
    """
    HTML-оболочка Telegram Mini App.
    Реальные пользовательские данные загружаются через
    telegram_today_api после проверки Telegram initData.
    """
    return render(
        request,
        "webapp/telegram/today.html",
    )

def telegram_settings(request):
    """
    HTML-оболочка настроек Telegram Mini App.
    """
    return render(
        request,
        "webapp/telegram/settings.html",
    )

@csrf_exempt
def telegram_settings_api(request):
    """
    Чтение и сохранение настроек Telegram Mini App.
    """

    init_data = request.headers.get(
        "X-Telegram-Init-Data",
        "",
    )

    telegram_data = _validate_telegram_init_data(init_data)

    if telegram_data is None:
        return JsonResponse(
            {"error": "Неверные Telegram initData"},
            status=401,
        )

    try:
        telegram_id = int(telegram_data["id"])
    except (TypeError, ValueError, KeyError):
        return JsonResponse(
            {"error": "Некорректный Telegram user"},
            status=401,
        )

    try:
        user = TelegramUser.objects.get(
            telegram_id=telegram_id,
        )
    except TelegramUser.DoesNotExist:
        return JsonResponse(
            {"error": "Пользователь Health Secretary не найден"},
            status=404,
        )

    if request.method == "GET":
        return JsonResponse(
            {
                "city": user.city,
                "weather_enabled": user.weather_enabled,
            }
        )

    if request.method != "POST":
        return JsonResponse(
            {"error": "Метод не поддерживается"},
            status=405,
        )

    try:
        payload = json.loads(
            request.body.decode("utf-8")
        )
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse(
            {"error": "Некорректные данные"},
            status=400,
        )

    city = str(
        payload.get("city", "")
    ).strip()

    if len(city) > 120:
        return JsonResponse(
            {"error": "Название города слишком длинное"},
            status=400,
        )

    weather_enabled = payload.get(
        "weather_enabled",
        True,
    )

    if not isinstance(weather_enabled, bool):
        return JsonResponse(
            {"error": "Некорректная настройка погоды"},
            status=400,
        )

    user.city = city
    user.weather_enabled = weather_enabled

    user.save(
        update_fields=[
            "city",
            "weather_enabled",
        ]
    )

    return JsonResponse(
        {
            "ok": True,
            "city": user.city,
            "weather_enabled": user.weather_enabled,
        }
    )

def telegram_today_api(request):
    """
    Данные экрана «Сегодня» для Telegram Mini App.
    """

    if request.method != "GET":
        return JsonResponse(
            {"error": "Метод не поддерживается"},
            status=405,
        )

    init_data = request.headers.get(
        "X-Telegram-Init-Data",
        "",
    )

    telegram_data = _validate_telegram_init_data(init_data)

    if telegram_data is None:
        return JsonResponse(
            {"error": "Неверные Telegram initData"},
            status=401,
        )

    try:
        telegram_id = int(telegram_data["id"])
    except (TypeError, ValueError, KeyError):
        return JsonResponse(
            {"error": "Некорректный Telegram user"},
            status=401,
        )

    try:
        user = TelegramUser.objects.get(
            telegram_id=telegram_id,
        )
    except TelegramUser.DoesNotExist:
        return JsonResponse(
            {"error": "Пользователь Health Secretary не найден"},
            status=404,
        )

    today = timezone.localdate()
    now = timezone.now()

    tasks = list(
        get_or_generate_daily_tasks(
            user=user,
            target_date=today,
        ).select_related("plan_item")
    )

    task_items = []

    completed_count = 0
    active_count = 0

    for task in tasks:
        status = get_effective_task_status(
            task,
            now=now,
        )

        if status == "cancelled":
            continue

        active_count += 1

        if status == "completed":
            completed_count += 1

        task_items.append(
            {
                "id": task.id,
                "kind": task.kind,
                "title": task.title,
                "time": timezone.localtime(
                    task.planned_at
                ).strftime("%H:%M"),
                "status": status,
            }
        )
    activity = DailyActivity.objects.filter(
        user=user,
        date=today,
    ).first()
    weather = None

    if user.weather_enabled and user.city:
        weather = _get_weather_for_city(
            user.city
        )

    return JsonResponse(
        {
            "date": today.isoformat(),
            "user": {
                "telegram_id": user.telegram_id,
                "first_name": telegram_data.get(
                    "first_name",
                    "",
                ),
            },
            "summary": {
                "completed": completed_count,
                "total": active_count,
            },
            "activity": {
                "steps": activity.steps if activity else 0,
                "calories_burned": (
                    activity.calories_burned
                    if activity
                    else None
                ),
                "distance_km": (
                    activity.distance_km
                    if activity
                    else None
                ),
            },
            "weather": weather,
            "tasks": task_items,
        }
    )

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
