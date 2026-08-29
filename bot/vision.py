"""
Отправляет фото блюда в GPT-4o-mini (умеет анализировать изображения)
и просит оценить состав и калорийность.
Нужен OPENAI_API_KEY в .env (тот же ключ, что и для Whisper).
"""
import base64
import json
import re

import requests
from django.conf import settings

PROMPT = (
    "Посмотри на фото блюда. Определи, что это за блюдо, примерный вес порции "
    "и оцени калорийность и БЖУ (белки/жиры/углеводы в граммах). "
    "Это приблизительная оценка «на глаз», не точный подсчёт — так и укажи. "
    "Ответь СТРОГО в формате JSON без markdown-обёртки:\n"
    '{"dish": "название блюда", "weight_g": число, "calories": число, '
    '"protein_g": число, "fat_g": число, "carbs_g": число, "comment": "короткий комментарий"}'
)


def estimate_calories(image_path: str) -> dict:
    if not settings.OPENAI_API_KEY:
        raise RuntimeError(
            "OPENAI_API_KEY не задан в .env — оценка калорийности недоступна."
        )

    with open(image_path, "rb") as f:
        b64_image = base64.b64encode(f.read()).decode("utf-8")

    url = "https://api.openai.com/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": "gpt-4o-mini",
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": PROMPT},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{b64_image}"},
                    },
                ],
            }
        ],
        "max_tokens": 400,
    }

    response = requests.post(url, headers=headers, json=payload, timeout=60)
    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"]

    # На случай если модель всё же обернёт ответ в ```json ... ```
    match = re.search(r"\{.*\}", content, re.DOTALL)
    if not match:
        raise ValueError(f"Не удалось разобрать ответ модели: {content}")

    return json.loads(match.group(0))
