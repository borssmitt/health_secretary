#!/bin/sh
set -e

echo "[web] Applying migrations..."
python manage.py migrate --noinput

echo "[web] Collecting static files..."
python manage.py collectstatic --noinput

echo "[web] Starting Gunicorn..."
exec gunicorn health_secretary.wsgi:application --bind 0.0.0.0:8000 --workers "${GUNICORN_WORKERS:-2}" --timeout 120
