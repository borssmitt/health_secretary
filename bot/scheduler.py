"""
Каждую минуту проверяет:
1) не пора ли напомнить о приёме лекарства;
2) не пора ли повторить напоминание согласно Daily Engine;
3) не пора ли отправить вечерний чек-ин.

Лекарственные напоминания теперь управляются через:
PlanItem.reminder_mode
PlanItem.reminder_interval_minutes
PlanItem.reminder_max_count
DailyTask.reminder_count
DailyTask.last_reminded_at
"""

from datetime import timedelta

from aiogram.exceptions import TelegramForbiddenError
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from asgiref.sync import sync_to_async
from django.db import transaction
from django.utils import timezone

from diary.models import (
    CheckinLog,
    DailyTask,
    Entry,
    Medication,
    ReminderLog,
    TelegramUser,
)
from diary.services import sync_medication_plan

from .keyboards import med_taken_keyboard



@sync_to_async
def mark_user_blocked(telegram_id: int):
    TelegramUser.objects.filter(
        telegram_id=telegram_id,
    ).update(
        is_blocked=True,
    )


# Разделы, которые вечерний чек-ин проверяет на заполненность
CORE_CATEGORIES = [
    ("weight", "⚖️ Вес"),
    ("pressure", "❤️ Давление"),
    ("mood", "😊 Настроение"),
    ("exercise", "🏃 Занятия"),
    ("nutrition", "🍽 Питание"),
    ("medicine", "💊 Медицина"),
]


def _local_now():
    """
    Текущее время в часовом поясе приложения.

    Сервер и контейнер могут работать в UTC, поэтому всё,
    что связано с "сегодня" и временем пользователя,
    берём через Django timezone.
    """

    return timezone.localtime(timezone.now())


def _medication_task_should_remind(task, now):
    """
    Решает, нужно ли сейчас отправить напоминание DailyTask.

    none:
        не отправляем;

    once:
        отправляем только один раз;

    repeat:
        повторяем через заданный интервал,
        пока не достигнут reminder_max_count;

    until_done:
        повторяем до подтверждения "Принял",
        но reminder_max_count остаётся защитным ограничителем.
    """

    plan_item = task.plan_item

    if plan_item is None:
        return False

    if not plan_item.active:
        return False

    if plan_item.reminder_mode == "none":
        return False

    if task.status in ("completed", "skipped", "cancelled"):
        return False

    if now < task.planned_at:
        return False

    result_data = task.result_data or {}
    snoozed_until_raw = result_data.get("snoozed_until")

    if snoozed_until_raw:
        try:
            snoozed_until = timezone.datetime.fromisoformat(
                snoozed_until_raw
            )
            if timezone.is_naive(snoozed_until):
                snoozed_until = timezone.make_aware(
                    snoozed_until,
                    timezone.get_current_timezone(),
                )

            if now < snoozed_until:
                return False
        except (TypeError, ValueError):
            pass

    reminder_count = task.reminder_count or 0

    if plan_item.reminder_mode == "once":
        return reminder_count == 0

    if plan_item.reminder_mode not in ("repeat", "until_done"):
        return False

    max_count = max(plan_item.reminder_max_count or 1, 1)

    if reminder_count >= max_count:
        return False

    # Первое напоминание отправляется сразу,
    # когда наступило planned_at.
    if reminder_count == 0:
        return True

    if task.last_reminded_at is None:
        return True

    interval_minutes = max(
        plan_item.reminder_interval_minutes or 1,
        1,
    )

    next_reminder_at = (
        task.last_reminded_at
        + timedelta(minutes=interval_minutes)
    )

    return now >= next_reminder_at


@sync_to_async
def get_due_medication_reminders():
    """
    Синхронизирует активные Medication с Daily Engine
    и возвращает только те DailyTask, которым сейчас
    действительно нужно отправить напоминание.
    """

    local_now = _local_now()
    today = local_now.date()
    now = timezone.now()

    medications = list(
        Medication.objects
        .filter(
            active=True,
            user__is_blocked=False,
        )
        .select_related("user")
        .order_by("id")
    )

    # Это также гарантирует, что старые лекарства,
    # созданные до Daily Engine, получат PlanItem и DailyTask.
    for medication in medications:
        sync_medication_plan(medication)

    medication_map = {
        medication.id: medication
        for medication in medications
    }

    tasks = (
        DailyTask.objects
        .filter(
            date=today,
            kind="medication",
            plan_item__isnull=False,
            plan_item__active=True,
            user__is_blocked=False,
        )
        .exclude(
            status__in=[
                "completed",
                "skipped",
                "cancelled",
            ]
        )
        .select_related(
            "user",
            "plan_item",
        )
        .order_by(
            "planned_at",
            "id",
        )
    )

    due = []

    for task in tasks:
        medication_id = (
            task.plan_item.config or {}
        ).get("medication_id")

        if medication_id is None:
            continue

        medication = medication_map.get(medication_id)

        if medication is None:
            continue

        if not _medication_task_should_remind(task, now):
            continue

        due.append(
            {
                "task_id": task.id,
                "medication_id": medication.id,
                "telegram_id": task.user.telegram_id,
                "name": medication.name,
                "dosage": medication.dosage or "",
                "date": today.isoformat(),
                "reminder_count": task.reminder_count or 0,
            }
        )

    return due


