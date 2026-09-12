import os
import tempfile
from datetime import datetime, date, timedelta
from pathlib import Path

from django.db import models, transaction
from django.conf import settings as django_settings
from django.core.exceptions import ValidationError
from django.utils import timezone
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, FSInputFile, ErrorEvent
from aiogram.filters import Command, CommandObject, ExceptionTypeFilter
from aiogram.exceptions import TelegramForbiddenError
from aiogram.fsm.context import FSMContext
from asgiref.sync import sync_to_async

from diary.models import TelegramUser, Entry, Medication, ReminderLog, WeeklyPlan, CheckinLog, DailyActivity, CATEGORY_LABELS
from webapp.models import TelegramLinkToken, UserProfile
from .transcribe import transcribe_audio
from .vision import estimate_calories
from .parsing import (
    extract_weight,
    extract_pressure,
    extract_pulse,
    parse_weekly_plan,
    parse_single_time,
    parse_multiple_times,
)

from .states import MedSetup, ExercisePlanSetup, GoalSetup, CheckinSetup, ProfileSetup
from .charts import build_line_chart, build_pressure_chart, build_frequency_chart
from .calories import calculate_targets, GOAL_LABELS
from .consultant import build_user_summary, get_consultant_response
from .medication_parser import parse_medication_command
from .keyboards import (
    medication_list_keyboard,
    medication_delete_confirm_keyboard,
    medication_delete_all_confirm_keyboard,
    main_keyboard,
    calendar_categories_keyboard,
    medicine_extra_keyboard,
    medication_confirmation_keyboard,
    med_taken_keyboard,
    scale_keyboard,
    exercise_menu_keyboard,
    settings_menu_keyboard,
    chart_period_keyboard,
    checkin_settings_keyboard,
    sex_keyboard,
    goal_keyboard,
    profile_edit_keyboard,
    sync_settings_keyboard,
    BUTTON_TO_CATEGORY,
    EXERCISE_BUTTON,
    MOOD_BUTTON,
    CALENDAR_BUTTON,
    SETTINGS_BUTTON,
    AI_BUTTON,
    CATEGORY_ICONS,
    WEEKDAYS_SHORT,
    TODAY_BUTTON,
    METRICS_BUTTON,
    metrics_keyboard,
)
from .calendar_view import build_month_keyboard, shift_month

router = Router()

VERSION_FILE = Path(__file__).resolve().parent.parent / "VERSION"


def get_version() -> str:
    try:
        return VERSION_FILE.read_text().strip()
    except FileNotFoundError:
        return "неизвестна"


# ---------- вспомогательные функции для работы с БД (Django ORM синхронный) ----------

@sync_to_async
def get_or_create_user(tg_user) -> TelegramUser:
    user, _ = TelegramUser.objects.get_or_create(
        telegram_id=tg_user.id,
        defaults={"username": tg_user.username, "full_name": tg_user.full_name},
    )
    # если писал нам — значит точно не заблокировал; снимаем отметку, если была
    if user.is_blocked:
        user.is_blocked = False
        user.save(update_fields=["is_blocked"])
    return user


@sync_to_async
def mark_user_blocked(telegram_id: int):
    TelegramUser.objects.filter(telegram_id=telegram_id).update(is_blocked=True)


def _get_unified_profile(user: TelegramUser) -> dict:
    if user.web_user_id:
        profile, _ = UserProfile.objects.get_or_create(user_id=user.web_user_id)

        return {
            "sex": profile.sex or user.sex,
            "height_cm": (
                profile.height_cm
                if profile.height_cm is not None
                else user.height_cm
            ),
            "weight_kg": profile.weight_kg,
            "age": (
                profile.age
                if profile.age is not None
                else user.age
            ),
            "goal": profile.goal or user.goal,
            "target_weight": (
                profile.target_weight
                if profile.target_weight is not None
                else user.target_weight
            ),
            "source": "web",
        }

    return {
        "sex": user.sex,
        "height_cm": user.height_cm,
        "weight_kg": None,
        "age": user.age,
        "goal": user.goal,
        "target_weight": user.target_weight,
        "source": "telegram",
    }


@sync_to_async
def get_unified_profile(user: TelegramUser) -> dict:
    return _get_unified_profile(user)


def _save_unified_profile(
    user: TelegramUser,
    *,
    sex=None,
    height_cm=None,
    weight_kg=None,
    age=None,
    goal=None,
    target_weight=None,
):
    if user.web_user_id:
        profile, _ = UserProfile.objects.get_or_create(user_id=user.web_user_id)

        if sex is not None:
            profile.sex = sex
        if height_cm is not None:
            profile.height_cm = height_cm
        if weight_kg is not None:
            profile.weight_kg = weight_kg
        if age is not None:
            profile.age = age
        if goal is not None:
            profile.goal = goal
        if target_weight is not None:
            profile.target_weight = target_weight

        profile.save()

    # Временный dual-write:
    # старые части Telegram-бота ещё читают поля TelegramUser.
    update_fields = []

    if sex is not None:
        user.sex = sex
        update_fields.append("sex")

    if height_cm is not None:
        user.height_cm = height_cm
        update_fields.append("height_cm")

    if age is not None:
        user.age = age
        update_fields.append("age")

    if goal is not None:
        user.goal = goal
        update_fields.append("goal")

    if target_weight is not None:
        user.target_weight = target_weight
        update_fields.append("target_weight")

    if update_fields:
        user.save(update_fields=update_fields)


@sync_to_async
def save_unified_profile(
    user: TelegramUser,
    *,
    sex=None,
    height_cm=None,
    weight_kg=None,
    age=None,
    goal=None,
    target_weight=None,
):
    return _save_unified_profile(
        user,
        sex=sex,
        height_cm=height_cm,
        weight_kg=weight_kg,
        age=age,
        goal=goal,
        target_weight=target_weight,
    )


@sync_to_async
def set_active_category(user: TelegramUser, category: str):
    user.active_category = category
    user.save(update_fields=["active_category"])


@sync_to_async
def save_entry(user: TelegramUser, text: str, source: str, category: str,
                value=None, value_secondary=None, calories: int = None) -> Entry:
    entry = Entry.objects.create(
        user=user, text=text, source=source, category=category,
        value=value, value_secondary=value_secondary, calories=calories,
    )

    # Для связанного web-аккаунта текущее значение веса
    # синхронизируем с общим UserProfile.
    if category == "weight" and value is not None:
        _save_unified_profile(
            user,
            weight_kg=value,
        )

    return entry

@sync_to_async
def save_pressure_and_complete_task(
    user: TelegramUser,
    text: str,
    source: str,
    systolic: float,
    diastolic: float,
    pulse=None,
):
    """
    Сохраняет давление и, если на сегодня есть подходящая задача
    измерения давления, отмечает её выполненной.
    """
    from diary.models import DailyTask
    from diary.services import complete_daily_task

    entry = Entry.objects.create(
        user=user,
        text=text,
        source=source,
        category="pressure",
        value=systolic,
        value_secondary=diastolic,
    )

    today = timezone.localdate()
    now = timezone.now()

    tasks = DailyTask.objects.filter(
        user=user,
        date=today,
        kind="measurement",
        status="planned",
    ).select_related("plan_item")

    pressure_tasks = [
        task
        for task in tasks
        if task.plan_item
        and task.plan_item.config.get("metric") == "blood_pressure"
    ]

    task = None

    # Если уже наступили одна или несколько задач давления,
    # закрываем последнюю по времени.
    past_tasks = [
        item for item in pressure_tasks
        if item.planned_at <= now
    ]

    if past_tasks:
        task = max(
            past_tasks,
            key=lambda item: item.planned_at,
        )
    else:
        # Разрешаем выполнить задачу немного раньше,
        # но не закрываем задачи, запланированные через несколько часов.
        early_window = now + timedelta(minutes=30)

        upcoming_tasks = [
            item for item in pressure_tasks
            if now < item.planned_at <= early_window
        ]

        if upcoming_tasks:
            task = min(
                upcoming_tasks,
                key=lambda item: item.planned_at,
            )
    if task:
        result_data = {
            "systolic": systolic,
            "diastolic": diastolic,
        }

        if pulse is not None:
            result_data["pulse"] = pulse

        complete_daily_task(
            task,
            result_entry=entry,
            result_data=result_data,
        )

    return entry, task


@sync_to_async
def get_today_calories(user: TelegramUser) -> int:
    today = date.today()
    total = Entry.objects.filter(
        user=user, source="photo", created_at__date=today, calories__isnull=False
    ).aggregate(total=models.Sum("calories"))["total"]
    return total or 0


@sync_to_async
def get_category_entries(user: TelegramUser, category: str, days: int = 30):
    since = timezone.now() - timedelta(days=days)
    qs = Entry.objects.filter(user=user, created_at__gte=since)
    if category != "all":
        qs = qs.filter(category=category)
    return list(qs.order_by("created_at"))


