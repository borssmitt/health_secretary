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

    Старый Medication пока остаётся источником расписания.
    PlanItem нужен Daily Engine для формирования задач на день.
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

    config = {
        "medication_id": medication.id,
    }

    if medication.dosage:
        config["dosage"] = medication.dosage

    if plan_item is None:
        return PlanItem.objects.create(
            user=medication.user,
            kind="medication",
            title=title,
            time=medication.time,
            weekdays=[],
            active=medication.active,
            reminder_mode="none",
            config=config,
        )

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
    - при деактивации отменяет сегодняшнюю незавершённую задачу.
    """

    plan_item = ensure_medication_plan_item(medication)
    today = timezone.localdate()

    if not medication.active:
        DailyTask.objects.filter(
            user=medication.user,
            plan_item=plan_item,
            date=today,
            status__in=["planned", "due", "overdue"],
        ).update(status="cancelled")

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

    if task and task.status not in ("completed", "skipped", "cancelled"):
        planned_at = timezone.make_aware(
            datetime.combine(today, medication.time),
            timezone.get_current_timezone(),
        )

        changed_fields = []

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
