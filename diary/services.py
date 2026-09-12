from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from .models import (
    DailyTask,
    Medication,
    PlanItem,
    ReminderLog,
    TelegramUser,
)


MEDICATION_DEFAULT_REMINDER_MODE = "until_done"
MEDICATION_DEFAULT_REMINDER_INTERVAL_MINUTES = 10
MEDICATION_DEFAULT_REMINDER_MAX_COUNT = 6


def plan_item_matches_date(plan_item: PlanItem, target_date) -> bool:
    if not plan_item.active:
        return False

    if plan_item.start_date and target_date < plan_item.start_date:
        return False

    if plan_item.end_date and target_date > plan_item.end_date:
        return False

    # Пустой список = каждый день
    if plan_item.weekdays and target_date.weekday() not in plan_item.weekdays:
        return False

    return True


def generate_daily_tasks_for_user(
    user: TelegramUser,
    target_date=None,
):
    if target_date is None:
        target_date = timezone.localdate()

    created_tasks = []

    plan_items = PlanItem.objects.filter(
        user=user,
        active=True,
    ).order_by("time", "id")

    for plan_item in plan_items:
        if not plan_item_matches_date(plan_item, target_date):
            continue

        planned_at = timezone.make_aware(
            datetime.combine(
                target_date,
                plan_item.time,
            ),
            timezone.get_current_timezone(),
        )

        task, created = DailyTask.objects.get_or_create(
            user=user,
            plan_item=plan_item,
            date=target_date,
            defaults={
                "kind": plan_item.kind,
                "title": plan_item.title,
                "planned_at": planned_at,
                "original_planned_at": planned_at,
                "status": "planned",
            },
        )

        if created:
            created_tasks.append(task)

    return created_tasks


def get_or_generate_daily_tasks(
    user: TelegramUser,
    target_date=None,
):
    if target_date is None:
        target_date = timezone.localdate()

    generate_daily_tasks_for_user(
        user=user,
        target_date=target_date,
    )

    return DailyTask.objects.filter(
        user=user,
        date=target_date,
    ).order_by("planned_at", "id")


def get_effective_task_status(task: DailyTask, now=None) -> str:
    """
    Возвращает фактическое состояние задачи с учётом текущего времени,
    не изменяя запись в БД.
    """

    if task.status in ("completed", "skipped", "cancelled"):
        return task.status

    if now is None:
        now = timezone.now()

    if now < task.planned_at:
        return "planned"

    # Пока задача наступила, но прошло меньше 30 минут.
    if now < task.planned_at + timedelta(minutes=30):
        return "due"

    return "overdue"


def complete_daily_task(
    task: DailyTask,
    *,
    result_entry=None,
    result_data=None,
):
    """
    Отмечает задачу выполненной.
    Используется одинаково Telegram, голосом, кнопкой и будущим Mini App.
    """

    if task.status in ("skipped", "cancelled"):
        raise ValueError(
            f"Нельзя выполнить задачу со статусом {task.status}"
        )

    if task.status == "completed":
        return task

    task.status = "completed"
    task.completed_at = timezone.now()

    update_fields = [
        "status",
        "completed_at",
        "updated_at",
    ]

    if result_entry is not None:
        task.result_entry = result_entry
        update_fields.append("result_entry")

    if result_data is not None:
        task.result_data = result_data
        update_fields.append("result_data")

    task.save(update_fields=update_fields)

    return task


def skip_daily_task(task: DailyTask):
    """Отмечает задачу пропущенной."""

    if task.status == "completed":
        raise ValueError("Выполненную задачу нельзя пропустить")

    if task.status == "cancelled":
        raise ValueError("Отменённую задачу нельзя пропустить")

    if task.status == "skipped":
        return task

    task.status = "skipped"
    task.skipped_at = timezone.now()

    task.save(
        update_fields=[
            "status",
            "skipped_at",
            "updated_at",
        ]
    )

    return task


