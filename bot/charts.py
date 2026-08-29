"""
Построение графиков для команды «Анализ». Модуль не зависит от Django —
принимает уже готовые данные (даты + числа), отдаёт путь к PNG-файлу.
"""
import tempfile

import matplotlib
matplotlib.use("Agg")  # без графического окна — просто рендерим в файл
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator

# Единый визуальный стиль — спокойные цвета, минимум лишних линий
COLOR_PRIMARY = "#4C72B0"
COLOR_SECONDARY = "#C44E52"
COLOR_BARS = "#55A868"


def _new_path() -> str:
    return tempfile.NamedTemporaryFile(suffix=".png", delete=False).name


def _clean_style(ax):
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(axis="y", linestyle="--", alpha=0.3)


def build_line_chart(series: list, title: str, ylabel: str) -> str:
    """series: список (date, value). Одна линия — для веса/настроения."""
    dates = [d for d, _ in series]
    values = [v for _, v in series]

    fig, ax = plt.subplots(figsize=(7, 4), dpi=150)
    ax.plot(dates, values, marker="o", linewidth=2, color=COLOR_PRIMARY)
    ax.set_title(title, fontsize=13, fontweight="bold")
    ax.set_ylabel(ylabel)
    _clean_style(ax)
    fig.autofmt_xdate(rotation=30)
    fig.tight_layout()

    path = _new_path()
    fig.savefig(path)
    plt.close(fig)
    return path


def build_pressure_chart(series: list, title: str) -> str:
    """series: список (date, верхнее, нижнее) — две линии."""
    dates = [d for d, _, _ in series]
    top = [t for _, t, _ in series]
    bottom = [b for _, _, b in series]

    fig, ax = plt.subplots(figsize=(7, 4), dpi=150)
    ax.plot(dates, top, marker="o", linewidth=2, color=COLOR_SECONDARY, label="Верхнее")
    ax.plot(dates, bottom, marker="o", linewidth=2, color=COLOR_PRIMARY, label="Нижнее")
    ax.set_title(title, fontsize=13, fontweight="bold")
    ax.set_ylabel("мм рт. ст.")
    ax.legend(frameon=False)
    _clean_style(ax)
    fig.autofmt_xdate(rotation=30)
    fig.tight_layout()

    path = _new_path()
    fig.savefig(path)
    plt.close(fig)
    return path


def build_frequency_chart(counts: dict, title: str) -> str:
    """counts: {date: количество записей за день} — столбики регулярности."""
    dates = sorted(counts.keys())
    values = [counts[d] for d in dates]

    fig, ax = plt.subplots(figsize=(7, 4), dpi=150)
    ax.bar(dates, values, color=COLOR_BARS, width=0.7)
    ax.set_title(title, fontsize=13, fontweight="bold")
    ax.set_ylabel("Записей")
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    _clean_style(ax)
    fig.autofmt_xdate(rotation=30)
    fig.tight_layout()

    path = _new_path()
    fig.savefig(path)
    plt.close(fig)
    return path
