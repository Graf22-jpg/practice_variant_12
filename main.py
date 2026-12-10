"""Точка входу: запуск програми та консольне меню.

Система управління послугами хімчистки (варіант 12).
Модуль відповідає лише за введення й виведення: перевірку правил виконують
models.py і services.py, роботу з SQLite — database.py.
"""

from __future__ import annotations

import argparse
import re
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from functools import wraps

from database import Database, DatabaseError
from models import (
    TRANSITION_EVENTS,
    BusinessRuleError,
    Client,
    Material,
    Order,
    OrderItem,
    OrderStatus,
    PaymentMethod,
    ValidationError,
    money,
    MAX_COMMENT_LENGTH,
    normalize_phone,
    optional_text,
    validate_color,
    validate_defects,
    validate_duration,
    validate_full_name,
    validate_item_type,
    validate_price,
    validate_service_name,
)
from pricing import REGULAR_CLIENT, URGENT
from services import (
    CLIENT_SORT_FIELDS,
    ORDER_SORT_FIELDS,
    SERVICE_SORT_FIELDS,
    DryCleaningService,
    OrderFilter,
)

APP_NAME = "Система управління послугами хімчистки"
VARIANT = 12

CANCEL_WORD = "0"
MAX_ID_DIGITS = 9            # ID та номери: до 999 999 999 (захист від переповнення INTEGER у SQLite)
_NUMBER = re.compile(r"[0-9]+")

# Пункт меню: (клавіша, назва, обробник)
MenuItem = tuple[str, str, Callable[[], None]]


class Cancelled(Exception):
    """Користувач перервав введення (ввів «0»)."""


# ---------- Введення ----------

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


def ask_statuses() -> list[OrderStatus]:
    statuses = list(OrderStatus)
    for i, st in enumerate(statuses, start=1):
        print(f"   {i}. {st.label}")

    def to_statuses(raw: str) -> list[OrderStatus]:
        parts = [p for p in raw.replace(";", ",").split(",") if p.strip()]
        chosen = []
        for part in parts:
            st = statuses[parse_choice(part, len(statuses))]
            if st not in chosen:
                chosen.append(st)
        if not chosen:
            raise ValidationError("Оберіть хоча б один статус.")
        return chosen
    return ask("Статуси (номери через кому)", to_statuses)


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


def print_order_results(results, description: str) -> None:
    """Таблиця результатів пошуку замовлень або повідомлення, що збігів немає."""
    print(f"Умови: {description}\n")
    if not results:
        print("Замовлень за заданими умовами не знайдено.")
        return
    print_table(
        ["№", "Прийнято", "Клієнт", "Телефон", "Речей", "Статус", "Сума, грн", "Готовність"],
        [[o.number, fmt_date(o.accepted_at), o.client.full_name, o.client.phone, items,
          o.status.label + (" (терм.)" if o.is_urgent else ""), o.total_price,
          fmt_date(o.ready_date)] for o, items in results],
    )
    print(f"\nЗнайдено замовлень: {len(results)}")


def print_order_details(order: Order) -> None:
    client = order.client
    print(f"Замовлення №{order.number}")
    print(f"  Клієнт:          {client.full_name}, {client.phone}")
    print(f"  Статус:          {order.status.label}")
    print(f"  Прийнято:        {fmt_date(order.accepted_at)}")
    print(f"  Готовність:      {fmt_date(order.ready_date)}"
          + (" (термінове)" if order.is_urgent else ""))
    if order.issued_at:
        print(f"  Видано:          {fmt_date(order.issued_at)}")
    print("  Речі:")
    for i, item in enumerate(order.items, start=1):
        print(f"   {i}. {item.item_type} — {item.material.label}, {item.color}")
        if item.defects:
            print(f"      Дефекти: {item.defects}")
        for service, price in item.services.items():
            print(f"      • {service.name}: {price} грн")
        print(f"      Вартість речі: {item.price} грн")
    print_totals(order)


def print_status_history(rows) -> None:
    if not rows:
        return
    print("  Історія статусів:")
    for row in rows:
        when = row["changed_at"].replace("T", " ")
        comment = f" — {row['comment']}" if row["comment"] else ""
        print(f"    {when}  {OrderStatus[row['status']].label}{comment}")


