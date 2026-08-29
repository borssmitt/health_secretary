#!/bin/sh
set -e

echo "[bot] Waiting for database migrations..."
python manage.py migrate --noinput

echo "[bot] Starting Telegram bot..."
exec python -m bot.main