@sync_to_async
def get_days_with_entries(user: TelegramUser, year: int, month: int) -> set:
    days = Entry.objects.filter(
        user=user, created_at__year=year, created_at__month=month
    ).values_list("created_at__day", flat=True).distinct()
    return set(days)


@sync_to_async
def get_entries_for_day(user: TelegramUser, year: int, month: int, day: int):
    qs = Entry.objects.filter(
        user=user, created_at__year=year, created_at__month=month, created_at__day=day
    ).order_by("created_at")
    return list(qs)


@sync_to_async
def get_activity_for_day(user: TelegramUser, year: int, month: int, day: int):
    from datetime import date as date_cls
    return DailyActivity.objects.filter(user=user, date=date_cls(year, month, day)).first()


@sync_to_async
def get_weekly_plan(user: TelegramUser):
    return list(WeeklyPlan.objects.filter(user=user).order_by("weekday"))


@sync_to_async
def get_plan_for_weekday(user: TelegramUser, weekday: int):
    return WeeklyPlan.objects.filter(user=user, weekday=weekday).first()


@sync_to_async
def save_weekly_plan(user: TelegramUser, plan: dict):
    """plan: {weekday_int: 'описание'}. Полностью заменяет старый план новым."""
    WeeklyPlan.objects.filter(user=user).delete()
    WeeklyPlan.objects.bulk_create([
        WeeklyPlan(user=user, weekday=wd, description=desc) for wd, desc in plan.items()
    ])


async def save_target_weight(user: TelegramUser, weight: float):
    await save_unified_profile(
        user,
        target_weight=weight,
    )


@sync_to_async
def get_latest_weight(user: TelegramUser):
    entry = (
        Entry.objects
        .filter(user=user, category="weight", value__isnull=False)
        .order_by("-created_at")
        .first()
    )

    if entry:
        return entry.value

    # Если Telegram-истории ещё нет, используем вес,
    # введённый пользователем через web-профиль.
    profile = _get_unified_profile(user)
    return profile["weight_kg"]


async def save_profile(
    user: TelegramUser,
    sex: str,
    weight: float,
    height: float,
    age: int,
    goal: str,
):
    await save_unified_profile(
        user,
        sex=sex,
        weight_kg=weight,
        height_cm=height,
        age=age,
        goal=goal,
    )


@sync_to_async
def gather_consultant_data(user: TelegramUser) -> dict:
    since = timezone.localtime(timezone.now()) - timedelta(days=14)
    entries = Entry.objects.filter(user=user, created_at__gte=since)

    weight_series = list(
        entries.filter(category="weight", value__isnull=False).order_by("created_at").values_list("value", flat=True)
    )
    pressure_qs = entries.filter(category="pressure", value__isnull=False, value_secondary__isnull=False) \
        .order_by("created_at").values_list("value", "value_secondary")
    pressure_series = list(pressure_qs)
    mood_values = list(entries.filter(category="mood", value__isnull=False).values_list("value", flat=True))
    exercise_count = entries.filter(category="exercise").count()

    calories_total = entries.filter(source="photo", calories__isnull=False).aggregate(
        s=models.Sum("calories")
    )["s"]

    calories_target = None
    profile_str = None

    profile = _get_unified_profile(user)
    profile_complete = all([
        profile["sex"],
        profile["height_cm"],
        profile["age"],
        profile["goal"],
    ])

    if profile_complete:
        profile_str = (
            f"{dict(UserProfile.SEX_CHOICES).get(profile['sex'])}, {profile['age']} лет, "
            f"рост {profile['height_cm']:.0f} см, цель — {GOAL_LABELS.get(profile['goal'])}"
        )

        latest_weight = weight_series[-1] if weight_series else None

        if latest_weight:
            targets = calculate_targets(
                profile["sex"],
                latest_weight,
                profile["height_cm"],
                profile["age"],
                profile["goal"],
            )
            calories_target = targets["target"]

    meds_qs = ReminderLog.objects.filter(medication__user=user, date__gte=since.date())
    meds_total = meds_qs.count()
    meds_taken = meds_qs.filter(taken=True).count()

    steps_values = list(
        DailyActivity.objects.filter(user=user, date__gte=since.date(), steps__isnull=False)
        .values_list("steps", flat=True)
    )
    avg_steps = round(sum(steps_values) / len(steps_values)) if steps_values else None

    return {
        "profile": profile_str,
        "weight_series": weight_series,
        "pressure_series": pressure_series,
        "mood_values": mood_values,
        "exercise_count": exercise_count,
        "avg_steps": avg_steps,
        "calories_total": calories_total,
        "calories_target": calories_target,
        "meds_total": meds_total,
        "meds_taken": meds_taken,
    }


# ---------- команды ----------

@sync_to_async
def link_telegram_account(tg_user, token_str: str):
    """
    Безопасно привязывает Telegram-пользователя к web-аккаунту.

    Возвращает:
        ("linked", email)          — успешно привязан
        ("already_linked", email) — уже привязан к этому аккаунту
        ("expired", None)         — токен просрочен
        ("invalid", None)         — токен неверный или использован
        ("telegram_conflict", None)
        ("web_conflict", None)
    """

    with transaction.atomic():
        try:
            token = (
                TelegramLinkToken.objects
                .select_for_update()
                .select_related("user")
                .get(token=token_str, used=False)
            )
        except (TelegramLinkToken.DoesNotExist, ValueError, ValidationError):
            return "invalid", None

        if token.is_expired:
            return "expired", None

        telegram_user, _ = TelegramUser.objects.get_or_create(
            telegram_id=tg_user.id,
            defaults={
                "username": tg_user.username,
                "full_name": tg_user.full_name,
            },
        )

        # Этот Telegram уже связан с другим web-аккаунтом.
        if (
            telegram_user.web_user_id is not None
            and telegram_user.web_user_id != token.user_id
        ):
            return "telegram_conflict", None

        # Этот web-аккаунт уже связан с другим Telegram.
        another_telegram = (
            TelegramUser.objects
            .filter(web_user_id=token.user_id)
            .exclude(pk=telegram_user.pk)
            .exists()
        )

        if another_telegram:
            return "web_conflict", None

        # Этот Telegram уже связан именно с этим web-аккаунтом.
        if telegram_user.web_user_id == token.user_id:
            telegram_user.username = tg_user.username
            telegram_user.full_name = tg_user.full_name
            telegram_user.save(update_fields=["username", "full_name"])

            token.used = True
            token.save(update_fields=["used"])

            return "already_linked", token.user.email

        telegram_user.web_user = token.user
        telegram_user.username = tg_user.username
        telegram_user.full_name = tg_user.full_name
        telegram_user.save()

        token.used = True
        token.save(update_fields=["used"])

        return "linked", token.user.email

@router.message(Command("start"))
async def cmd_start(message: Message, command: CommandObject):
    payload = command.args

    if payload:
        status, _ = await link_telegram_account(
            message.from_user,
            payload.strip(),
        )

        if status == "linked":
            await message.answer(
                "✅ Telegram успешно подключён к вашему аккаунту Health Secretary.\n\n"
                "Теперь сайт и Telegram используют единый профиль."
            )

        elif status == "already_linked":
            await message.answer(
                "✅ Этот Telegram уже подключён к вашему аккаунту Health Secretary."
            )

        elif status == "expired":
            await message.answer(
                "⚠️ Срок действия ссылки истёк.\n\n"
                "Вернитесь на сайт Health Secretary и получите новую ссылку."
            )
            return

        elif status == "telegram_conflict":
            await message.answer(
                "⚠️ Этот Telegram уже подключён к другому аккаунту Health Secretary."
            )
            return

        elif status == "web_conflict":
            await message.answer(
                "⚠️ Этот аккаунт Health Secretary уже подключён к другому Telegram."
            )
            return

        else:
            await message.answer(
                "⚠️ Ссылка недействительна или уже была использована.\n\n"
                "Вернитесь на сайт Health Secretary и получите новую ссылку."
            )
            return

    await get_or_create_user(message.from_user)

    await message.answer(
        "Привет! Я твой секретарь по здоровью 🩺\n\n"
        "Внизу — кнопки разделов. Нажми нужную (например «⚖️ Вес»), "
        "а потом просто скажи или напиши показание — я запишу его именно туда.\n\n"
        "«🏃 Занятия» — план тренировок по дням недели и быстрые отметки о выполнении.\n"
        "«😊 Настроение» — оценка от 1 до 10 в один тап.\n"
        "«⚙️ Настройки» — расписание лекарств, цель по весу и другое.\n"
        "«📅 Календарь» покажет историю и прогресс по любому разделу.",
        reply_markup=main_keyboard(),
    )
@router.message(Command("version"))
async def cmd_version(message: Message):
    await message.answer(f"🏷 Версия бота: {get_version()}")


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state is None:
        await message.answer("Сейчас нет активного диалога — отменять нечего.", reply_markup=main_keyboard())
        return
    await state.clear()
    await message.answer("Отменено. Можно продолжать как обычно.", reply_markup=main_keyboard())