def ensure_medication_plan_item(medication: Medication) -> PlanItem:
    """
    Возвращает PlanItem, связанный с Medication.

    Medication пока остаётся источником расписания лекарства.
    PlanItem используется Daily Engine для формирования задач
    и управления политикой напоминаний.

    Старые medication PlanItem, созданные до появления новой политики
    напоминаний, обновляются один раз до безопасных значений по умолчанию.
    После этого выбранные пользователем настройки не перезаписываются.
    """

    plan_item = (
        PlanItem.objects
        .filter(
            user=medication.user,
            kind="medication",
            config__medication_id=medication.id,
        )
        .order_by("id")
        .first()
    )

    title = f"💊 {medication.name}"

    if plan_item is None:
        config = {
            "medication_id": medication.id,
            "reminder_defaults_initialized": True,
        }

        if medication.dosage:
            config["dosage"] = medication.dosage

        return PlanItem.objects.create(
            user=medication.user,
            kind="medication",
            title=title,
            time=medication.time,
            weekdays=[],
            active=medication.active,
            reminder_mode=MEDICATION_DEFAULT_REMINDER_MODE,
            reminder_interval_minutes=MEDICATION_DEFAULT_REMINDER_INTERVAL_MINUTES,
            reminder_max_count=MEDICATION_DEFAULT_REMINDER_MAX_COUNT,
            config=config,
        )

    old_config = dict(plan_item.config or {})
    reminder_defaults_initialized = bool(
        old_config.get("reminder_defaults_initialized")
    )

    config = dict(old_config)
    config["medication_id"] = medication.id
    config["reminder_defaults_initialized"] = True

    if medication.dosage:
        config["dosage"] = medication.dosage
    else:
        config.pop("dosage", None)

    changed_fields = []

    if plan_item.title != title:
        plan_item.title = title
        changed_fields.append("title")

    if plan_item.time != medication.time:
        plan_item.time = medication.time
        changed_fields.append("time")

    if plan_item.active != medication.active:
        plan_item.active = medication.active
        changed_fields.append("active")

    if not reminder_defaults_initialized:
        if plan_item.reminder_mode != MEDICATION_DEFAULT_REMINDER_MODE:
            plan_item.reminder_mode = MEDICATION_DEFAULT_REMINDER_MODE
            changed_fields.append("reminder_mode")

        if (
            plan_item.reminder_interval_minutes
            != MEDICATION_DEFAULT_REMINDER_INTERVAL_MINUTES
        ):
            plan_item.reminder_interval_minutes = (
                MEDICATION_DEFAULT_REMINDER_INTERVAL_MINUTES
            )
            changed_fields.append("reminder_interval_minutes")

        if (
            plan_item.reminder_max_count
            != MEDICATION_DEFAULT_REMINDER_MAX_COUNT
        ):
            plan_item.reminder_max_count = (
                MEDICATION_DEFAULT_REMINDER_MAX_COUNT
            )
            changed_fields.append("reminder_max_count")

    if plan_item.config != config:
        plan_item.config = config
        changed_fields.append("config")

    if changed_fields:
        changed_fields.append("updated_at")
        plan_item.save(update_fields=changed_fields)

    return plan_item


