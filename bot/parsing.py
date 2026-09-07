import re

WEEKDAY_MAP = {
    "пн": 0, "понедельник": 0,
    "вт": 1, "вторник": 1,
    "ср": 2, "среда": 2,
    "чт": 3, "четверг": 3,
    "пт": 4, "пятница": 4,
    "сб": 5, "суббота": 5,
    "вс": 6, "воскресенье": 6,
}


def extract_weight(text: str):
    """Ищет первое число в тексте — вес в кг. '90.5' и '90,5' оба сработают."""
    match = re.search(r"(\d+[.,]?\d*)", text)
    if not match:
        return None
    return float(match.group(1).replace(",", "."))


def extract_pressure(text: str):
    """
    Ищет давление вида '120/80', '120 на 80', '120-80'.
    Возвращает (верхнее, нижнее) или (None, None), если не нашёл.
    """
    match = re.search(r"(\d{2,3})\s*[/\\\-]?\s*(?:на|no|/)?\s*(\d{2,3})", text.lower())
    if match:
        top, bottom = float(match.group(1)), float(match.group(2))
        # защита от случайного совпадения двух несвязанных чисел (пульс и т.п.)
        if 60 <= top <= 260 and 30 <= bottom <= 200:
            return top, bottom
    return None, None

def extract_pulse(text: str):
    """
    Ищет пульс в тексте:
    'пульс 65', 'пульс: 65', 'ЧСС 68'.
    """
    match = re.search(
        r"(?:пульс|чсс)\s*[:\-]?\s*(\d{2,3})",
        text.lower(),
    )

    if not match:
        return None

    pulse = int(match.group(1))

    if 30 <= pulse <= 220:
        return pulse

    return None


def parse_single_time(text: str):
    """Разбирает одно время вида '21:00' или '9:5'. Возвращает 'HH:MM' или None."""
    match = re.search(r"(\d{1,2})\s*[:.]\s*(\d{1,2})", text)
    if not match:
        return None
    h, m = int(match.group(1)), int(match.group(2))
    if 0 <= h < 24 and 0 <= m < 60:
        return f"{h:02d}:{m:02d}"
    return None
def parse_multiple_times(text: str) -> list:
    """
    Извлекает одно или несколько времён приёма из текста — работает и с
    напечатанным форматом ('09:00, 21:00'), и с голосовой транскрипцией,
    где двоеточия обычно нет ('девять утра и девять вечера' → Whisper часто
    даёт '9 утра и 9 вечера' или просто '9 21').

    Учитывает слова "вечера"/"ночи" рядом с числом — переводит в 24-часовой
    формат (9 вечера → 21:00), чтобы не путать утро с вечером.

    Возвращает список строк вида ['09:00', '21:00'].
    """
    normalized = text.replace(".", ":")

    def apply_ampm(hour: int, tail: str) -> int:
        if hour < 12 and re.match(r"\s*(вечера|ночи)", tail):
            return hour + 12
        return hour

    # сначала ищем полные пары часы:минуты (с двоеточием или пробелом между ними)
    full_matches = list(re.finditer(r"\b([01]?\d|2[0-3])[:\s]([0-5]\d)\b", normalized))
    if full_matches:
        return [
            f"{apply_ampm(int(m.group(1)), normalized[m.end():m.end()+12]):02d}:{m.group(2)}"
            for m in full_matches
        ]

    # иначе — просто отдельные числа-часы, разделённые чем угодно (запятая, "и", пробел)
    bare_matches = list(re.finditer(r"\b([01]?\d|2[0-3])\b", normalized))
    return [
        f"{apply_ampm(int(m.group(1)), normalized[m.end():m.end()+12]):02d}:00"
        for m in bare_matches
    ]


def parse_weekly_plan(text: str) -> dict:
    """
    Разбирает план тренировок по дням недели. Работает и с текстом по строкам:
        Пн: грудь, трицепс
        Вт: отдых
    и со слитной голосовой транскрипцией одной строкой:
        понедельник грудь трицепс вторник отдых среда спина бицепс

    Ищет упоминания дней недели по всему тексту (не только в начале строки) и
    берёт всё до следующего упоминания дня как описание. Работает независимо
    от переносов строк и знаков препинания.

    Возвращает {weekday_int: "описание"}.
    """
    normalized = text.lower().replace("\n", " ")
    day_words = sorted(WEEKDAY_MAP.keys(), key=len, reverse=True)
    pattern = r"\b(" + "|".join(re.escape(w) for w in day_words) + r")\b"

    matches = list(re.finditer(pattern, normalized))
    result = {}
    for i, m in enumerate(matches):
        weekday = WEEKDAY_MAP[m.group(1)]
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(normalized)
        description = normalized[start:end]
        description = re.sub(r"^[\s:,\-—]+", "", description).strip()
        if description:
            result[weekday] = description
    return result