@router.message(Command("add_med"))
async def cmd_add_med(message: Message):
    """Формат: /add_med Витамин D 09:00 1 капсула"""
    user = await get_or_create_user(message.from_user)
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.answer(
            "Формат команды:\n/add_med Название ЧЧ:ММ [дозировка]\n\n"
            "Пример:\n/add_med Витамин D 09:00 1 капсула"
        )
        return

    parts = args[1].split()
    time_str = None
    for p in parts:
        if ":" in p and len(p) <= 5:
            time_str = p
            break

    if not time_str:
        await message.answer("Не нашёл время в формате ЧЧ:ММ. Пример: /add_med Витамин D 09:00")
        return

    name = args[1].split(time_str)[0].strip()
    dosage = args[1].split(time_str)[1].strip() if len(args[1].split(time_str)) > 1 else ""

    from diary.models import Medication
    from diary.services import sync_medication_plan

    @sync_to_async
    def _create():
        hh, mm = map(int, time_str.split(":"))

        med = Medication.objects.create(
            user=user,
            name=name,
            dosage=dosage,
            time=datetime.strptime(
                    f"{hh:02d}:{mm:02d}",
                    "%H:%M",
                ).time(),
        )

        sync_medication_plan(med)

        return med

    try:
        await _create()
        await message.answer(f"✅ Добавил плановое напоминание: {name} в {time_str}" + (f" ({dosage})" if dosage else ""))
    except Exception as e:
        await message.answer(f"Не получилось добавить: {e}")

async def show_medication_list(target, user):
    @sync_to_async
    def _get():
        return list(
            Medication.objects
            .filter(user=user, active=True)
            .order_by("time", "id")
        )

    meds = await _get()

    if not meds:
        await target.answer(
            "💊 Список лекарств пуст.\n\n"
            "Добавь лекарство голосом или через /add_med."
        )
        return

    lines = ["💊 Мои лекарства:\n"]

    for index, med in enumerate(meds, start=1):
        line = f"{index}. {med.name}"

        if med.dosage:
            line += f" — {med.dosage}"

        line += f"\n   🕐 {med.time:%H:%M}"

        lines.append(line)

    await target.answer(
        "\n\n".join(lines),
        reply_markup=medication_list_keyboard(meds),
    )


@router.message(Command("meds"))
async def cmd_meds(message: Message):
    user = await get_or_create_user(message.from_user)
    await show_medication_list(message, user)

@router.message(F.text == TODAY_BUTTON)
async def handle_today_button(message: Message):
    from diary.services import (
        get_or_generate_daily_tasks,
        get_effective_task_status,
    )

    user = await get_or_create_user(message.from_user)

    @sync_to_async
    def _get_tasks():
        tasks = list(
            get_or_generate_daily_tasks(
                user=user,
                target_date=timezone.localdate(),
            ).select_related("plan_item")
        )

        now = timezone.now()

        result = []

        for task in tasks:
            result.append(
                {
                    "id": task.id,
                    "title": task.title,
                    "kind": task.kind,
                    "planned_at": timezone.localtime(
                        task.planned_at
                    ),
                    "status": get_effective_task_status(
                        task,
                        now=now,
                    ),
                }
            )

        return result

    tasks = await _get_tasks()

    today = timezone.localdate()

    if not tasks:
        await message.answer(
            f"📋 Сегодня, {today:%d.%m.%Y}\n\n"
            "На сегодня пока ничего не запланировано."
        )
        return

    status_icons = {
        "planned": "⏳",
        "due": "🔔",
        "overdue": "⚠️",
        "completed": "✅",
        "skipped": "⏭",
        "cancelled": "❌",
    }

    lines = [
        f"📋 Сегодня, {today:%d.%m.%Y}",
        "",
    ]

    completed_count = 0
    active_count = 0

    for task in tasks:
        status = task["status"]

        if status == "completed":
            completed_count += 1

        if status != "cancelled":
            active_count += 1

        icon = status_icons.get(status, "•")
        time_text = task["planned_at"].strftime("%H:%M")

        lines.append(
            f"{icon} {time_text}  {task['title']}"
        )

    lines.extend(
        [
            "",
            f"Выполнено: {completed_count} из {active_count}",
        ]
    )

    await message.answer(
        "\n".join(lines),
        reply_markup=main_keyboard(),
    )

@router.message(F.text == METRICS_BUTTON)
async def handle_metrics_button(message: Message):
    await message.answer(
        "📊 Что хочешь записать?",
        reply_markup=metrics_keyboard(),
    )

@router.callback_query(F.data.startswith("metric:"))
async def handle_metric_select(callback: CallbackQuery):
    user = await get_or_create_user(callback.from_user)

    category = callback.data.split(":", 1)[1]

    allowed = {
        "pressure": "❤️ Давление",
        "weight": "⚖️ Вес",
        "mood": "😊 Настроение",
    }

    label = allowed.get(category)

    if label is None:
        await callback.answer(
            "Неизвестный показатель.",
            show_alert=True,
        )
        return

    await set_active_category(user, category)

    await callback.answer()

    prompts = {
        "pressure": (
            "❤️ Давление выбрано.\n\n"
            "Напиши или скажи голосом, например:\n"
            "«128 на 82, пульс 65»"
        ),
        "weight": (
            "⚖️ Вес выбран.\n\n"
            "Напиши или скажи голосом, например:\n"
            "«92.4 кг»"
        ),
        "mood": (
            "😊 Настроение выбрано.\n\n"
            "Расскажи голосом или напиши, как себя чувствуешь."
        ),
    }

    await callback.message.answer(
        prompts[category],
        reply_markup=main_keyboard(),
    )

@router.callback_query(F.data == "meds:list")
async def handle_meds_list(callback: CallbackQuery):
    user = await get_or_create_user(callback.from_user)

    await callback.answer()

    await show_medication_list(
        callback.message,
        user,
    )

@router.callback_query(F.data.startswith("meddelete:ask:"))
async def handle_med_delete_ask(callback: CallbackQuery):
    user = await get_or_create_user(callback.from_user)

    try:
        medication_id = int(callback.data.split(":")[-1])
    except (ValueError, AttributeError):
        await callback.answer("Некорректные данные", show_alert=True)
        return

    @sync_to_async
    def _get_medication():
        return (
            Medication.objects
            .filter(
                id=medication_id,
                user=user,
                active=True,
            )
            .first()
        )

    medication = await _get_medication()

    if medication is None:
        await callback.answer(
            "Лекарство уже удалено или не найдено.",
            show_alert=True,
        )
        return

    await callback.answer()

    await callback.message.answer(
        f"Удалить «{medication.name}» "
        f"({medication.time:%H:%M})?",
        reply_markup=medication_delete_confirm_keyboard(
            medication.id
        ),
    )


@router.callback_query(F.data.startswith("meddelete:confirm:"))
async def handle_med_delete_confirm(callback: CallbackQuery):
    user = await get_or_create_user(callback.from_user)

    try:
        medication_id = int(callback.data.split(":")[-1])
    except (ValueError, AttributeError):
        await callback.answer("Некорректные данные", show_alert=True)
        return

    @sync_to_async
    @transaction.atomic
    def _delete():
        medication = (
            Medication.objects
            .select_for_update()
            .filter(
                id=medication_id,
                user=user,
            )
            .first()
        )

        if medication is None:
            return None

        from diary.models import DailyTask, PlanItem

        plan_item = (
            PlanItem.objects
            .filter(
                user=user,
                kind="medication",
                config__medication_id=medication.id,
            )
            .order_by("id")
            .first()
        )

        if plan_item is not None:
            DailyTask.objects.filter(
                user=user,
                plan_item=plan_item,
                status__in=[
                    "planned",
                    "due",
                    "overdue",
                ],
            ).update(
                status="cancelled",
                result_data={
                    "cancel_reason": "medication_deleted",
                },
            )

            plan_item.delete()

        name = medication.name
        medication.delete()

        return name

    name = await _delete()

    if name is None:
        await callback.answer(
            "Лекарство уже удалено.",
            show_alert=True,
        )
        return

    await callback.answer("Удалено")

    try:
        await callback.message.edit_reply_markup(
            reply_markup=None
        )
    except Exception:
        pass

    await callback.message.answer(
        f"🗑 «{name}» удалено из списка."
    )


@router.callback_query(F.data == "meddeleteall:ask")
async def handle_med_delete_all_ask(callback: CallbackQuery):
    user = await get_or_create_user(callback.from_user)

    @sync_to_async
    def _count():
        return Medication.objects.filter(
            user=user,
            active=True,
        ).count()

    count = await _count()

    if count == 0:
        await callback.answer(
            "Список уже пуст.",
            show_alert=True,
        )
        return

    await callback.answer()

    await callback.message.answer(
        f"⚠️ Удалить все лекарства?\n\n"
        f"Сейчас в списке: {count}.",
        reply_markup=medication_delete_all_confirm_keyboard(),
    )


