#!/bin/sh
set -e

echo "[bot] Starting Telegram bot..."
exec python -m bot.main