def print_client_card(client) -> None:
    print(f"Клієнт #{client.id}")
    print(f"  ПІБ:            {client.full_name}")
    print(f"  Телефон:        {client.phone}")
    print(f"  Зареєстровано:  {fmt_date(client.registered_at)}")
    print(f"  Замовлень:      {len(client.orders)} (активних: {len(client.active_orders())}, "
          f"виданих: {client.issued_orders_count()})")


def print_totals(order: Order) -> None:
    """Підсумки замовлення. Назви й умови тарифу та знижки беруться зі стратегій."""
    bd = order.price_breakdown()
    print(f"  {'Сума за речі:':<18}{bd.items_sum} грн")
    if bd.markup:
        note = bd.tariff.note()
        print(f"  {'Надбавка:':<18}+{bd.markup} грн ({bd.tariff.label.lower()}"
              + (f", {note})" if note else ")"))
    if bd.discount:
        print(f"  {'Знижка:':<18}-{bd.discount} грн ({bd.discount_policy.label.lower()})")
    final_label = {
        OrderStatus.ISSUED: "СПЛАЧЕНО:",
        OrderStatus.CANCELLED: "Сума (скасовано):",
    }.get(order.status, "ДО СПЛАТИ:")
    print(f"  {final_label:<18}{order.total_price} грн")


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