@router.callback_query(F.data == "meddeleteall:confirm")
async def handle_med_delete_all_confirm(callback: CallbackQuery):
    user = await get_or_create_user(callback.from_user)

    @sync_to_async
    @transaction.atomic
    def _delete_all():
        from diary.models import DailyTask, PlanItem

        medications = list(
            Medication.objects
            .select_for_update()
            .filter(user=user)
        )

        medication_ids = [m.id for m in medications]

        if not medication_ids:
            return 0

        plan_items = list(
            PlanItem.objects.filter(
                user=user,
                kind="medication",
                config__medication_id__in=medication_ids,
            )
        )

        plan_item_ids = [p.id for p in plan_items]

        if plan_item_ids:
            DailyTask.objects.filter(
                user=user,
                plan_item_id__in=plan_item_ids,
                status__in=[
                    "planned",
                    "due",
                    "overdue",
                ],
            ).update(
                status="cancelled",
                result_data={
                    "cancel_reason": "all_medications_deleted",
                },
            )

            PlanItem.objects.filter(
                id__in=plan_item_ids
            ).delete()

        count = len(medications)

        Medication.objects.filter(
            id__in=medication_ids
        ).delete()

        return count

    count = await _delete_all()

    await callback.answer("Готово")

    try:
        await callback.message.edit_reply_markup(
            reply_markup=None
        )
    except Exception:
        pass

    await callback.message.answer(
        f"🧹 Список лекарств очищен.\n"
        f"Удалено записей: {count}."
    )


@router.callback_query(F.data == "meddelete:cancel")
async def handle_med_delete_cancel(callback: CallbackQuery):
    await callback.answer("Отменено")

    try:
        await callback.message.edit_reply_markup(
            reply_markup=None
        )
    except Exception:
        pass

# ---------- нажатия на кнопки разделов ----------

@router.message(F.text.in_(BUTTON_TO_CATEGORY.keys()))
async def handle_category_button(message: Message):
    user = await get_or_create_user(message.from_user)
    category = BUTTON_TO_CATEGORY[message.text]
    await set_active_category(user, category)
    label = CATEGORY_LABELS.get(category, category)

    if category == "medicine":
        await message.answer(
            f"Раздел выбран: {label}\n\n"
            "Можно просто отметить разовый приём, например: «принял витамин D».\n\n"
            "А чтобы создать регулярное расписание, скажи или напиши одной фразой, например:\n"
            "«Магний 200 мг каждый день в 21:30»\n"
            "или «Омега 3 одна капсула в 9 и в 21».\n\n"
            "Перед сохранением я обязательно покажу, как понял команду.",
            reply_markup=main_keyboard(),
        )
        await message.answer(
            "⚙️ Можно также запустить отдельную настройку:",
            reply_markup=medicine_extra_keyboard(),
        )
        return

    await message.answer(
        f"Раздел выбран: {label}\n"
        f"Теперь скажи голосом или напиши — запишу сюда.",
        reply_markup=main_keyboard(),
    )


@router.message(F.text == EXERCISE_BUTTON)
async def handle_exercise_button(message: Message):
    user = await get_or_create_user(message.from_user)
    await set_active_category(user, "exercise")
    await message.answer(
        "Раздел выбран: 🏃 Занятия\n\n"
        "Можешь рассказать голосом, как прошла тренировка — запишу как обычную заметку.\n"
        "А для быстрых действий — меню ниже:",
        reply_markup=main_keyboard(),
    )
    await message.answer("Меню тренировок:", reply_markup=exercise_menu_keyboard())


@router.callback_query(F.data == "ex:today")
async def handle_exercise_today(callback: CallbackQuery):
    user = await get_or_create_user(callback.from_user)
    weekday = timezone.localtime(timezone.now()).date().weekday()
    plan = await get_plan_for_weekday(user, weekday)
    await callback.answer()
    if plan:
        await callback.message.answer(f"📋 Сегодня ({WEEKDAYS_SHORT[weekday]}) по плану: {plan.description}")
    else:
        await callback.message.answer(
            f"📋 На сегодня ({WEEKDAYS_SHORT[weekday]}) в плане ничего не задано.\n"
            f"Настроить план можно через «✏️ Настроить план на неделю»."
        )


@router.callback_query(F.data == "ex:setplan")
async def handle_exercise_setplan(callback: CallbackQuery, state: FSMContext):
    await state.set_state(ExercisePlanSetup.waiting_for_plan)
    await callback.message.answer(
        "Скажи или напиши план тренировок по дням недели. Можно голосом одним сообщением, "
        "например: «понедельник грудь и трицепс, вторник ноги, среда отдых, четверг спина и бицепс».\n\n"
        "Текстом можно и по строкам:\n"
        "Пн: грудь, трицепс\nВт: ноги\nСр: отдых\n\n"
        "Можно перечислить не все дни — остальные будут считаться свободными от тренировок.\n"
        "Настройка полностью заменит предыдущий план. /cancel — выйти без сохранения."
    )
    await callback.answer()


@router.message(ExercisePlanSetup.waiting_for_plan)
async def handle_exercise_plan_text(message: Message, state: FSMContext, bot):
    text = await _get_text_from_message(message, bot)
    if not text:
        await message.answer("Не понял план. Скажи или напиши по дням, например: «понедельник ноги, вторник руки»")
        return

    plan = parse_weekly_plan(text)
    if not plan:
        await message.answer(
            "Не смог распознать ни одного дня недели. Пример: «понедельник ноги, вторник отдых» — "
            "голосом или текстом, дни можно просто перечислить подряд.\n"
            "Попробуй ещё раз, либо набери /cancel, чтобы выйти из настройки."
        )
        return

    user = await get_or_create_user(message.from_user)
    await save_weekly_plan(user, plan)
    await state.clear()

    lines = ["✅ План сохранён:\n"]
    for wd in sorted(plan.keys()):
        lines.append(f"{WEEKDAYS_SHORT[wd]}: {plan[wd]}")
    await message.answer("\n".join(lines), reply_markup=main_keyboard())


@router.callback_query(F.data == "ex:done")
async def handle_exercise_done(callback: CallbackQuery):
    user = await get_or_create_user(callback.from_user)
    weekday = timezone.localtime(timezone.now()).date().weekday()
    plan = await get_plan_for_weekday(user, weekday)
    text = f"Тренировка выполнена ({plan.description})" if plan else "Тренировка выполнена"

    await save_entry(user, text=text, source="text", category="exercise")
    await callback.answer("Отмечено ✅")
    await callback.message.answer("⭐ Как прошла тренировка? Оцени от 1 до 10:", reply_markup=scale_keyboard("exrate"))


@router.callback_query(F.data.startswith("exrate:"))
async def handle_exercise_rating(callback: CallbackQuery):
    n = int(callback.data.split(":")[1])
    user = await get_or_create_user(callback.from_user)
    await save_entry(user, text=f"Оценка тренировки: {n}/10", source="text", category="exercise", value=float(n))
    await callback.answer("Записал")
    try:
        await callback.message.edit_text(f"⭐ Оценка тренировки: {n}/10 — записано. Хорошая работа! 💪")
    except Exception:
        pass


@router.message(F.text == MOOD_BUTTON)
async def handle_mood_button(message: Message):
    await message.answer("Как настроение сейчас? Отметь от 1 до 10:", reply_markup=scale_keyboard("mood"))


@router.callback_query(F.data.startswith("mood:"))
async def handle_mood_scale(callback: CallbackQuery):
    n = int(callback.data.split(":")[1])
    user = await get_or_create_user(callback.from_user)
    await save_entry(user, text=f"Настроение: {n}/10", source="text", category="mood", value=float(n))
    await callback.answer(f"Записал: {n}/10")
    try:
        await callback.message.edit_text(f"😊 Настроение: {n}/10 — записано.")
    except Exception:
        pass


@router.message(F.text == SETTINGS_BUTTON)
async def handle_settings_button(message: Message):
    await message.answer("⚙️ Настройки:", reply_markup=settings_menu_keyboard())


@router.callback_query(F.data == "settings:goal")
async def handle_settings_goal(callback: CallbackQuery, state: FSMContext):
    await state.set_state(GoalSetup.waiting_for_weight)
    await callback.message.answer("Какой у тебя целевой вес? Напиши число в кг, например 85")
    await callback.answer()


@router.message(GoalSetup.waiting_for_weight)
async def handle_goal_weight(message: Message, state: FSMContext, bot):
    text = await _get_text_from_message(message, bot)
    weight = extract_weight(text) if text else None
    if weight is None:
        await message.answer("Не понял число. Напиши, например: 85")
        return

    user = await get_or_create_user(message.from_user)
    await save_target_weight(user, weight)
    await state.clear()
    await message.answer(
        f"🎯 Цель сохранена: {weight} кг. Буду показывать прогресс в разделе «Вес» и в календаре.",
        reply_markup=main_keyboard(),
    )


