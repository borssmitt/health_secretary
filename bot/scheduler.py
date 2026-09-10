"""
Каждую минуту проверяет:
1) не пора ли напомнить о приёме лекарства (звук + текст + кнопка «Принял»);
2) не пора ли отправить вечерний чек-ин пользователям, у кого он включён.
"""
from pathlib import Path

from aiogram.types import FSInputFile
from aiogram.exceptions import TelegramForbiddenError
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from asgiref.sync import sync_to_async
from django.utils import timezone

from diary.models import Medication, ReminderLog, TelegramUser, Entry, CheckinLog
from .keyboards import med_taken_keyboard

BEEP_PATH = Path(__file__).resolve().parent / "assets" / "beep.ogg"


@sync_to_async
def mark_user_blocked(telegram_id: int):
    TelegramUser.objects.filter(telegram_id=telegram_id).update(is_blocked=True)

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
    """Текущее время в часовом поясе приложения (settings.TIME_ZONE),
    а не системное время сервера/контейнера — иначе в Docker (обычно UTC)
    всё, что касается 'сегодня' и 'сейчас', будет сдвинуто на несколько часов."""
    return timezone.localtime(timezone.now())


@sync_to_async
def get_due_medications():
    now = _local_now()
    current_time = now.time().replace(second=0, microsecond=0)
    today = now.date()

    due = []

    for med in Medication.objects.filter(
        active=True,
        user__is_blocked=False,
    ).select_related("user"):
        if med.time.hour == current_time.hour and med.time.minute == current_time.minute:
            already_sent = ReminderLog.objects.filter(
                medication=med,
                date=today,
            ).exists()

            if not already_sent:
                due.append(med)

    return due

@sync_to_async
def mark_sent(med):
    ReminderLog.objects.get_or_create(medication=med, date=_local_now().date())


async def check_and_send_reminders(bot):
    due = await get_due_medications()
    now = _local_now()
    print(
        f"[scheduler] medication check "
        f"{now.strftime('%Y-%m-%d %H:%M:%S')} "
        f"due={len(due)}",
        flush=True,
    )
    for med in due:
        try:
            # звуковой сигнал — отдельным голосовым сообщением, привлекает внимание
            if BEEP_PATH.exists():
                await bot.send_voice(med.user.telegram_id, voice=FSInputFile(BEEP_PATH))

            text = f"⏰ Напоминание: пора принять «{med.name}»"
            if med.dosage:
                text += f" ({med.dosage})"

            today_str = _local_now().date().isoformat()
            await bot.send_message(
                med.user.telegram_id,
                text,
                reply_markup=med_taken_keyboard(med.id, today_str),
            )
            await mark_sent(med)
        except TelegramForbiddenError:
            await mark_user_blocked(med.user.telegram_id)
            print(
                f"Пользователь {med.user.telegram_id} заблокировал бота — "
                f"отмечено, пропускаю дальнейшие напоминания."
            )
        except Exception as e:
            print(
                f"Не удалось отправить напоминание "
                f"med_id={med.id}, name={med.name!r}, user_id={med.user_id}: {e}"
            )

def start_scheduler(bot):
    scheduler = AsyncIOScheduler()
    scheduler.add_job(check_and_send_reminders, "interval", minutes=1, args=[bot])
    scheduler.add_job(check_and_send_checkins, "interval", minutes=1, args=[bot])
    scheduler.start()
    return scheduler


# ---------- вечерний чек-ин ----------

@sync_to_async
def get_due_checkin_users():
    now = _local_now()
    current_time = now.time().replace(second=0, microsecond=0)
    today = now.date()

    due = []
    for user in TelegramUser.objects.filter(checkin_enabled=True, is_blocked=False):
        if user.checkin_time.hour == current_time.hour and user.checkin_time.minute == current_time.minute:
            already = CheckinLog.objects.filter(user=user, date=today).exists()
            if not already:
                due.append(user)
    return due


@sync_to_async
def get_missing_categories_today(user):
    today = _local_now().date()
    logged = set(
        Entry.objects.filter(user=user, created_at__date=today).values_list("category", flat=True)
    )
    return [label for code, label in CORE_CATEGORIES if code not in logged]


@sync_to_async
def mark_checkin_sent(user):
    CheckinLog.objects.get_or_create(user=user, date=_local_now().date())


async def check_and_send_checkins(bot):
    due = await get_due_checkin_users()
    for user in due:
        try:
            missing = await get_missing_categories_today(user)
            if missing:
                text = (
                    "🌙 Как прошёл день?\n\n"
                    f"Сегодня ещё не отмечено: {', '.join(missing)}\n\n"
                    "Если есть что записать — самое время 🙂"
                )
            else:
                text = "🌙 Отличный день! Ты сегодня уже всё записал(а) 👏"

            await bot.send_message(user.telegram_id, text)
            await mark_checkin_sent(user)
        except TelegramForbiddenError:
            await mark_user_blocked(user.telegram_id)
            print(f"Пользователь {user.telegram_id} заблокировал бота — отмечено, пропускаю дальнейшие чек-ины.")
        except Exception as e:
            print(f"Не удалось отправить чек-ин {user}: {e}")
