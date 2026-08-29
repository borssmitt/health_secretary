import os
import asyncio
import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "health_secretary.settings")
django.setup()  # обязательно до импорта моделей/хендлеров

from aiogram import Bot, Dispatcher
from django.conf import settings

from bot.handlers import router
from bot.scheduler import start_scheduler


async def main():
    if not settings.TELEGRAM_BOT_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN не задан в .env")

    bot = Bot(token=settings.TELEGRAM_BOT_TOKEN)
    dp = Dispatcher()
    dp.include_router(router)

    start_scheduler(bot)

    print("Бот запущен. Ctrl+C для остановки.")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