@sync_to_async
@transaction.atomic
def mark_medication_reminder_sent(
    task_id: int,
    medication_id: int,
    reminder_date,
):
    """
    После успешной отправки:
    - увеличивает счётчик напоминаний DailyTask;
    - сохраняет время последнего напоминания;
    - оставляет ReminderLog для совместимости и истории.
    """

    task = (
        DailyTask.objects
        .select_for_update()
        .get(id=task_id)
    )

    if task.status in ("completed", "skipped", "cancelled"):
        return False

    task.reminder_count += 1
    task.last_reminded_at = timezone.now()

    task.save(
        update_fields=[
            "reminder_count",
            "last_reminded_at",
            "updated_at",
        ]
    )

    ReminderLog.objects.update_or_create(
        medication_id=medication_id,
        date=reminder_date,
        defaults={
            "sent": True,
        },
    )

    return True


async def check_and_send_reminders(bot):
    due = await get_due_medication_reminders()

    for item in due:
        try:
            if item["reminder_count"] == 0:
                text = (
                    f"⏰ Напоминание: "
                    f"пора принять «{item['name']}»"
                )
            else:
                text = (
                    f"⏰ Повторное напоминание: "
                    f"пора принять «{item['name']}»"
                )

            if item["dosage"]:
                text += f" ({item['dosage']})"

            await bot.send_message(
                item["telegram_id"],
                text,
                reply_markup=med_taken_keyboard(
                    item["medication_id"],
                    item["date"],
                ),
            )

            await mark_medication_reminder_sent(
                item["task_id"],
                item["medication_id"],
                item["date"],
            )

        except TelegramForbiddenError:
            await mark_user_blocked(
                item["telegram_id"]
            )

            print(
                f"Пользователь {item['telegram_id']} "
                f"заблокировал бота — "
                f"отмечено, пропускаю дальнейшие напоминания."
            )

        except Exception as e:
            print(
                "Не удалось отправить напоминание "
                f"task_id={item['task_id']}, "
                f"med_id={item['medication_id']}, "
                f"name={item['name']!r}: {e}"
            )


def start_scheduler(bot):
    scheduler = AsyncIOScheduler()

    scheduler.add_job(
        check_and_send_reminders,
        "interval",
        minutes=1,
        args=[bot],
    )

    scheduler.add_job(
        check_and_send_checkins,
        "interval",
        minutes=1,
        args=[bot],
    )

    scheduler.start()

    return scheduler


# ---------- вечерний чек-ин ----------


@sync_to_async
def get_due_checkin_users():
    now = _local_now()
    current_time = now.time().replace(
        second=0,
        microsecond=0,
    )
    today = now.date()

    due = []

    for user in TelegramUser.objects.filter(
        checkin_enabled=True,
        is_blocked=False,
    ):
        if (
            user.checkin_time.hour == current_time.hour
            and user.checkin_time.minute == current_time.minute
        ):
            already = CheckinLog.objects.filter(
                user=user,
                date=today,
            ).exists()

            if not already:
                due.append(user)

    return due


@sync_to_async
def get_missing_categories_today(user):
    today = _local_now().date()

    logged = set(
        Entry.objects
        .filter(
            user=user,
            created_at__date=today,
        )
        .values_list(
            "category",
            flat=True,
        )
    )

    return [
        label
        for code, label in CORE_CATEGORIES
        if code not in logged
    ]


@sync_to_async
def mark_checkin_sent(user):
    CheckinLog.objects.get_or_create(
        user=user,
        date=_local_now().date(),
    )


async def check_and_send_checkins(bot):
    due = await get_due_checkin_users()

    for user in due:
        try:
            missing = await get_missing_categories_today(
                user
            )

            if missing:
                text = (
                    "🌙 Как прошёл день?\n\n"
                    f"Сегодня ещё не отмечено: "
                    f"{', '.join(missing)}\n\n"
                    "Если есть что записать — самое время 🙂"
                )
            else:
                text = (
                    "🌙 Отличный день! "
                    "Ты сегодня уже всё записал(а) 👏"
                )

            await bot.send_message(
                user.telegram_id,
                text,
            )

            await mark_checkin_sent(user)

        except TelegramForbiddenError:
            await mark_user_blocked(
                user.telegram_id
            )

            print(
                f"Пользователь {user.telegram_id} "
                f"заблокировал бота — "
                f"отмечено, пропускаю дальнейшие чек-ины."
            )

        except Exception as e:
            print(
                f"Не удалось отправить чек-ин "
                f"user_id={user.id}, "
                f"telegram_id={user.telegram_id}: {e}"
            )
