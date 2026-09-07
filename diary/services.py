from datetime import datetime

from django.utils import timezone

from .models import PlanItem, DailyTask, TelegramUser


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
