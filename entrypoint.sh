#!/bin/sh
set -e

echo "Применяю миграции базы данных..."
python manage.py migrate --noinput

echo "Запускаю бота..."
exec python -m bot.main
