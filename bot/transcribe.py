"""
Расшифровка голосовых сообщений через Groq API — использует ту же модель
Whisper Large v3, но с щедрым бесплатным тарифом (2000 запросов/день,
карта не нужна). Получить ключ: https://console.groq.com/keys

Нужен GROQ_API_KEY в .env
"""
import requests
from django.conf import settings


def transcribe_audio(file_path: str) -> str:
    """Отправляет аудиофайл в Groq (Whisper) и возвращает текст."""
    if not settings.GROQ_API_KEY:
        raise RuntimeError(
            "GROQ_API_KEY не задан в .env — расшифровка голоса недоступна. "
            "Бесплатный ключ можно получить на https://console.groq.com/keys"
        )

    url = "https://api.groq.com/openai/v1/audio/transcriptions"
    headers = {"Authorization": f"Bearer {settings.GROQ_API_KEY}"}

    with open(file_path, "rb") as f:
        files = {"file": f}
        data = {"model": "whisper-large-v3-turbo", "language": "ru"}
        response = requests.post(url, headers=headers, files=files, data=data, timeout=60)

    response.raise_for_status()
    return response.json()["text"]
