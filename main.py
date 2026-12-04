"""Точка входу: запуск програми та консольне меню.

Система управління послугами хімчистки (варіант 12).
Модуль відповідає лише за введення й виведення: перевірку правил виконують
models.py і services.py, роботу з SQLite — database.py.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from functools import wraps

from database import Database, DatabaseError
from models import (
    REGULAR_DISCOUNT,
    URGENT_MARKUP,
    BusinessRuleError,
    Material,
    Order,
    OrderItem,
    ValidationError,
    money,
    normalize_phone,
    validate_duration,
    validate_full_name,
    validate_price,
)
from services import DryCleaningService

APP_NAME = "Система управління послугами хімчистки"
VARIANT = 12

NOT_IMPLEMENTED_MESSAGE = "Функція буде реалізована пізніше."
CANCEL_WORD = "0"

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


def ask_int(prompt: str) -> int:
    def to_int(raw: str) -> int:
        if not raw.isdigit():
            raise ValidationError("Введіть ціле додатне число.")
        return int(raw)
    return ask(prompt, to_int)


def ask_yes_no(prompt: str) -> bool:
    """Підтвердження «так/ні». Інші відповіді — повторний запит (E-18)."""
    while True:
        answer = input(f"{prompt} (так/ні): ").strip().casefold()
        if answer in ("так", "т", "yes", "y"):
            return True
        if answer in ("ні", "н", "no", "n"):
            return False
        print("  Введіть «так» або «ні».")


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


def print_totals(order: Order) -> None:
    items_sum = money(sum((item.price for item in order.items), Decimal("0")))
    print(f"  {'Сума за речі:':<17}{items_sum} грн")
    if order.is_urgent:
        markup = money(items_sum * (URGENT_MARKUP - 1))
        print(f"  {'Терміновість:':<17}+{markup} грн (+50 %)")
    if order.discount:
        print(f"  {'Знижка:':<17}-{order.discount} грн ({int(REGULAR_DISCOUNT * 100)} %, постійний клієнт)")
    print(f"  {'ДО СПЛАТИ:':<17}{order.total_price} грн")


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
            print(f"Помилка бази даних: {error}")
        pause()
    return wrapper


@action
def not_implemented() -> None:
    """Тимчасовий обробник для ще не реалізованих функцій."""
    print(NOT_IMPLEMENTED_MESSAGE)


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

    def clients_menu(self) -> None:
        run_menu("Клієнти", [
            ("1", "Зареєструвати клієнта", self.register_client),
            ("2", "Переглянути всіх клієнтів", self.list_clients),
            ("3", "Знайти клієнта (телефон / ПІБ)", not_implemented),
            ("4", "Редагувати клієнта", not_implemented),
            ("5", "Видалити клієнта", not_implemented),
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
        name = ask("Назва")
        price = ask("Ціна, грн", validate_price)
        days = ask("Тривалість, днів (1–30)", validate_duration)
        service = self.app.add_service(name, price, days)
        print(f"Послугу додано: {service}")

    def price_list_menu(self) -> None:
        run_menu("Прайс-лист послуг", [
            ("1", "Переглянути прайс-лист", self.show_price_list),
            ("2", "Додати послугу", self.add_service),
            ("3", "Редагувати послугу", not_implemented),
            ("4", "Деактивувати / активувати послугу", not_implemented),
        ], exit_label="Назад")

    # ---------- Оформлення замовлення ----------

    def _choose_client(self):
        def find(raw: str):
            phone = normalize_phone(raw)
            return phone, self.app.find_client_by_phone(phone)

        phone, client = ask("Телефон клієнта", find)
        if client:
            print(f"Клієнт: {client.full_name}. Видано замовлень: {client.issued_orders_count()}"
                  + (" — постійний клієнт, знижка 5 %" if client.is_regular() else ""))
            return client
        print("Клієнта з таким телефоном немає в базі.")
        if not ask_yes_no("Зареєструвати нового клієнта?"):
            raise Cancelled
        full_name = ask("ПІБ", validate_full_name)
        client = self.app.register_client(full_name, phone)
        print(f"Клієнта зареєстровано. ID: {client.id}")
        return client

    def _ask_material(self) -> Material:
        materials = list(Material)
        for i, m in enumerate(materials, start=1):
            print(f"   {i}. {m.label} (×{m.coefficient})")

        def to_material(raw: str) -> Material:
            if raw.isdigit() and 1 <= int(raw) <= len(materials):
                return materials[int(raw) - 1]
            raise ValidationError(f"Оберіть номер матеріалу від 1 до {len(materials)}.")  # E-11
        return ask("Матеріал (номер)", to_material)

    def _ask_services(self, item: OrderItem) -> None:
        all_services = {s.id: s for s in self.app.list_services()}

        def to_services(raw: str):
            parts = [p.strip() for p in raw.replace(";", ",").split(",") if p.strip()]
            if not parts or not all(p.isdigit() for p in parts):
                raise ValidationError("Введіть ID послуг через кому, наприклад: 1, 5.")
            chosen = []
            for service_id in map(int, parts):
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
        item_type = ask("Тип виробу (пальто, сукня…)")
        material = self._ask_material()
        color = ask("Колір")
        defects = ask("Дефекти (Enter — немає)", allow_empty=True)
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

        order.set_urgent(ask_yes_no("Термінове виконання (+50 %, удвічі швидше)?"))

        print("\nПеревірте замовлення:")
        for i, item in enumerate(order.items, start=1):
            print(f"  {i}. {item}")
        print_totals(order)
        print(f"  {'Дата готовності:':<17}{fmt_date(order.ready_date)}")

        if not ask_yes_no("Підтвердити замовлення?"):
            print("Замовлення не збережено.")
            return
        number = self.app.save_order(order)
        print(f"\nЗамовлення збережено. Номер квитанції: {number}")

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

    def orders_view_menu(self) -> None:
        run_menu("Перегляд і пошук замовлень", [
            ("1", "Усі замовлення", self.list_orders),
            ("2", "Знайти замовлення за номером", self.show_order),
            ("3", "Фільтр за статусом", not_implemented),
            ("4", "Фільтр за клієнтом", not_implemented),
            ("5", "Сортування списку замовлень", not_implemented),
        ], exit_label="Назад")

    # ---------- Головне меню ----------

    def run(self) -> None:
        run_menu("Головне меню", [
            ("1", "Клієнти", self.clients_menu),
            ("2", "Прайс-лист послуг", self.price_list_menu),
            ("3", "Оформити замовлення", self.create_order),
            ("4", "Перегляд і пошук замовлень", self.orders_view_menu),
            ("5", "Змінити статус замовлення", not_implemented),
            ("6", "Скасувати замовлення", not_implemented),
            ("7", "Видати замовлення клієнту", not_implemented),
            ("8", "Прострочені замовлення", not_implemented),
        ], exit_label="Вихід")


def print_header() -> None:
    print("=" * 50)
    print(f" {APP_NAME}")
    print(f" Варіант № {VARIANT}")
    print("=" * 50)


def main() -> None:
    print_header()
    try:
        db = Database()
        db.initialize()        # створює таблиці лише за першого запуску (FR-29)
    except DatabaseError as error:
        print(error)
        return
    print("Програму успішно запущено.")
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