@transaction.atomic
def sync_medication_plan(medication: Medication) -> PlanItem:
    """
    Синхронизирует Medication с Daily Engine.

    При создании или изменении лекарства:
    - создаёт или обновляет PlanItem;
    - создаёт DailyTask на сегодня;
    - обновляет сегодняшнюю незавершённую задачу;
    - не отправляет задним числом напоминание за уже прошедшее
      сегодня время при новом или изменённом расписании;
    - при деактивации отменяет сегодняшнюю незавершённую задачу;
    - при повторной активации восстанавливает задачу, если она была
      отменена именно из-за деактивации лекарства.
    """

    existing_plan_item = (
        PlanItem.objects
        .filter(
            user=medication.user,
            kind="medication",
            config__medication_id=medication.id,
        )
        .order_by("id")
        .first()
    )

    plan_was_new = existing_plan_item is None
    previous_time = (
        existing_plan_item.time
        if existing_plan_item is not None
        else None
    )

    plan_item = ensure_medication_plan_item(medication)
    today = timezone.localdate()

    if not medication.active:
        task = DailyTask.objects.filter(
            user=medication.user,
            plan_item=plan_item,
            date=today,
        ).first()

        if task and task.status not in ("completed", "skipped", "cancelled"):
            result_data = dict(task.result_data or {})
            result_data["cancel_reason"] = "medication_inactive"

            task.status = "cancelled"
            task.result_data = result_data
            task.save(
                update_fields=[
                    "status",
                    "result_data",
                    "updated_at",
                ]
            )

        return plan_item

    generate_daily_tasks_for_user(
        user=medication.user,
        target_date=today,
    )

    task = DailyTask.objects.filter(
        user=medication.user,
        plan_item=plan_item,
        date=today,
    ).first()

    if task is None:
        return plan_item

    planned_at = timezone.make_aware(
        datetime.combine(today, medication.time),
        timezone.get_current_timezone(),
    )

    schedule_changed = (
        plan_was_new
        or previous_time != medication.time
    )

    if (
        schedule_changed
        and planned_at < timezone.now()
        and task.status not in ("completed", "skipped", "cancelled")
    ):
        result_data = dict(task.result_data or {})
        result_data["skip_reason"] = "schedule_created_after_planned_time"

        task.status = "skipped"
        task.skipped_at = timezone.now()
        task.result_data = result_data

        task.save(
            update_fields=[
                "status",
                "skipped_at",
                "result_data",
                "updated_at",
            ]
        )

        return plan_item

    changed_fields = []

    if (
        task.status == "cancelled"
        and (task.result_data or {}).get("cancel_reason")
        == "medication_inactive"
    ):
        result_data = dict(task.result_data or {})
        result_data.pop("cancel_reason", None)

        task.status = "planned"
        task.result_data = result_data
        changed_fields.extend(
            [
                "status",
                "result_data",
            ]
        )

    if task.status not in ("completed", "skipped", "cancelled"):
        if task.title != plan_item.title:
            task.title = plan_item.title
            changed_fields.append("title")

        if task.kind != "medication":
            task.kind = "medication"
            changed_fields.append("kind")

        if task.planned_at != planned_at:
            task.planned_at = planned_at
            changed_fields.append("planned_at")

    if changed_fields:
        changed_fields.append("updated_at")
        task.save(update_fields=changed_fields)

    return plan_item


@transaction.atomic
def snooze_medication_task(
    *,
    user: TelegramUser,
    medication_id: int,
    target_date,
    minutes: int = 10,
):
    """
    Откладывает следующее напоминание о лекарстве.
    Сама задача остаётся невыполненной.
    """
    medication = Medication.objects.get(
        id=medication_id,
        user=user,
    )

    plan_item = ensure_medication_plan_item(medication)

    generate_daily_tasks_for_user(
        user=user,
        target_date=target_date,
    )

    task = (
        DailyTask.objects
        .select_for_update()
        .get(
            user=user,
            plan_item=plan_item,
            date=target_date,
        )
    )

    if task.status in ("completed", "skipped", "cancelled"):
        return task

    snoozed_until = timezone.now() + timedelta(minutes=minutes)

    result_data = dict(task.result_data or {})
    result_data["snoozed_until"] = snoozed_until.isoformat()
    result_data["snooze_minutes"] = minutes

    task.result_data = result_data
    task.save(
        update_fields=[
            "result_data",
            "updated_at",
        ]
    )

    return task


@transaction.atomic
def mark_medication_taken(
    *,
    user: TelegramUser,
    medication_id: int,
    target_date,
):
    """
    Фиксирует реальный приём лекарства одновременно
    в старой системе ReminderLog и в Daily Engine.
    """

    medication = (
        Medication.objects
        .select_for_update()
        .get(
            id=medication_id,
            user=user,
        )
    )

    plan_item = ensure_medication_plan_item(medication)

    generate_daily_tasks_for_user(
        user=user,
        target_date=target_date,
    )

    task = (
        DailyTask.objects
        .select_for_update()
        .get(
            user=user,
            plan_item=plan_item,
            date=target_date,
        )
    )

    taken_at = timezone.now()

    reminder_log, _ = ReminderLog.objects.get_or_create(
        medication=medication,
        date=target_date,
    )

    # Повторное нажатие "Принял" ничего не меняет.
    # Сохраняем первоначальное фактическое время приёма.
    if reminder_log.taken and task.status == "completed":
        return reminder_log, task

    reminder_log.taken = True
    reminder_log.taken_at = taken_at
    reminder_log.save(
        update_fields=[
            "taken",
            "taken_at",
        ]
    )

    complete_daily_task(
        task,
        result_data={
            "medication_id": medication.id,
            "medication_name": medication.name,
            "dosage": medication.dosage or "",
            "taken_at": taken_at.isoformat(),
        },
    )

    return reminder_log, task
