"""Універсальні засоби консольного введення та виведення.

Модуль не знає нічого про хімчистку: тут лише запити до користувача з
перевіркою значень, таблиці, меню та обгортка, яка не дає помилці
завершити програму. Предметні екрани (замовлення, клієнти) — у main.py.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, datetime
from functools import wraps

from database import DatabaseError
from models import BusinessRuleError, ValidationError

CANCEL_WORD = "0"

MAX_ID_DIGITS = 9            # ID та номери: до 999 999 999 (захист від переповнення INTEGER у SQLite)

_NUMBER = re.compile(r"[0-9]+")

# Пункт меню: (клавіша, назва, обробник)
MenuItem = tuple[str, str, Callable[[], None]]


# ---------- Введення ----------

class Cancelled(Exception):
    """Користувач перервав введення (ввів «0»)."""


def pause() -> None:
    input("\nНатисніть Enter, щоб продовжити...")


def ask(prompt: str, convert: Callable[[str], object] = str, allow_empty: bool = False):
    """Запитує значення, доки convert не прийме його. «0» — скасувати.

    convert перевіряє значення й кидає ValidationError з поясненням (E-02 – E-05).
    """
    while True:
        raw = input(f"{prompt}: ").strip()
        if raw == CANCEL_WORD:
            raise Cancelled
        if not raw and not allow_empty:
            print("  Значення не може бути порожнім.")
            continue
        try:
            return convert(raw)
        except ValidationError as error:
            print(f"  {error}")


def ask_optional(prompt: str, convert: Callable[[str], object] = str,
                 hint: str = "Enter — без змін"):
    """Як ask(), але порожній рядок (Enter) повертає None («без змін» / «пропустити»)."""
    while True:
        raw = input(f"{prompt} [{hint}]: ").strip()
        if raw == CANCEL_WORD:
            raise Cancelled
        if not raw:
            return None
        try:
            return convert(raw)
        except ValidationError as error:
            print(f"  {error}")


def parse_number(raw: str) -> int:
    """Ціле невід'ємне число лише з цифр 0–9, не довше MAX_ID_DIGITS знаків.

    str.isdigit() тут не підходить: він вважає цифрами «²», «٣» тощо,
    на яких int() аварійно завершується.
    """
    raw = raw.strip()
    if not _NUMBER.fullmatch(raw):
        raise ValidationError("Введіть ціле додатне число (лише цифри 0–9).")
    if len(raw) > MAX_ID_DIGITS:
        raise ValidationError(f"Число завелике: не більше {MAX_ID_DIGITS} цифр.")
    return int(raw)


def parse_choice(raw: str, count: int) -> int:
    """Номер варіанта зі списку від 1 до count. Повертає індекс (з 0)."""
    try:
        number = parse_number(raw)
    except ValidationError:
        number = 0
    if not 1 <= number <= count:
        raise ValidationError(f"Оберіть номер від 1 до {count}.")
    return number - 1


def ask_int(prompt: str) -> int:
    return ask(prompt, parse_number)


def ask_yes_no(prompt: str) -> bool:
    """Підтвердження «так/ні». Інші відповіді — повторний запит (E-18)."""
    while True:
        answer = input(f"{prompt} (так/ні): ").strip().casefold()
        if answer in ("так", "т", "yes", "y"):
            return True
        if answer in ("ні", "н", "no", "n"):
            return False
        print("  Введіть «так» або «ні».")


def parse_date(raw: str) -> date:
    """Дата у форматі дд.мм.рррр."""
    try:
        return datetime.strptime(raw.strip(), "%d.%m.%Y").date()
    except ValueError:
        raise ValidationError("Дата: формат дд.мм.рррр, наприклад 05.12.2026.") from None


def ask_sort(fields: dict[str, tuple[str, str]], default: str) -> tuple[str, bool]:
    """Вибір поля й напрямку сортування. Enter — сортування за замовчуванням."""
    keys = list(fields)
    print("Сортування:")
    for i, key in enumerate(keys, start=1):
        print(f"   {i}. {fields[key][0]}")
    choice = ask_optional("Поле (номер)", lambda raw: keys[parse_choice(raw, len(keys))],
                          hint=f"Enter — {fields[default][0]}")
    sort_by = choice or default
    descending = ask_optional("Напрямок: 1 — за зростанням, 2 — за спаданням",
                              lambda raw: parse_choice(raw, 2) == 1,
                              hint="Enter — за зростанням") or False
    return sort_by, descending


# ---------- Виведення ----------

def print_table(headers: list[str], rows: list[list[object]]) -> None:
    cells = [[str(v) for v in row] for row in rows]
    widths = [max(len(h), *(len(r[i]) for r in cells)) for i, h in enumerate(headers)]
    line = "-+-".join("-" * w for w in widths)
    print(" | ".join(h.ljust(w) for h, w in zip(headers, widths)))
    print(line)
    for row in cells:
        print(" | ".join(v.ljust(w) for v, w in zip(row, widths)))


def fmt_date(value) -> str:
    return value.strftime("%d.%m.%Y") if value else "—"


# ---------- Меню ----------

def action(handler: Callable[..., None]) -> Callable[..., None]:
    """Обгортка пункту меню: обробка помилок і пауза після виконання."""
    @wraps(handler)
    def wrapper(*args, **kwargs) -> None:
        try:
            handler(*args, **kwargs)
        except Cancelled:
            print("Дію скасовано.")
        except (ValidationError, BusinessRuleError) as error:
            print(f"Помилка: {error}")
        except DatabaseError as error:          # E-19: без аварійного завершення
            print(error)
            print("Зміни не збережено (транзакцію відкочено).")
        except (KeyboardInterrupt, EOFError):
            raise                               # обробляються в main(): коректний вихід
        except Exception as error:              # захист від непередбачених помилок
            print(f"Непередбачена помилка: {type(error).__name__}: {error}")
            print("Операцію перервано, дані не змінено. Програма продовжує роботу.")
        pause()
    return wrapper


def run_menu(title: str, items: list[MenuItem], exit_label: str) -> None:
    """Показує меню, поки користувач не обере пункт «0» (E-01)."""
    handlers = {key: handler for key, _, handler in items}

    while True:
        print()
        print("=" * 50)
        print(f" {title}")
        print("=" * 50)
        for key, label, _ in items:
            print(f" {key}. {label}")
        print(f" 0. {exit_label}")
        print("-" * 50)

        choice = input("Оберіть пункт меню: ").strip()

        if choice == "0":
            return
        if choice not in handlers:
            print("Невірний вибір, спробуйте ще раз.")
            continue

        print()
        handlers[choice]()
