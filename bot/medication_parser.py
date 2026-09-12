import re


TIME_WORDS = {
    "ноль": 0,
    "час": 1,
    "один": 1,
    "два": 2,
    "три": 3,
    "четыре": 4,
    "пять": 5,
    "шесть": 6,
    "семь": 7,
    "восемь": 8,
    "девять": 9,
    "десять": 10,
    "одиннадцать": 11,
    "двенадцать": 12,
    "тринадцать": 13,
    "четырнадцать": 14,
    "пятнадцать": 15,
    "шестнадцать": 16,
    "семнадцать": 17,
    "восемнадцать": 18,
    "девятнадцать": 19,
    "двадцать": 20,
    "двадцать один": 21,
    "двадцать два": 22,
    "двадцать три": 23,
}


DOSAGE_RE = re.compile(
    r"\b("
    r"\d+(?:[.,]\d+)?\s*"
    r"(?:"
    r"мг|mg|"
    r"миллиграмм(?:а|ов)?|"
    r"г|гр|g|"
    r"грамм(?:а|ов)?|"
    r"мл|ml|"
    r"миллилитр(?:а|ов)?|"
    r"ме|iu"
    r")"
    r"|"
    r"\d+(?:[.,]\d+)?\s*"
    r"(?:"
    r"таблетк(?:а|и|у|и)?|"
    r"табл\.?|"
    r"капсул(?:а|ы|у)?|"
    r"капс\.?"
    r")"
    r"|"
    r"(?:одна|одну|две|два)\s+"
    r"(?:"
    r"таблетк(?:а|и|у)?|"
    r"капсул(?:а|ы|у)?"
    r")"
    r")\b",
    re.IGNORECASE,
)


COMMAND_WORDS_RE = re.compile(
    r"\b("
    r"добавь|добавить|"
    r"создай|создать|"
    r"поставь|поставить|"
    r"напомни|напоминать|напоминание|"
    r"принимать|принимаю|принять|пить|"
    r"лекарство|препарат"
    r")\b",
    re.IGNORECASE,
)


SCHEDULE_WORDS_RE = re.compile(
    r"\b("
    r"каждый день|"
    r"ежедневно|"
    r"каждое утро|"
    r"каждый вечер|"
    r"утром|"
    r"вечером|"
    r"днем|"
    r"днём|"
    r"на ночь"
    r")\b",
    re.IGNORECASE,
)


def _normalize(text: str) -> str:
    text = text.strip()
    text = text.replace("ё", "е")
    text = re.sub(r"\s+", " ", text)
    return text


def _format_time(hour: int, minute: int = 0) -> str | None:
    if not (0 <= hour <= 23):
        return None

    if not (0 <= minute <= 59):
        return None

    return f"{hour:02d}:{minute:02d}"


def _extract_numeric_times(text: str) -> list[str]:
    """
    Ищет явное время:

    09:00
    9:30
    21-15
    8.45
    15 часов 20 минут
    15 часов 20
    """

    times = []

    # Форматы с разделителями:
    # 15:20, 15-20, 15.20
    separated_pattern = re.compile(
        r"(?<!\d)"
        r"([01]?\d|2[0-3])"
        r"\s*[:.-]\s*"
        r"([0-5]?\d)"
        r"(?!\d)",
        re.IGNORECASE,
    )

    for match in separated_pattern.finditer(text):
        hour = int(match.group(1))
        minute = int(match.group(2))

        value = _format_time(hour, minute)

        if value and value not in times:
            times.append(value)

    # Голосовая транскрипция:
    # "15 часов 20 минут"
    # "15 часов 20"
    spoken_pattern = re.compile(
        r"(?<!\d)"
        r"([01]?\d|2[0-3])"
        r"\s*(?:часов|часа|час)\b"
        r"(?:\s+([0-5]?\d)"
        r"(?:\s*(?:минута|минуты|минут))?)?"
        r"(?!\d)",
        re.IGNORECASE,
    )

    for match in spoken_pattern.finditer(text):
        hour = int(match.group(1))
        minute = int(match.group(2) or 0)

        value = _format_time(hour, minute)

        if value and value not in times:
            times.append(value)

    return times

def _extract_hour_after_v(text: str) -> list[str]:
    """
    Ищет конструкции:

    в 9
    в 21
    в десять
    в двадцать один
    """
    times = []

    numeric_pattern = re.compile(
        r"\bв\s+([01]?\d|2[0-3])\b",
        re.IGNORECASE,
    )

    for match in numeric_pattern.finditer(text):
        hour = int(match.group(1))

        # Не считаем "в 21" отдельным временем,
        # если дальше идёт ":30", "-30" или ".30".
        tail = text[match.end():match.end() + 25]

# Не считаем "в 15" отдельным временем,
# если дальше идёт более полное выражение:
# "в 15:20"
# "в 15 часов 20 минут"
        if re.match(
            r"\s*(?:[:.-]|(?:часов|часа|час)\b)",
            tail,
            re.IGNORECASE,
        ):
            continue
        value = _format_time(hour)

        if value and value not in times:
            times.append(value)

    lower_text = text.lower()

    # Сначала проверяем длинные варианты:
    # "двадцать один" раньше, чем "один".
    for words, hour in sorted(
        TIME_WORDS.items(),
        key=lambda item: len(item[0]),
        reverse=True,
    ):
        pattern = re.compile(
            rf"\bв\s+{re.escape(words)}\b",
            re.IGNORECASE,
        )

        for match in pattern.finditer(lower_text):
            value = _format_time(hour)

            if value and value not in times:
                times.append(value)

    return times