# ---------- профиль и расчёт нормы калорий ----------

@router.callback_query(F.data == "settings:profile")
async def handle_settings_profile(callback: CallbackQuery, state: FSMContext):
    user = await get_or_create_user(callback.from_user)

    profile = await get_unified_profile(user)

    profile_complete = all([
        profile["sex"],
        profile["height_cm"],
        profile["age"],
        profile["goal"],
    ])

    if profile_complete:
        weight = await get_latest_weight(user)
        summary = (
            f"👤 Пол: {dict(UserProfile.SEX_CHOICES).get(profile['sex'])}\n"
            f"📏 Рост: {profile['height_cm']:.0f} см\n"
            f"🎂 Возраст: {profile['age']}\n"
            f"🎯 Цель: {GOAL_LABELS.get(profile['goal'])}"
        )
        if weight:
            targets = calculate_targets(
                profile["sex"],
                weight,
                profile["height_cm"],
                profile["age"],
                profile["goal"],
            )
            summary += (
                f"\n\n📊 При текущем весе {weight} кг:\n"
                f"Базовый обмен: ~{targets['bmr']} ккал\n"
                f"Дневная норма под цель: ~{targets['target']} ккал\n\n"
                f"⚠️ Оценка приблизительная (усреднённая активность), ориентир, не медицинское предписание."
            )
        else:
            summary += "\n\nЗапиши вес в разделе «⚖️ Вес», чтобы увидеть дневную норму калорий."

        await callback.message.answer(summary, reply_markup=profile_edit_keyboard())
        await callback.answer()
        return

    await callback.answer()
    await callback.message.answer("Заполним профиль — понадобится примерно 4 коротких ответа. Какой пол?", reply_markup=sex_keyboard())


@router.callback_query(F.data == "profile:restart")
async def handle_profile_restart(callback: CallbackQuery):
    await callback.message.answer("Какой пол?", reply_markup=sex_keyboard())
    await callback.answer()


@router.callback_query(F.data.startswith("profile:sex:"))
async def handle_profile_sex(callback: CallbackQuery, state: FSMContext):
    sex = callback.data.split(":")[2]
    await state.update_data(sex=sex)
    await state.set_state(ProfileSetup.waiting_for_weight)
    await callback.message.answer("Сколько ты сейчас весишь (в кг)?")
    await callback.answer()


@router.message(ProfileSetup.waiting_for_weight)
async def handle_profile_weight(message: Message, state: FSMContext, bot):
    text = await _get_text_from_message(message, bot)
    weight = extract_weight(text) if text else None
    if weight is None:
        await message.answer("Не понял число. Напиши, например: 85")
        return

    # заодно логируем как обычную запись веса — не пропадает даром
    user = await get_or_create_user(message.from_user)
    await save_entry(user, text=f"вес {weight}", source="text", category="weight", value=weight)

    await state.update_data(weight=weight)
    await state.set_state(ProfileSetup.waiting_for_height)
    await message.answer("Какой рост в см?")


@router.message(ProfileSetup.waiting_for_height)
async def handle_profile_height(message: Message, state: FSMContext, bot):
    text = await _get_text_from_message(message, bot)
    height = extract_weight(text) if text else None
    if height is None or not (100 <= height <= 250):
        await message.answer("Не понял рост. Напиши число в см, например: 175")
        return

    await state.update_data(height=height)
    await state.set_state(ProfileSetup.waiting_for_age)
    await message.answer("Сколько лет?")


@router.message(ProfileSetup.waiting_for_age)
async def handle_profile_age(message: Message, state: FSMContext, bot):
    text = await _get_text_from_message(message, bot)
    age = extract_weight(text) if text else None
    if age is None or not (10 <= age <= 100):
        await message.answer("Не понял возраст. Напиши число, например: 35")
        return

    await state.update_data(age=int(age))
    await state.set_state(ProfileSetup.waiting_for_goal)
    await message.answer("Какая цель?", reply_markup=goal_keyboard())


@router.callback_query(F.data.startswith("profile:goal:"))
async def handle_profile_goal(callback: CallbackQuery, state: FSMContext):
    goal = callback.data.split(":")[2]
    data = await state.get_data()
    sex = data.get("sex")
    weight = data.get("weight")
    height = data.get("height")
    age = data.get("age")

    if not all([sex, weight, height, age]):
        await callback.answer("Что-то пошло не так, начнём заново", show_alert=True)
        await state.clear()
        await callback.message.answer("Какой пол?", reply_markup=sex_keyboard())
        return

    user = await get_or_create_user(callback.from_user)
    await save_profile(user, sex, weight, height, age, goal)
    await state.clear()

    targets = calculate_targets(sex, weight, height, age, goal)
    await callback.answer()
    await callback.message.answer(
        f"✅ Профиль сохранён!\n\n"
        f"Базовый обмен: ~{targets['bmr']} ккал\n"
        f"Дневная норма под цель «{GOAL_LABELS.get(goal)}»: ~{targets['target']} ккал\n\n"
        f"⚠️ Это ориентировочная оценка (усреднённая активность), не медицинское предписание. "
        f"При серьёзных ограничениях по здоровью лучше свериться с врачом или диетологом.\n\n"
        f"Дальше это будет сравниваться с калориями по фото еды в разделе «Питание».",
        reply_markup=main_keyboard(),
    )


@router.callback_query(F.data.in_({"settings:anchor", "settings:tz"}))
async def handle_settings_stub(callback: CallbackQuery):
    await callback.answer("Эта настройка появится в одном из следующих обновлений 🙂", show_alert=True)


# ---------- синхронизация активности с часов (Health Connect через Tasker/MacroDroid) ----------

def _sync_instructions(api_key: str) -> str:
    endpoint = f"{django_settings.SITE_BASE_URL}/api/activity/sync/"
    return (
        f"⌚ Синхронизация с часами (шаги, калории, дистанция)\n\n"
        f"Работает через Tasker или MacroDroid на телефоне — они читают данные из "
        f"Health Connect (куда синхронизируется Samsung Health/Galaxy Watch и большинство "
        f"других часов) и раз в час отправляют их сюда.\n\n"
        f"🔑 Твой личный ключ:\n<code>{api_key}</code>\n\n"
        f"📡 Адрес для запроса:\n<code>{endpoint}</code>\n\n"
        f"Настройка в Tasker (кратко):\n"
        f"1. Установи плагин для Health Connect (например AutoHealth)\n"
        f"2. Создай задачу: получить шаги/калории за сегодня из Health Connect\n"
        f"3. Добавь действие HTTP Request:\n"
        f"   — Method: POST\n"
        f"   — URL: адрес выше\n"
        f"   — Headers: <code>Authorization: Bearer {api_key}</code>\n"
        f"   — Body (JSON): <code>{{\"steps\": %steps, \"calories_burned\": %calories}}</code>\n"
        f"4. Поставь профиль на повтор раз в час\n\n"
        f"⚠️ Никому не показывай этот ключ — с ним можно писать данные в твой дневник."
    )


