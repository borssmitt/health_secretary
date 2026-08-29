"""
AI-консультант — даёт общие wellness-рекомендации на основе собранных
пользователем данных. Использует бесплатный чат-эндпоинт Groq (тот же
провайдер, что и для расшифровки голоса).

Жёсткие рамки задаются системным промптом: никаких диагнозов, никаких
изменений назначений врача, при тревожных паттернах — явная рекомендация
обратиться к специалисту.
"""
import requests
from django.conf import settings

SYSTEM_PROMPT = (
    "Ты — доброжелательный wellness-консультant в приложении-дневнике здоровья. "
    "Пользователь прислал сводку своих данных за последние 14 дней: вес, давление, "
    "настроение, тренировки, питание, приём лекарств. Дай тёплые, конкретные и "
    "практичные рекомендации по образу жизни на основе этих данных.\n\n"
    "СТРОГО ЗАПРЕЩЕНО:\n"
    "- ставить медицинские диагнозы или интерпретировать цифры как симптомы конкретных заболеваний\n"
    "- советовать менять дозировки лекарств, отменять или заменять назначения врача\n"
    "- давать категоричные оценки без учёта того, что данных мало или их нет\n\n"
    "Если видишь тревожные паттерны (стабильно высокое давление, резкая потеря или "
    "набор веса, продолжительное низкое настроение, систематические пропуски приёма "
    "лекарств) — прямо порекомендуй обратиться к врачу, вместо того чтобы самому это "
    "оценивать.\n\n"
    "Пиши по-русски, тепло, без канцелярита, короткими абзацами или списком, не более "
    "250 слов. В конце всегда короткая оговорка, что это не медицинская консультация."
)


def build_user_summary(data: dict) -> str:
    """Собирает читаемую сводку из словаря с данными пользователя (без Django-зависимостей,
    чтобы модуль было легко тестировать отдельно)."""
    lines = ["Данные пользователя за последние 14 дней:\n"]

    profile = data.get("profile")
    lines.append(f"Профиль: {profile}" if profile else "Профиль: не заполнен")

    weight = data.get("weight_series") or []
    if len(weight) >= 2:
        delta = weight[-1] - weight[0]
        lines.append(f"Вес: {weight[0]} → {weight[-1]} кг (изменение {delta:+.1f} кг), записей: {len(weight)}")
    elif weight:
        lines.append(f"Вес: одна запись — {weight[0]} кг")
    else:
        lines.append("Вес: нет записей за период")

    pressure = data.get("pressure_series") or []
    if pressure:
        last = pressure[-1]
        avg_top = sum(p[0] for p in pressure) / len(pressure)
        avg_bottom = sum(p[1] for p in pressure) / len(pressure)
        lines.append(
            f"Давление: последнее {int(last[0])}/{int(last[1])}, "
            f"среднее {avg_top:.0f}/{avg_bottom:.0f}, записей: {len(pressure)}"
        )
    else:
        lines.append("Давление: нет записей за период")

    mood = data.get("mood_values") or []
    if mood:
        lines.append(f"Настроение: среднее {sum(mood)/len(mood):.1f}/10, записей: {len(mood)}")
    else:
        lines.append("Настроение: нет записей за период")

    lines.append(f"Тренировки: {data.get('exercise_count', 0)} записей за 14 дней")

    avg_steps = data.get("avg_steps")
    if avg_steps is not None:
        lines.append(f"Активность (по данным часов): в среднем {avg_steps} шагов в день")

    calories = data.get("calories_total")
    target = data.get("calories_target")
    if calories is not None and target:
        lines.append(f"Питание (по фото): ~{calories} ккал суммарно, дневная норма ~{target} ккал")
    elif calories is not None:
        lines.append(f"Питание (по фото): ~{calories} ккал суммарно, норма не рассчитана (профиль не заполнен)")
    else:
        lines.append("Питание: нет данных по фото за период")

    meds_total = data.get("meds_total", 0)
    meds_taken = data.get("meds_taken", 0)
    if meds_total:
        lines.append(f"Приём лекарств: отмечено {meds_taken} из {meds_total} плановых напоминаний")
    else:
        lines.append("Приём лекарств: плановых напоминаний за период не было")

    return "\n".join(lines)


def get_consultant_response(summary: str) -> str:
    if not settings.GROQ_API_KEY:
        raise RuntimeError(
            "GROQ_API_KEY не задан в .env — AI-консультант недоступен. "
            "Бесплатный ключ: https://console.groq.com/keys"
        )

    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {"Authorization": f"Bearer {settings.GROQ_API_KEY}", "Content-Type": "application/json"}
    payload = {
        "model": "openai/gpt-oss-120b",
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": summary},
        ],
        "max_tokens": 700,
        "temperature": 0.6,
    }

    response = requests.post(url, headers=headers, json=payload, timeout=60)
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]
