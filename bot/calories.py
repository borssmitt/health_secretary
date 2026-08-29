"""
Расчёт базового обмена веществ (BMR) и дневной нормы калорий (TDEE)
по формуле Миффлина-Сан Жеора — стандартная, наиболее точная из простых формул.

Активность берётся усреднённо (лёгкая активность, 1-3 тренировки в неделю) —
мы не собираем детальный уровень активности, поэтому это осознанное упрощение,
о котором явно предупреждаем пользователя в тексте ответа.
"""

ACTIVITY_FACTOR = 1.375  # лёгкая активность

GOAL_ADJUSTMENT_KCAL = {
    "lose": -500,      # дефицит ~0.5 кг/неделю — безопасный темп
    "maintain": 0,
    "gain": 400,       # умеренный профицit для набора массы
}

GOAL_LABELS = {
    "lose": "похудение",
    "maintain": "поддержание веса",
    "gain": "набор массы",
}


def calculate_bmr(sex: str, weight_kg: float, height_cm: float, age: int) -> float:
    base = 10 * weight_kg + 6.25 * height_cm - 5 * age
    return base + 5 if sex == "male" else base - 161


def calculate_targets(sex: str, weight_kg: float, height_cm: float, age: int, goal: str) -> dict:
    bmr = calculate_bmr(sex, weight_kg, height_cm, age)
    tdee = bmr * ACTIVITY_FACTOR
    target = tdee + GOAL_ADJUSTMENT_KCAL.get(goal, 0)
    return {
        "bmr": round(bmr),
        "tdee": round(tdee),
        "target": round(target),
    }