def _apply_daypart(
    text: str,
    times: list[str],
) -> list[str]:
    """
    Корректирует время по словам утра/вечера/ночи.

    Например:
        "в 9 вечера" -> 21:00
        "каждый вечер в десять" -> 22:00
        "в 9 утра" -> 09:00
    """
    lower = text.lower()

    evening_context = (
        "вечер" in lower
        or "на ночь" in lower
        or "ночи" in lower
        or "ночью" in lower
    )

    result = []

    for value in times:
        hour, minute = map(int, value.split(":"))

        if evening_context and 1 <= hour <= 11:
            hour += 12

        formatted = _format_time(hour, minute)

        if formatted and formatted not in result:
            result.append(formatted)

    return result


def extract_medication_times(text: str) -> list[str]:
    text = _normalize(text)

    numeric_times = _extract_numeric_times(text)
    hour_times = _extract_hour_after_v(text)

    times = []

    for value in numeric_times + hour_times:
        if value not in times:
            times.append(value)

    times = _apply_daypart(text, times)

    return sorted(times)


def extract_medication_dosage(text: str) -> str | None:
    text = _normalize(text)

    match = DOSAGE_RE.search(text)

    if not match:
        return None

    dosage = match.group(1).strip()
    dosage = re.sub(r"\s+", " ", dosage)

    return dosage


def _remove_time_expressions(text: str) -> str:
    """
    Удаляет из текста выражения времени вместе
    с предлогами и служебными словами.
    """

    cleaned = text

    # "в 21:30", "в 8-00", "21:30", "15.20"
    cleaned = re.sub(
        r"\bв\s+"
        r"([01]?\d|2[0-3])"
        r"\s*[:.-]\s*"
        r"([0-5]?\d)"
        r"\b",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )

    cleaned = re.sub(
        r"(?<!\d)"
        r"([01]?\d|2[0-3])"
        r"\s*[:.-]\s*"
        r"([0-5]?\d)"
        r"(?!\d)",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )

    # Голосовые варианты:
    # "15 часов 20 минут"
    # "15 часов 20"
    # "в 15 часов 20 минут"
    cleaned = re.sub(
        r"\b(?:в\s+)?"
        r"([01]?\d|2[0-3])"
        r"\s*(?:часов|часа|час)\b"
        r"(?:\s+([0-5]?\d)"
        r"(?:\s*(?:минут|минуты|минута))?)?",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )

    # "в 9", "в 21"
    cleaned = re.sub(
        r"\bв\s+([01]?\d|2[0-3])\b",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )

    # "в десять", "в двадцать один"
    for words in sorted(
        TIME_WORDS.keys(),
        key=len,
        reverse=True,
    ):
        cleaned = re.sub(
            rf"\bв\s+{re.escape(words)}\b",
            " ",
            cleaned,
            flags=re.IGNORECASE,
        )

    return cleaned

def _cleanup_medication_name(text: str) -> str:
    """
    Удаляет оставшиеся служебные слова после
    удаления времени, дозировки и расписания.
    """

    cleaned = text

    cleaned = re.sub(
        r"\b("
        r"сегодня|"
        r"завтра|"
        r"ежедневно|"
        r"каждый\s+день|"
        r"каждое\s+утро|"
        r"каждый\s+вечер"
        r")\b",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )

    cleaned = re.sub(
        r"\b("
        r"утра|утром|"
        r"вечера|вечером|"
        r"ночи|ночью|"
        r"дня|днем|днём"
        r")\b",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )

    # После удаления двух времён может остаться:
    # "Омега 3 и"
    cleaned = re.sub(
        r"\bи\b",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )

    cleaned = re.sub(r"[,;]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)

    # Убираем одинокие служебные слова по краям.
    cleaned = re.sub(
        r"^(?:в|во|на|по|и)\s+",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )

    cleaned = re.sub(
        r"\s+(?:в|во|на|по|и)$",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )

    return cleaned.strip(" .,-")


def extract_medication_name(
    text: str,
    dosage: str | None,
    times: list[str],
) -> str | None:
    """
    Оставляет название препарата.

    Parser специально не сохраняет результат автоматически:
    пользователь позже должен подтвердить предложение.
    """

    cleaned = _normalize(text)

    # Убираем командные слова.
    cleaned = COMMAND_WORDS_RE.sub(" ", cleaned)

    # Убираем слова расписания.
    cleaned = SCHEDULE_WORDS_RE.sub(" ", cleaned)

    # Убираем дозировку.
    if dosage:
        cleaned = re.sub(
            re.escape(dosage),
            " ",
            cleaned,
            flags=re.IGNORECASE,
        )

    # Убираем выражения времени.
    cleaned = _remove_time_expressions(cleaned)

    # Финальная очистка.
    cleaned = _cleanup_medication_name(cleaned)

    if not cleaned:
        return None

    return cleaned


def parse_medication_command(text: str) -> dict:
    """
    Разбирает естественную фразу о регулярном
    приёме лекарства.

    НИЧЕГО не сохраняет в базу данных.

    Пример результата:

    {
        "raw_text": "Магний 200 мг каждый день в 21:30",
        "name": "Магний",
        "dosage": "200 мг",
        "times": ["21:30"],
        "valid": True,
    }
    """

    normalized = _normalize(text)

    dosage = extract_medication_dosage(normalized)
    times = extract_medication_times(normalized)

    name = extract_medication_name(
        normalized,
        dosage=dosage,
        times=times,
    )

    return {
        "raw_text": normalized,
        "name": name,
        "dosage": dosage,
        "times": times,
        "valid": bool(name and times),
    }