@router.callback_query(F.data == "settings:sync")
async def handle_settings_sync(callback: CallbackQuery):
    user = await get_or_create_user(callback.from_user)
    await callback.message.answer(
        _sync_instructions(str(user.api_key)),
        reply_markup=sync_settings_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


@sync_to_async
def regenerate_api_key(user: TelegramUser) -> str:
    import uuid
    user.api_key = uuid.uuid4()
    user.save(update_fields=["api_key"])
    return str(user.api_key)


@router.callback_query(F.data == "sync:regenerate")
async def handle_sync_regenerate(callback: CallbackQuery):
    user = await get_or_create_user(callback.from_user)
    new_key = await regenerate_api_key(user)
    await callback.answer("Ключ обновлён, старый больше не работает")
    await callback.message.answer(_sync_instructions(new_key), reply_markup=sync_settings_keyboard(), parse_mode="HTML")


def _split_text(text: str, limit: int = 3800) -> list:
    """Режет длинный текст на части под лимит сообщений Telegram (~4096 символов)."""
    if len(text) <= limit:
        return [text]
    parts = []
    while text:
        parts.append(text[:limit])
        text = text[limit:]
    return parts


@router.message(F.text == AI_BUTTON)
async def handle_ai_consultant(message: Message):
    user = await get_or_create_user(message.from_user)
    await message.answer("🤖 Смотрю на твои данные за последние 2 недели, секунду...")

    data = await gather_consultant_data(user)
    summary = build_user_summary(data)

    try:
        response_text = await sync_to_async(get_consultant_response)(summary)
    except Exception as e:
        await message.answer(
            f"⚠️ Не удалось получить консультацию: {e}\n\n"
            f"Возможно, не задан GROQ_API_KEY в .env, или превышен бесплатный лимит запросов."
        )
        return

    for chunk in _split_text(response_text):
        await message.answer(chunk)


@router.callback_query(F.data == "settings:checkin")
async def handle_settings_checkin(callback: CallbackQuery):
    user = await get_or_create_user(callback.from_user)
    status = "включён ✅" if user.checkin_enabled else "выключен ⛔"
    time_str = user.checkin_time.strftime("%H:%M")
    await callback.message.answer(
        f"🌙 Вечерний чек-ин сейчас {status}, время: {time_str}\n\n"
        f"Раз в день бот проверит, что из разделов сегодня не заполнено, и напомнит.",
        reply_markup=checkin_settings_keyboard(user.checkin_enabled),
    )
    await callback.answer()


@sync_to_async
def toggle_checkin(user: TelegramUser) -> bool:
    user.checkin_enabled = not user.checkin_enabled
    user.save(update_fields=["checkin_enabled"])
    return user.checkin_enabled


@router.callback_query(F.data == "checkin:toggle")
async def handle_checkin_toggle(callback: CallbackQuery):
    user = await get_or_create_user(callback.from_user)
    enabled = await toggle_checkin(user)
    status = "включён ✅" if enabled else "выключен ⛔"
    try:
        await callback.message.edit_text(
            f"🌙 Вечерний чек-ин теперь {status}.",
            reply_markup=checkin_settings_keyboard(enabled),
        )
    except Exception:
        pass
    await callback.answer()


@router.callback_query(F.data == "checkin:settime")
async def handle_checkin_settime(callback: CallbackQuery, state: FSMContext):
    await state.set_state(CheckinSetup.waiting_for_time)
    await callback.message.answer("Во сколько присылать вечерний чек-ин? Формат ЧЧ:ММ, например 21:00")
    await callback.answer()


@sync_to_async
def save_checkin_time(user: TelegramUser, time_str: str):
    hh, mm = map(int, time_str.split(":"))
    user.checkin_time = f"{hh:02d}:{mm:02d}:00"
    user.save(update_fields=["checkin_time"])


@router.message(CheckinSetup.waiting_for_time)
async def handle_checkin_time_input(message: Message, state: FSMContext, bot):
    text = await _get_text_from_message(message, bot)
    time_str = parse_single_time(text) if text else None
    if not time_str:
        await message.answer("Не понял время. Напиши, например: 21:00")
        return

    user = await get_or_create_user(message.from_user)
    await save_checkin_time(user, time_str)
    await state.clear()
    await message.answer(f"🌙 Готово! Вечерний чек-ин теперь в {time_str}.", reply_markup=main_keyboard())


@router.message(F.text == CALENDAR_BUTTON)
async def handle_calendar_button(message: Message):
    user = await get_or_create_user(message.from_user)
    today = date.today()
    days_with_data = await get_days_with_entries(user, today.year, today.month)
    await message.answer(
        "📅 Выбери день, чтобы посмотреть, что записано:",
        reply_markup=build_month_keyboard(today.year, today.month, days_with_data),
    )


@router.callback_query(F.data == "noop")
async def handle_noop(callback: CallbackQuery):
    await callback.answer()


@router.callback_query(F.data.startswith("calnav:"))
async def handle_calendar_nav(callback: CallbackQuery):
    _, ym, direction = callback.data.split(":")
    year, month = map(int, ym.split("-"))
    year, month = shift_month(year, month, direction)

    user = await get_or_create_user(callback.from_user)
    days_with_data = await get_days_with_entries(user, year, month)
    await callback.message.edit_reply_markup(reply_markup=build_month_keyboard(year, month, days_with_data))
    await callback.answer()


@router.callback_query(F.data.startswith("calday:"))
async def handle_calendar_day(callback: CallbackQuery):
    _, date_str = callback.data.split(":", 1)
    y, m, d = map(int, date_str.split("-"))

    user = await get_or_create_user(callback.from_user)
    entries = await get_entries_for_day(user, y, m, d)
    activity = await get_activity_for_day(user, y, m, d)
    await callback.answer()

    day_label = f"{d:02d}.{m:02d}.{y}"
    if not entries and not activity:
        await callback.message.answer(f"📅 {day_label} — записей нет.")
        return

    lines = [f"📅 {day_label}\n"]

    if activity:
        parts = []
        if activity.steps is not None:
            parts.append(f"{activity.steps} шагов")
        if activity.distance_km is not None:
            parts.append(f"{activity.distance_km:.1f} км")
        if activity.calories_burned is not None:
            parts.append(f"{activity.calories_burned} ккал сожжено")
        if parts:
            lines.append(f"⌚ {', '.join(parts)}")

    for e in entries:
        icon = CATEGORY_ICONS.get(e.category, "📝")
        time_str = timezone.localtime(e.created_at).strftime("%H:%M")
        lines.append(f"{icon} {time_str} — {e.text}")

    text = "\n".join(lines)
    if len(text) > 4000:
        text = text[-4000:]
    await callback.message.answer(text)


@router.callback_query(F.data == "catmenu")
async def handle_category_menu(callback: CallbackQuery):
    await callback.message.answer("Какой раздел показать за 30 дней?", reply_markup=calendar_categories_keyboard())
    await callback.answer()


@router.callback_query(F.data.startswith("catview:"))
async def handle_calendar_choice(callback: CallbackQuery):
    user = await get_or_create_user(callback.from_user)
    category = callback.data.split(":", 1)[1]
    entries = await get_category_entries(user, category, days=30)

    if not entries:
        await callback.message.edit_text("Пока нет записей за последние 30 дней в этом разделе.")
        await callback.answer()
        return

    label = "📋 Всё вместе" if category == "all" else CATEGORY_LABELS.get(category, category)
    lines = [f"{label} — последние 30 дней:\n"]

    # для веса и давления — отдельный вид с трендом
    if category == "weight":
        values = [(timezone.localtime(e.created_at), e.value) for e in entries if e.value is not None]
        for dt, v in values:
            lines.append(f"  {dt.strftime('%d.%m %H:%M')} — {v} кг")
        if len(values) >= 2:
            delta = values[-1][1] - values[0][1]
            sign = "+" if delta > 0 else ""
            lines.append(f"\n📈 Изменение за период: {sign}{delta:.1f} кг")
        profile = await get_unified_profile(user)
        target_weight = profile["target_weight"]

        if target_weight and values:
            last_weight = values[-1][1]
            remaining = last_weight - target_weight
            if abs(remaining) < 0.1:
                lines.append(f"🎯 Цель достигнута! ({target_weight} кг)")
            else:
                verb = "сбросить" if remaining > 0 else "набрать"
                lines.append(
                    f"🎯 Цель: {target_weight} кг — осталось {verb} {abs(remaining):.1f} кг"
                )
    elif category == "pressure":
        values = [(timezone.localtime(e.created_at), e.value, e.value_secondary) for e in entries if e.value is not None]
        for dt, top, bottom in values:
            lines.append(f"  {dt.strftime('%d.%m %H:%M')} — {int(top)}/{int(bottom)}")
    else:
        by_date = {}
        for e in entries:
            d = timezone.localtime(e.created_at).strftime("%d.%m.%Y")
            by_date.setdefault(d, []).append(e)
        for d, items in by_date.items():
            lines.append(f"\n📅 {d}")
            for e in items:
                icon = CATEGORY_ICONS.get(e.category, "📝") if category == "all" else ""
                time_str = timezone.localtime(e.created_at).strftime("%H:%M")
                prefix = f"{icon} " if icon else ""
                lines.append(f"  {time_str} — {prefix}{e.text}")

    text = "\n".join(lines)
    if len(text) > 4000:
        text = text[-4000:]

    await callback.message.edit_text(text, reply_markup=calendar_categories_keyboard())
    await callback.answer()

    if category != "all":
        await callback.message.answer("📈 Показать график изменений?", reply_markup=chart_period_keyboard(category))


PERIOD_LABELS = {7: "неделю", 30: "месяц", 365: "год"}


@router.callback_query(F.data.startswith("chart:"))
async def handle_chart(callback: CallbackQuery):
    _, category, days_str = callback.data.split(":")
    days = int(days_str)

    user = await get_or_create_user(callback.from_user)
    await callback.answer("Строю график...")

    entries = await get_category_entries(user, category, days=days)
    if not entries:
        await callback.message.answer("Нет данных за этот период для графика.")
        return

    label = CATEGORY_LABELS.get(category, category)
    period_label = PERIOD_LABELS.get(days, f"{days} дн.")

    path = None
    if category in ("weight", "mood"):
        series = [(timezone.localtime(e.created_at).date(), e.value) for e in entries if e.value is not None]
        if len(series) < 2:
            await callback.message.answer("Недостаточно данных для графика — нужно хотя бы 2 записи с числом.")
            return
        ylabel = "кг" if category == "weight" else "баллы"
        path = await sync_to_async(build_line_chart)(series, f"{label} — {period_label}", ylabel)
    elif category == "pressure":
        series = [
            (timezone.localtime(e.created_at).date(), e.value, e.value_secondary)
            for e in entries if e.value is not None and e.value_secondary is not None
        ]
        if len(series) < 2:
            await callback.message.answer("Недостаточно данных для графика — нужно хотя бы 2 записи с давлением.")
            return
        path = await sync_to_async(build_pressure_chart)(series, f"{label} — {period_label}")
    else:
        counts = {}
        for e in entries:
            d = timezone.localtime(e.created_at).date()
            counts[d] = counts.get(d, 0) + 1
        if len(counts) < 2:
            await callback.message.answer("Недостаточно данных для графика — нужно хотя бы 2 разных дня с записями.")
            return
        path = await sync_to_async(build_frequency_chart)(counts, f"{label} — регулярность за {period_label}")

    await callback.message.answer_photo(FSInputFile(path))
    os.remove(path)


# ---------- настройка регулярного приёма лекарств (диалог) ----------

def _format_medication_proposal(data: dict) -> str:
    name = data.get("name") or "не распознано"
    dosage = data.get("dosage") or "не указана"
    times = data.get("times") or []
    times_str = ", ".join(times) if times else "не распознано"

    return (
        "💊 Я понял так:\n\n"
        f"Препарат: {name}\n"
        f"Дозировка: {dosage}\n"
        f"Время: {times_str}\n"
        "Повтор: каждый день\n"
        "Напоминание: до подтверждения\n\n"
        "Сохранить этот план?"
    )


async def _show_medication_proposal(
    message: Message,
    state: FSMContext,
    proposal: dict,
):
    await state.update_data(
        med_name=proposal.get("name"),
        med_dosage=proposal.get("dosage"),
        med_times=proposal.get("times", []),
        med_raw_text=proposal.get("raw_text", ""),
    )

    await state.set_state(MedSetup.waiting_for_confirmation)

    await message.answer(
        _format_medication_proposal(proposal),
        reply_markup=medication_confirmation_keyboard(),
    )


@router.callback_query(F.data == "medsetup:start")
async def medsetup_start(
    callback: CallbackQuery,
    state: FSMContext,
):
    await state.clear()
    await state.set_state(MedSetup.waiting_for_name)

    await callback.message.answer(
        "Скажи или напиши лекарство, дозировку и время одной фразой.\n\n"
        "Например:\n"
        "«Магний 200 мг каждый день в 21:30»\n"
        "«Омега 3 одна капсула в 9 и в 21»\n\n"
        "Если удобнее, можно сначала назвать только препарат и дозировку — "
        "тогда я отдельно спрошу время.\n\n"
        "/cancel — выйти без сохранения."
    )

    await callback.answer()


async def _get_text_from_message(
    message: Message,
    bot,
) -> str | None:
    """
    Достаёт текст из сообщения:
    обычный текст или расшифрованное голосовое сообщение.
    """

    if message.text:
        return message.text.strip()

    if message.voice:
        file = await bot.get_file(message.voice.file_id)

        with tempfile.NamedTemporaryFile(
            suffix=".ogg",
            delete=False,
        ) as tmp:
            await bot.download_file(
                file.file_path,
                destination=tmp.name,
            )
            tmp_path = tmp.name

        try:
            text = transcribe_audio(tmp_path)
        finally:
            os.remove(tmp_path)

        return text.strip()

    return None


@router.message(MedSetup.waiting_for_name)
async def medsetup_got_name(
    message: Message,
    state: FSMContext,
    bot,
):
    text = await _get_text_from_message(message, bot)

    if not text:
        await message.answer(
            "Не понял. Напиши или надиктуй "
            "название лекарства, дозировку и время."
        )
        return

    proposal = parse_medication_command(text)

    # Пользователь сразу сказал всю команду:
    # название + дозировка + время.
    if proposal["valid"]:
        await _show_medication_proposal(
            message=message,
            state=state,
            proposal=proposal,
        )
        return

    # Если времени нет, сохраняем разобранное название/дозировку
    # только во временном FSM-состоянии. В БД пока ничего не пишем.
    await state.update_data(
        med_name=proposal.get("name") or text.strip(),
        med_dosage=proposal.get("dosage"),
        med_raw_text=text.strip(),
    )

    await state.set_state(MedSetup.waiting_for_time)

    await message.answer(
        "Название запомнил. Теперь скажи или напиши время приёма.\n"
        "Если приёмов несколько — перечисли их, например: "
        "«в 9 и в 21» или «09:00, 21:00».\n\n"
        "/cancel — выйти без сохранения."
    )


@router.message(MedSetup.waiting_for_time)
async def medsetup_got_time(
    message: Message,
    state: FSMContext,
    bot,
):
    text = await _get_text_from_message(message, bot)

    if not text:
        await message.answer(
            "Не понял время. Напиши или надиктуй, "
            "например: 09:00, 21:00"
        )
        return

    valid_times = parse_multiple_times(text)

    # Новый medication parser также умеет словесное время:
    # «в десять», «в девять вечера» и т.д.
    if not valid_times:
        parsed_time = parse_medication_command(
            f"Лекарство {text}"
        )

        valid_times = parsed_time.get("times", [])

    if not valid_times:
        await message.answer(
            "Не распознал время. Пример: "
            "«09:00, 21:00», «в 9 и в 21» "
            "или «в десять вечера».\n"
            "Попробуй ещё раз, либо набери /cancel."
        )
        return

    data = await state.get_data()

    proposal = {
        "raw_text": data.get("med_raw_text", ""),
        "name": data.get("med_name") or "Лекарство",
        "dosage": data.get("med_dosage"),
        "times": valid_times,
        "valid": True,
    }

    await _show_medication_proposal(
        message=message,
        state=state,
        proposal=proposal,
    )


@sync_to_async
def _create_medications_from_proposal(
    user: TelegramUser,
    *,
    name: str,
    dosage: str | None,
    times: list[str],
):
    """
    Создаёт Medication только после явного подтверждения пользователя.

    Для каждого времени создаётся отдельная Medication,
    после чего синхронизируется PlanItem/DailyTask.
    """

    from diary.services import sync_medication_plan

    created = []

    with transaction.atomic():
        for time_str in times:
            hh, mm = map(int, time_str.split(":"))

            med = Medication.objects.create(
                user=user,
                name=name,
                dosage=dosage or "",
                time=datetime.strptime(
                    f"{hh:02d}:{mm:02d}",
                    "%H:%M",
                ).time(),
            )

            sync_medication_plan(med)
            created.append(med)

    return created


@router.callback_query(
    MedSetup.waiting_for_confirmation,
    F.data == "medproposal:save",
)
async def handle_medication_proposal_save(
    callback: CallbackQuery,
    state: FSMContext,
):
    data = await state.get_data()

    name = data.get("med_name")
    dosage = data.get("med_dosage")
    times = data.get("med_times") or []

    if not name or not times:
        await callback.answer(
            "Данные предложения потеряны. Создадим заново.",
            show_alert=True,
        )

        await state.clear()
        return

    user = await get_or_create_user(callback.from_user)

    try:
        await _create_medications_from_proposal(
            user,
            name=name,
            dosage=dosage,
            times=times,
        )

    except Exception as e:
        await callback.answer(
            "Не получилось сохранить расписание.",
            show_alert=True,
        )

        await callback.message.answer(
            f"⚠️ Ошибка при сохранении: {e}"
        )

        return

    await state.clear()
    await callback.answer("Сохранено ✅")

    try:
        await callback.message.edit_reply_markup(
            reply_markup=None
        )
    except Exception:
        pass

    times_str = ", ".join(times)

    dosage_text = (
        f" — {dosage}"
        if dosage
        else ""
    )

    await callback.message.answer(
        f"✅ План сохранён.\n\n"
        f"💊 {name}{dosage_text}\n"
        f"⏰ {times_str}\n"
        f"🔁 Каждый день\n"
        f"🔔 Напоминать до подтверждения.\n\n"
        f"Посмотреть активные лекарства — /meds",
        reply_markup=main_keyboard(),
    )


@router.callback_query(
    MedSetup.waiting_for_confirmation,
    F.data == "medproposal:edit",
)
async def handle_medication_proposal_edit(
    callback: CallbackQuery,
    state: FSMContext,
):
    await state.clear()
    await state.set_state(MedSetup.waiting_for_name)

    await callback.answer()

    try:
        await callback.message.edit_reply_markup(
            reply_markup=None
        )
    except Exception:
        pass

    await callback.message.answer(
        "✏️ Хорошо. Скажи или напиши план заново "
        "одной фразой.\n\n"
        "Например: "
        "«Магний 200 мг каждый день в 22:00»."
    )


@router.callback_query(
    MedSetup.waiting_for_confirmation,
    F.data == "medproposal:cancel",
)
async def handle_medication_proposal_cancel(
    callback: CallbackQuery,
    state: FSMContext,
):
    await state.clear()

    await callback.answer("Отменено")

    try:
        await callback.message.edit_reply_markup(
            reply_markup=None
        )
    except Exception:
        pass

    await callback.message.answer(
        "❌ План не сохранён.",
        reply_markup=main_keyboard(),
    )


@router.callback_query(F.data.startswith("medsnooze:"))
async def handle_med_snooze(callback: CallbackQuery):
    from datetime import date

    from diary.models import DailyTask, Medication
    from diary.services import snooze_medication_task

    try:
        _, med_id, date_str = callback.data.split(":")
        medication_id = int(med_id)
        target_date = date.fromisoformat(date_str)
    except (ValueError, AttributeError):
        await callback.answer(
            "Некорректные данные",
            show_alert=True,
        )
        return

    user = await get_or_create_user(callback.from_user)

    try:
        task = await sync_to_async(
            snooze_medication_task,
            thread_sensitive=True,
        )(
            user=user,
            medication_id=medication_id,
            target_date=target_date,
            minutes=10,
        )
    except Medication.DoesNotExist:
        await callback.answer(
            "Это лекарство не найдено.",
            show_alert=True,
        )
        return
    except DailyTask.DoesNotExist:
        await callback.answer(
            "Не удалось найти задачу приёма.",
            show_alert=True,
        )
        return

    if task.status in ("completed", "skipped", "cancelled"):
        await callback.answer(
            "Эта задача уже закрыта.",
            show_alert=True,
        )
        return

    await callback.answer("⏰ Отложено на 10 минут")

    try:
        await callback.message.answer(
            "⏰ Хорошо. Напомню ещё раз через 10 минут."
        )
    except Exception:
        pass


@router.callback_query(F.data.startswith("medtaken:"))
async def handle_med_taken(callback: CallbackQuery):
    from datetime import date

    from diary.models import DailyTask, Medication
    from diary.services import mark_medication_taken

    try:
        _, med_id, date_str = callback.data.split(":")
        medication_id = int(med_id)
        target_date = date.fromisoformat(date_str)
    except (ValueError, AttributeError):
        await callback.answer("Некорректные данные", show_alert=True)
        return

    user = await get_or_create_user(callback.from_user)

    try:
        reminder_log, task = await sync_to_async(
            mark_medication_taken,
            thread_sensitive=True,
        )(
            user=user,
            medication_id=medication_id,
            target_date=target_date,
        )
    except Medication.DoesNotExist:
        await callback.answer(
            "Это лекарство не найдено.",
            show_alert=True,
        )
        return
    except DailyTask.DoesNotExist:
        await callback.answer(
            "Не удалось найти задачу приёма.",
            show_alert=True,
        )
        return

    await callback.answer("Отмечено ✅")

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer(
            "✅ Приём отмечен, задача на сегодня выполнена."
        )
    except Exception:
        pass

# ---------- голос, текст, фото — обычные записи ----------

@router.message(F.voice)
async def handle_voice(
    message: Message,
    bot,
    state: FSMContext,
):
    user = await get_or_create_user(message.from_user)
    await message.answer("🎙 Записываю...")

    file = await bot.get_file(message.voice.file_id)
    with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp:
        await bot.download_file(file.file_path, destination=tmp.name)
        tmp_path = tmp.name

    try:
        text = transcribe_audio(tmp_path)
    except Exception as e:
        await message.answer(f"⚠️ Не удалось расшифровать голос: {e}")
        os.remove(tmp_path)
        return
    os.remove(tmp_path)

    await _save_and_reply(
        message,
        user,
        text,
        source="voice",
        state=state,
    )


@router.message(F.text)
async def handle_text(
    message: Message,
    state: FSMContext,
):
    user = await get_or_create_user(message.from_user)

    await _save_and_reply(
        message,
        user,
        message.text,
        source="text",
        state=state,
    )


async def _save_and_reply(
    message: Message,
    user: TelegramUser,
    text: str,
    source: str,
    state: FSMContext,
):
    category = user.active_category or "other"
    value, value_secondary = None, None

    # Раздел задаёт контекст.
    # Только когда выбран раздел «Медицина»,
    # пробуем воспринимать фразу как регулярный план.
    if category == "medicine":
        proposal = parse_medication_command(text)

        if proposal["valid"]:
            await _show_medication_proposal(
                message=message,
                state=state,
                proposal=proposal,
            )
            return

    # Секретарь сам понимает явную фразу о давлении,
    # даже если пользователь заранее не открывал раздел "Давление".
    systolic, diastolic = extract_pressure(text)

    pressure_intent = (
        systolic is not None
        and (
            "давлен" in text.lower()
            or category == "pressure"
        )
    )

    if pressure_intent:
        pulse = extract_pulse(text)

        entry, task = await save_pressure_and_complete_task(
            user=user,
            text=text,
            source=source,
            systolic=systolic,
            diastolic=diastolic,
            pulse=pulse,
        )

        reply = f"✅ Давление записано: {int(systolic)}/{int(diastolic)}"

        if pulse is not None:
            reply += f", пульс {pulse}"

        if task:
            reply += "\n✅ Задача на сегодня выполнена."

        await message.answer(reply)
        return

    if category == "weight":
        value = extract_weight(text)

    elif category == "pressure":
        value, value_secondary = extract_pressure(text)

    await save_entry(
        user,
        text,
        source=source,
        category=category,
        value=value,
        value_secondary=value_secondary,
    )

    label = CATEGORY_LABELS.get(category, "Другое")
    reply = f"✅ Записал в «{label}»: {text}"

    if category == "weight" and value is None:
        reply += "\n⚠️ Не смог распознать число веса — на календаре записи без графика."

    elif category == "pressure" and value is None:
        reply += "\n⚠️ Не смог распознать давление (жду формат вроде «120 на 80»)."

    await message.answer(reply)

@router.message(F.photo)
async def handle_photo(message: Message, bot):
    """Фото блюда → сохраняется в раздел «Питание», опционально с оценкой калорий."""
    user = await get_or_create_user(message.from_user)
    await message.answer("📸 Смотрю на фото...")

    photo = message.photo[-1]
    file = await bot.get_file(photo.file_id)
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
        await bot.download_file(file.file_path, destination=tmp.name)
        tmp_path = tmp.name

    try:
        result = estimate_calories(tmp_path)
    except Exception as e:
        # оценка калорий — необязательная функция, просто сохраняем фото-заметку
        os.remove(tmp_path)
        await save_entry(user, "Фото блюда (без оценки калорий)", source="photo", category="nutrition")
        await message.answer("✅ Записал фото в «Питание» (оценка калорий недоступна).")
        return
    os.remove(tmp_path)

    dish = result.get("dish", "блюдо")
    calories = result.get("calories")
    weight = result.get("weight_g")
    protein = result.get("protein_g")
    fat = result.get("fat_g")
    carbs = result.get("carbs_g")
    comment = result.get("comment", "")

    summary_text = f"{dish} (~{weight} г) — примерно {calories} ккал, Б/Ж/У: {protein}/{fat}/{carbs} г"

    await save_entry(
        user, text=f"Фото еды: {summary_text}. {comment}", source="photo", category="nutrition",
        calories=calories if isinstance(calories, (int, float)) else None,
    )

    today_total = await get_today_calories(user)
    reply = f"🍽 {summary_text}\n💬 {comment}\n\n📊 Итого за сегодня по фото: ~{today_total} ккал"

    profile = await get_unified_profile(user)
    profile_complete = all([
        profile["sex"],
        profile["height_cm"],
        profile["age"],
        profile["goal"],
    ])

    if profile_complete:
        weight_now = await get_latest_weight(user)
        if weight_now:
            targets = calculate_targets(
                profile["sex"],
                weight_now,
                profile["height_cm"],
                profile["age"],
                profile["goal"],
            )
            remaining = targets["target"] - today_total
            if remaining >= 0:
                reply += f"\nИз нормы {targets['target']} ккал — осталось ~{remaining} ккал"
            else:
                reply += f"\nНорма {targets['target']} ккал превышена на ~{abs(remaining)} ккал"

    await message.answer(reply)


# ---------- глобальная обработка ошибок ----------

@router.error(ExceptionTypeFilter(TelegramForbiddenError))
async def handle_forbidden_error(event: ErrorEvent):
    """Пользователь заблокировал бота (или удалил чат) — это нормальная штатная
    ситуация, а не баг. Помечаем в базе, чтобы планировщик больше не пытался
    слать ему напоминания, и не шумим полным traceback'ом в логах."""
    update = event.update
    tg_id = None
    if update.message:
        tg_id = update.message.from_user.id
    elif update.callback_query:
        tg_id = update.callback_query.from_user.id

    if tg_id:
        await mark_user_blocked(tg_id)
        print(f"Пользователь {tg_id} заблокировал бота — отмечено в базе, пропускаю.")
    else:
        print("Получен TelegramForbiddenError без определённого пользователя — пропускаю.")

    return True