class ConsoleApp:
    """Консольний інтерфейс поверх DryCleaningService."""

    def __init__(self, service: DryCleaningService) -> None:
        self.app = service

    # ---------- Клієнти ----------

    @action
    def register_client(self) -> None:
        print("Реєстрація клієнта (0 — скасувати)")
        full_name = ask("ПІБ", validate_full_name)
        phone = ask("Телефон (0XXXXXXXXX або +380XXXXXXXXX)", normalize_phone)
        client = self.app.register_client(full_name, phone)
        print(f"Клієнта зареєстровано. ID: {client.id}")

    @action
    def list_clients(self) -> None:
        clients = self.app.list_clients()
        if not clients:
            print("Список клієнтів порожній.")
            return
        print_table(
            ["ID", "ПІБ", "Телефон", "Зареєстровано", "Замовлень", "Постійний"],
            [[c.id, c.full_name, c.phone, fmt_date(c.registered_at), len(c.orders),
              "так" if c.is_regular() else ""] for c in clients],
        )
        print(f"\nУсього клієнтів: {len(clients)}")

    @action
    def show_client(self) -> None:
        client = self.app.get_client(ask_int("ID клієнта (0 — скасувати)"))
        print()
        print_client_card(client)

    @action
    def edit_client(self) -> None:
        client = self.app.get_client(ask_int("ID клієнта (0 — скасувати)"))
        print()
        print_client_card(client)
        print("\nНові дані:")
        full_name = ask_optional("ПІБ", validate_full_name)
        phone = ask_optional("Телефон", normalize_phone)
        if full_name is None and phone is None:
            print("Змін не внесено.")
            return
        client = self.app.update_client(client.id, full_name, phone)
        print("\nДані клієнта оновлено:")
        print_client_card(client)

    @action
    def delete_client(self) -> None:
        client_id = ask_int("ID клієнта (0 — скасувати)")
        client = self.app.check_client_deletable(client_id)   # BR-10 ще до підтвердження
        print()
        print_client_card(client)
        if client.orders:
            print(f"Разом із клієнтом буде видалено історію закритих замовлень: {len(client.orders)}.")
        if not ask_yes_no("Видалити клієнта?"):
            print("Видалення скасовано.")
            return
        self.app.delete_client(client_id)
        print(f"Клієнта #{client_id} видалено.")

    @action
    def search_clients(self) -> None:
        print("Пошук клієнта без урахування регістру (0 — скасувати)")
        text = ask("Частина ПІБ або телефону")
        sort_by, descending = ask_sort(CLIENT_SORT_FIELDS, "name")
        clients = self.app.search_clients(text, sort_by, descending)
        print()
        if not clients:
            print(f"Клієнтів за запитом «{text}» не знайдено.")
            return
        print_table(
            ["ID", "ПІБ", "Телефон", "Зареєстровано", "Замовлень", "Активних"],
            [[c.id, c.full_name, c.phone, fmt_date(c.registered_at), len(c.orders),
              len(c.active_orders())] for c in clients],
        )
        print(f"\nЗнайдено клієнтів: {len(clients)}")

    def clients_menu(self) -> None:
        run_menu("Клієнти", [
            ("1", "Зареєструвати клієнта", self.register_client),
            ("2", "Переглянути всіх клієнтів", self.list_clients),
            ("3", "Переглянути клієнта за ID", self.show_client),
            ("4", "Знайти клієнта (ПІБ / телефон)", self.search_clients),
            ("5", "Редагувати клієнта", self.edit_client),
            ("6", "Видалити клієнта", self.delete_client),
        ], exit_label="Назад")

    # ---------- Прайс-лист ----------

    def _print_services(self, only_active: bool = False) -> bool:
        services = self.app.list_services(only_active=only_active)
        if not services:
            print("Прайс-лист порожній." if not only_active else "Немає активних послуг.")
            return False
        print_table(
            ["ID", "Назва", "Ціна, грн", "Днів", "Стан"],
            [[s.id, s.name, s.base_price, s.duration_days,
              "активна" if s.is_active else "неактивна"] for s in services],
        )
        return True

    @action
    def show_price_list(self) -> None:
        self._print_services()

    @action
    def add_service(self) -> None:
        print("Нова послуга (0 — скасувати)")
        name = ask("Назва", validate_service_name)
        price = ask("Ціна, грн", validate_price)
        days = ask("Тривалість, днів (1–30)", validate_duration)
        service = self.app.add_service(name, price, days)
        print(f"Послугу додано: {service}")

    @action
    def edit_service(self) -> None:
        service = self.app.get_service(ask_int("ID послуги (0 — скасувати)"))
        print(f"Поточні дані: {service}")
        print("Нові дані (ціна в уже оформлених замовленнях не зміниться):")
        name = ask_optional("Назва", validate_service_name)
        price = ask_optional("Ціна, грн", validate_price)
        days = ask_optional("Тривалість, днів (1–30)", validate_duration)
        if name is None and price is None and days is None:
            print("Змін не внесено.")
            return
        service = self.app.update_service(service.id, name, price, days)
        print(f"Послугу оновлено: {service}")

    @action
    def toggle_service(self) -> None:
        service = self.app.get_service(ask_int("ID послуги (0 — скасувати)"))
        print(f"Послуга: {service}")
        if service.is_active:
            question = "Деактивувати послугу? Вона зникне з вибору для нових замовлень"
        else:
            question = "Активувати послугу знову?"
        if not ask_yes_no(question):
            print("Змін не внесено.")
            return
        service = self.app.set_service_active(service.id, not service.is_active)
        print(f"Готово: {service}")

    @action
    def delete_service(self) -> None:
        service = self.app.check_service_deletable(ask_int("ID послуги (0 — скасувати)"))  # BR-11
        print(f"Послуга: {service}")
        if not ask_yes_no("Видалити послугу з прайс-листа?"):
            print("Видалення скасовано.")
            return
        self.app.delete_service(service.id)
        print(f"Послугу «{service.name}» видалено.")

    @action
    def search_services(self) -> None:
        print("Пошук послуг (0 — скасувати)")
        text = ask("Частина назви (Enter — усі послуги)", allow_empty=True)
        print("Стан: 1 — усі, 2 — лише активні, 3 — лише неактивні")
        state = ask_optional("Стан (номер)", lambda raw: parse_choice(raw, 3), hint="Enter — усі")
        active = {None: None, 0: None, 1: True, 2: False}[state]
        sort_by, descending = ask_sort(SERVICE_SORT_FIELDS, "name")
        services = self.app.search_services(text, active, sort_by, descending)
        print()
        if not services:
            print("Послуг за заданими умовами не знайдено.")
            return
        print_table(
            ["ID", "Назва", "Ціна, грн", "Днів", "Стан"],
            [[s.id, s.name, s.base_price, s.duration_days,
              "активна" if s.is_active else "неактивна"] for s in services],
        )
        print(f"\nЗнайдено послуг: {len(services)}")

    def price_list_menu(self) -> None:
        run_menu("Прайс-лист послуг", [
            ("1", "Переглянути прайс-лист", self.show_price_list),
            ("2", "Додати послугу", self.add_service),
            ("3", "Редагувати послугу", self.edit_service),
            ("4", "Деактивувати / активувати послугу", self.toggle_service),
            ("5", "Видалити послугу", self.delete_service),
            ("6", "Пошук, фільтр і сортування послуг", self.search_services),
        ], exit_label="Назад")

    # ---------- Оформлення замовлення ----------

    def _choose_client(self):
        def find(raw: str):
            phone = normalize_phone(raw)
            return phone, self.app.find_client_by_phone(phone)

        phone, client = ask("Телефон клієнта", find)
        if client:
            print(f"Клієнт: {client.full_name}. Видано замовлень: {client.issued_orders_count()}"
                  + (f" — постійний клієнт, знижка {REGULAR_CLIENT.percent} %"
                     if client.is_regular() else ""))
            return client
        print("Клієнта з таким телефоном немає в базі.")
        if not ask_yes_no("Зареєструвати нового клієнта?"):
            raise Cancelled
        full_name = ask("ПІБ", validate_full_name)
        print("Нового клієнта буде зареєстровано разом із підтвердженням замовлення.")
        return Client(full_name, phone)          # ще без id: INSERT виконає save_order

    def _ask_material(self) -> Material:
        materials = list(Material)
        for i, m in enumerate(materials, start=1):
            print(f"   {i}. {m.label} (×{m.coefficient})")

        return ask("Матеріал (номер)", lambda raw: materials[parse_choice(raw, len(materials))])  # E-11

    def _ask_services(self, item: OrderItem) -> None:
        all_services = {s.id: s for s in self.app.list_services()}

        def to_services(raw: str):
            parts = [p.strip() for p in raw.replace(";", ",").split(",") if p.strip()]
            if not parts:
                raise ValidationError("Введіть ID послуг через кому, наприклад: 1, 5.")
            try:
                ids = [parse_number(p) for p in parts]
            except ValidationError:
                raise ValidationError("Введіть ID послуг через кому, наприклад: 1, 5.") from None
            chosen = []
            for service_id in ids:
                service = all_services.get(service_id)
                if service is None:
                    raise ValidationError(f"Послугу #{service_id} не знайдено.")              # E-07
                if not service.is_available():
                    raise ValidationError(f"Послуга «{service.name}» неактивна і недоступна для замовлення.")  # E-10
                if service in chosen:
                    raise ValidationError(f"Послугу «{service.name}» вже додано до цієї речі.")  # E-09
                chosen.append(service)
            return chosen

        for service in ask("ID послуг через кому", to_services):
            item.add_service(service)

    def _ask_item(self) -> OrderItem:
        item_type = ask("Тип виробу (пальто, сукня…)", validate_item_type)
        material = self._ask_material()
        color = ask("Колір", validate_color)
        defects = ask("Дефекти (Enter — немає)", validate_defects, allow_empty=True)
        item = OrderItem(item_type, material, color, defects)
        self._print_services(only_active=True)
        self._ask_services(item)
        return item

    @action
    def create_order(self) -> None:
        if not self.app.list_services(only_active=True):
            print("Немає активних послуг. Спочатку додайте послуги в прайс-лист.")
            return
        print("Оформлення замовлення (0 — скасувати)")
        client = self._choose_client()
        order = self.app.new_order(client)

        while True:
            print(f"\nРіч №{len(order.items) + 1}")
            item = self._ask_item()
            order.add_item(item)
            print(f"Додано: {item}")
            if not ask_yes_no("Додати ще одну річ?"):
                break

        order.set_urgent(ask_yes_no(f"Термінове виконання ({URGENT.note()})?"))

        print("\nПеревірте замовлення:")
        for i, item in enumerate(order.items, start=1):
            print(f"  {i}. {item}")
        print_totals(order)
        print(f"  {'Дата готовності:':<18}{fmt_date(order.ready_date)}")

        if not ask_yes_no("Підтвердити замовлення?"):
            print("Замовлення не збережено.")
            return
        is_new_client = client.id is None
        number = self.app.save_order(order)
        if is_new_client:
            print(f"\nКлієнта зареєстровано. ID: {client.id}")
        print(f"\nЗамовлення прийнято. Номер квитанції: {number}")
        print(f"Статус: {order.status.label}. Готовність: {fmt_date(order.ready_date)}. "
              f"До сплати при видачі: {order.total_price} грн")

    # ---------- Зміна складу замовлення ----------

    def _print_items_with_ids(self, order: Order) -> None:
        for item in order.items:
            print(f"  [ID {item.id}] {item}")
        print_totals(order)
        print(f"  {'Дата готовності:':<18}{fmt_date(order.ready_date)}")

    @action
    def add_order_item(self, number: int) -> None:
        print("Нова річ (0 — скасувати)")
        order = self.app.add_item_to_order(number, self._ask_item())
        print("\nРіч додано. Оновлене замовлення:")
        self._print_items_with_ids(order)

    @action
    def remove_order_item(self, number: int) -> None:
        order = self.app.get_order(number)
        self._print_items_with_ids(order)
        item_id = ask_int("ID речі для видалення (0 — скасувати)")
        if not any(i.id == item_id for i in order.items):
            print(f"Речі #{item_id} немає в замовленні №{number}.")
            return
        if not ask_yes_no("Видалити річ із замовлення?"):
            print("Видалення скасовано.")
            return
        order = self.app.remove_item_from_order(number, item_id)
        print("\nРіч видалено. Оновлене замовлення:")
        self._print_items_with_ids(order)

    @action
    def change_urgency(self, number: int) -> None:
        order = self.app.get_order(number)
        state = "термінове" if order.is_urgent else "звичайне"
        if not ask_yes_no(f"Зараз замовлення {state}. Змінити?"):
            print("Змін не внесено.")
            return
        order = self.app.set_order_urgent(number, not order.is_urgent)
        print("\nОновлене замовлення:")
        self._print_items_with_ids(order)

    def _pick_editable_order(self) -> int | None:
        """Знаходить замовлення за номером і перевіряє, що його склад можна змінювати."""
        try:
            number = ask_int("Номер замовлення (0 — скасувати)")
            order = self.app.get_order(number)
        except Cancelled:
            print("Дію скасовано.")
        except BusinessRuleError as error:
            print(f"Помилка: {error}")
        except DatabaseError as error:
            print(error)
        else:
            print()
            print_order_details(order)
            if order.is_editable():
                return number
            print(f"\nСклад можна змінювати лише для прийнятого замовлення. "   # E-15
                  f"Поточний статус: {order.status.label}.")
        pause()
        return None

    def edit_order(self) -> None:
        number = self._pick_editable_order()
        if number is None:
            return
        run_menu(f"Зміна замовлення №{number}", [
            ("1", "Додати річ", lambda: self.add_order_item(number)),
            ("2", "Видалити річ", lambda: self.remove_order_item(number)),
            ("3", "Змінити терміновість", lambda: self.change_urgency(number)),
        ], exit_label="Назад")

    # ---------- Контроль статусів (основний бізнес-процес) ----------

    def _print_order_short(self, order: Order) -> None:
        print(f"Замовлення №{order.number}: {order.client.full_name}, {order.client.phone}")
        print(f"  Речей: {len(order.items)} | Сума: {order.total_price} грн | "
              f"Готовність: {fmt_date(order.ready_date)}"
              + (" (термінове)" if order.is_urgent else ""))
        print(f"  Поточний статус: {order.status.label}")

    @action
    def change_status(self) -> None:
        number = ask_int("Номер замовлення (0 — скасувати)")
        order = self.app.get_order(number)
        print()
        self._print_order_short(order)
        options = self.app.next_statuses(order)
        if not options:
            hint = {
                OrderStatus.READY: "Замовлення готове: оформіть видачу через пункт «Видати замовлення клієнту».",
                OrderStatus.ISSUED: "Замовлення вже видано, його статус змінювати не можна.",
                OrderStatus.CANCELLED: "Замовлення скасовано, його статус змінювати не можна.",
            }[order.status]
            print(hint)
            return
        print("Можливі переходи:")
        for i, status in enumerate(options, start=1):
            event = TRANSITION_EVENTS[(order.status, status)]
            print(f"   {i}. {event} ({order.status.label} → {status.label})")

        new_status = options[0] if len(options) == 1 else ask(
            "Новий статус (номер)", lambda raw: options[parse_choice(raw, len(options))])
        if not ask_yes_no(f"Змінити статус на «{new_status.label}»?"):
            print("Змін не внесено.")
            return
        order = self.app.change_order_status(number, new_status)
        print(f"Статус замовлення №{number}: {order.status.label}.")
        print_status_history(self.app.get_status_history(number))

    @action
    def cancel_order(self) -> None:
        number = ask_int("Номер замовлення (0 — скасувати)")
        order = self.app.get_order(number)
        print()
        self._print_order_short(order)
        if order.status is not OrderStatus.ACCEPTED:          # BR-09, E-13
            print("Скасувати можна лише прийняте замовлення, поки речі не передані в обробку.")
            return
        reason = ask("Причина скасування (Enter — без причини)",
                     lambda raw: optional_text(raw, "Причина", MAX_COMMENT_LENGTH), allow_empty=True)
        if not ask_yes_no("Скасувати замовлення? Цю дію не можна відмінити"):
            print("Замовлення не скасовано.")
            return
        self.app.cancel_order(number, reason)
        print(f"Замовлення №{number} скасовано.")

    # ---------- Завершення процесу: видача ----------

    @action
    def issue_order(self) -> None:
        number = ask_int("Номер замовлення (0 — скасувати)")
        order = self.app.get_order(number)
        print()
        self._print_order_short(order)

        # перевірка, чи можна завершити, ще до запиту оплати (BR-13, E-14)
        if order.status is OrderStatus.ISSUED:
            print(f"Замовлення вже видано {fmt_date(order.issued_at)}. Повторна видача неможлива.")
            return
        if order.status is OrderStatus.CANCELLED:
            print("Замовлення скасовано, видати його неможливо.")
            return
        if order.status is not OrderStatus.READY:
            print(f"Замовлення ще не готове (статус «{order.status.label}»). "
                  f"Планова дата готовності: {fmt_date(order.ready_date)}.")
            return

        print("\nРечі до видачі:")
        for i, item in enumerate(order.items, start=1):
            print(f"  {i}. {item}")
        print_totals(order)

        methods = list(PaymentMethod)
        for i, m in enumerate(methods, start=1):
            print(f"   {i}. {m.label}")

        method = ask("Спосіб оплати (номер)", lambda raw: methods[parse_choice(raw, len(methods))])

        if not ask_yes_no(f"Оплату {order.total_price} грн отримано повністю?"):
            print("Оплату не підтверджено. Замовлення не видано, статус залишається «Готово».")
            return
        order, became_regular = self.app.issue_order(number, method)
        print(f"\nЗамовлення №{number} видано {fmt_date(order.issued_at)}. "
              f"Оплачено: {order.total_price} грн ({method.label.lower()}).")
        if became_regular:
            print(f"Клієнт {order.client.full_name} став постійним: "
                  f"на наступні замовлення діє знижка {REGULAR_CLIENT.percent} %.")

    # ---------- Контроль прострочених ----------

    @action
    def list_overdue(self) -> None:
        overdue = self.app.list_overdue_orders()
        if not overdue:
            print("Прострочених замовлень немає.")
            return
        print_table(
            ["№", "Клієнт", "Телефон", "Статус", "Готовність", "Прострочено, дн."],
            [[o.number, o.client.full_name, o.client.phone, o.status.label,
              fmt_date(o.ready_date), days] for o, days in overdue],
        )
        print(f"\nУсього прострочених: {len(overdue)}")

    # ---------- Перегляд замовлень ----------

    @action
    def list_orders(self) -> None:
        orders = self.app.list_orders()
        if not orders:
            print("Список замовлень порожній.")
            return
        print_table(
            ["№", "Прийнято", "Клієнт", "Телефон", "Статус", "Сума, грн", "Готовність"],
            [[o.number, fmt_date(o.accepted_at), o.client.full_name, o.client.phone,
              o.status.label + (" (терм.)" if o.is_urgent else ""), o.total_price,
              fmt_date(o.ready_date)] for o in orders],
        )
        print(f"\nУсього замовлень: {len(orders)}")

    @action
    def show_order(self) -> None:
        number = ask_int("Номер замовлення (0 — скасувати)")
        print()
        print_order_details(self.app.get_order(number))
        payment = self.app.get_payment(number)
        if payment:
            print(f"  Оплата:          {money(Decimal(str(payment['amount'])))} грн, "
                  f"{PaymentMethod[payment['method']].label.lower()}, "
                  f"{payment['paid_at'].replace('T', ' ')}")
        print_status_history(self.app.get_status_history(number))

    def _run_order_search(self, flt: OrderFilter, ask_order: bool = True) -> None:
        if ask_order:
            flt.sort_by, flt.descending = ask_sort(ORDER_SORT_FIELDS, flt.sort_by)
        results = self.app.search_orders(flt)
        print()
        print_order_results(results, flt.describe())

    @action
    def filter_by_status(self) -> None:
        print("Фільтр замовлень за статусом (0 — скасувати)")
        self._run_order_search(OrderFilter(statuses=ask_statuses()))

    @action
    def filter_by_client(self) -> None:
        print("Пошук замовлень клієнта без урахування регістру (0 — скасувати)")
        self._run_order_search(OrderFilter(client_text=ask("Частина ПІБ або телефону")))

    @action
    def filter_by_item(self) -> None:
        print("Пошук замовлень за річчю: тип виробу, колір або дефекти (0 — скасувати)")
        self._run_order_search(OrderFilter(item_text=ask("Текст для пошуку")))

    @action
    def sort_orders(self) -> None:
        print("Сортування всіх замовлень (0 — скасувати)")
        self._run_order_search(OrderFilter())

    @action
    def advanced_search(self) -> None:
        print("Розширений пошук: заповніть потрібні умови, Enter — без обмеження (0 — скасувати)")
        flt = OrderFilter()
        flt.client_text = ask("Клієнт (частина ПІБ або телефону)", allow_empty=True)
        flt.item_text = ask("Річ (тип, колір, дефекти)", allow_empty=True)
        if ask_yes_no("Обмежити за статусом?"):
            flt.statuses = ask_statuses()
        flt.date_from = ask_optional("Прийнято від (дд.мм.рррр)", parse_date, hint="Enter — без обмеження")

        def date_to(raw: str) -> date:
            value = parse_date(raw)
            if flt.date_from and value < flt.date_from:
                raise ValidationError("Кінцева дата не може бути ранішою за початкову.")
            return value
        flt.date_to = ask_optional("Прийнято до (дд.мм.рррр)", date_to, hint="Enter — без обмеження")
        flt.urgent_only = ask_yes_no("Лише термінові?")
        flt.overdue_only = ask_yes_no("Лише прострочені?")
        self._run_order_search(flt)

    def orders_view_menu(self) -> None:
        run_menu("Перегляд і пошук замовлень", [
            ("1", "Усі замовлення", self.list_orders),
            ("2", "Знайти замовлення за номером", self.show_order),
            ("3", "Фільтр за статусом", self.filter_by_status),
            ("4", "Пошук за клієнтом (ПІБ / телефон)", self.filter_by_client),
            ("5", "Пошук за річчю (тип, колір, дефекти)", self.filter_by_item),
            ("6", "Сортування списку замовлень", self.sort_orders),
            ("7", "Розширений пошук (кілька умов)", self.advanced_search),
        ], exit_label="Назад")

    # ---------- Головне меню ----------

    def run(self) -> None:
        run_menu("Головне меню", [
            ("1", "Клієнти", self.clients_menu),
            ("2", "Прайс-лист послуг", self.price_list_menu),
            ("3", "Оформити замовлення", self.create_order),
            ("4", "Перегляд і пошук замовлень", self.orders_view_menu),
            ("5", "Змінити склад замовлення", self.edit_order),
            ("6", "Змінити статус замовлення", self.change_status),
            ("7", "Скасувати замовлення", self.cancel_order),
            ("8", "Видати замовлення клієнту", self.issue_order),
            ("9", "Прострочені замовлення", self.list_overdue),
        ], exit_label="Вихід")


def print_header() -> None:
    print("=" * 50)
    print(f" {APP_NAME}")
    print(f" Варіант № {VARIANT}")
    print("=" * 50)


def main() -> None:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--db", default=None,
                        help="файл бази даних (за замовчуванням chemclean.db; демо: demo.db)")
    args = parser.parse_args()
    print_header()
    try:
        db = Database(args.db) if args.db else Database()
        db.initialize()        # створює таблиці лише за першого запуску (FR-29)
    except DatabaseError as error:
        print(error)
        return
    print("Програму успішно запущено." + (f" База даних: {args.db}" if args.db else ""))
    try:
        ConsoleApp(DryCleaningService(db)).run()
    except (KeyboardInterrupt, EOFError):
        # Ctrl+C / Ctrl+Z: завершуємо без трасування помилки (E-20)
        print()
    finally:
        db.close()
    print("Роботу програми завершено. До побачення!")


if __name__ == "__main__":
    main()
