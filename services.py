"""Бізнес-логіка хімчистки.

Шари програми:
    main.py      — консольний інтерфейс (введення/виведення);
    services.py  — сценарії роботи: викликає models.py для правил
                   і database.py для збереження (SQL INSERT / SELECT / UPDATE);
    models.py    — сутності та бізнес-правила (без БД і без print);
    database.py  — SQLite (без бізнес-правил).
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from database import Database, like_pattern
from pricing import NO_DISCOUNT, REGULAR_CLIENT
from models import (
    BusinessRuleError,
    Client,
    Material,
    Order,
    OrderItem,
    OrderStatus,
    PaymentMethod,
    Service,
    ValidationError,
    money,
    normalize_phone,
)


class NotFoundError(BusinessRuleError):
    """Об'єкт із вказаним ідентифікатором не знайдено (E-07)."""


# ---------- Параметри пошуку, фільтрації та сортування (FR-05, FR-24, FR-25) ----------

# Дозволені поля сортування -> вираз ORDER BY. Значення від користувача
# ніколи не підставляються в SQL напряму: лише ключі з цього словника.
ORDER_SORT_FIELDS: dict[str, tuple[str, str]] = {
    "number":   ("номер замовлення",  "o.order_id"),
    "accepted": ("дата приймання",    "o.accepted_at"),
    "ready":    ("дата готовності",   "o.ready_date"),
    "total":    ("вартість",          "o.total_price"),
    "client":   ("ПІБ клієнта",       "c.full_name COLLATE UK"),
}
SERVICE_SORT_FIELDS: dict[str, tuple[str, str]] = {
    "name":     ("назва",             "name COLLATE UK"),
    "price":    ("ціна",              "base_price"),
    "duration": ("тривалість",        "duration_days"),
}
CLIENT_SORT_FIELDS: dict[str, tuple[str, str]] = {
    "name":     ("ПІБ",               "c.full_name COLLATE UK"),
    "registered": ("дата реєстрації", "c.registered_at"),
    "orders":   ("кількість замовлень", "orders_count"),
}


@dataclass
class OrderFilter:
    """Умови пошуку замовлень. Порожнє поле означає «без обмеження»."""

    number: int | None = None
    client_text: str = ""                 # частина ПІБ або телефону
    item_text: str = ""                   # частина типу виробу, кольору або дефектів
    statuses: list[OrderStatus] = field(default_factory=list)
    date_from: date | None = None         # дата приймання від (включно)
    date_to: date | None = None           # дата приймання до (включно)
    urgent_only: bool = False
    overdue_only: bool = False
    sort_by: str = "number"
    descending: bool = False

    def describe(self) -> str:
        parts = []
        if self.number is not None:
            parts.append(f"номер = {self.number}")
        if self.client_text:
            parts.append(f"клієнт містить «{self.client_text}»")
        if self.item_text:
            parts.append(f"річ містить «{self.item_text}»")
        if self.statuses:
            parts.append("статус: " + ", ".join(s.label for s in self.statuses))
        if self.date_from:
            parts.append(f"прийнято від {self.date_from:%d.%m.%Y}")
        if self.date_to:
            parts.append(f"прийнято до {self.date_to:%d.%m.%Y}")
        if self.urgent_only:
            parts.append("лише термінові")
        if self.overdue_only:
            parts.append("лише прострочені")
        direction = "за спаданням" if self.descending else "за зростанням"
        sort = f"сортування: {ORDER_SORT_FIELDS[self.sort_by][0]}, {direction}"
        return "; ".join(parts or ["усі замовлення"]) + f" | {sort}"


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


# ---------- Перетворення рядків БД -> об'єкти ----------

def _decimal(value) -> Decimal:
    return money(Decimal(str(value)))


def service_from_row(row: sqlite3.Row) -> Service:
    return Service(
        name=row["name"],
        base_price=_decimal(row["base_price"]),
        duration_days=row["duration_days"],
        is_active=bool(row["is_active"]),
        service_id=row["service_id"],
    )


def client_from_row(row: sqlite3.Row) -> Client:
    return Client(
        full_name=row["full_name"],
        phone=row["phone"],
        registered_at=date.fromisoformat(row["registered_at"]),
        client_id=row["client_id"],
    )


def order_from_row(row: sqlite3.Row, client: Client) -> Order:
    """Відновлює замовлення з рядка БД без перерахунку: ціни зафіксовані (BR-11)."""
    order = Order(
        client,
        is_urgent=bool(row["is_urgent"]),
        accepted_at=date.fromisoformat(row["accepted_at"]),
        number=row["order_id"],
        status=OrderStatus[row["status"]],
    )
    order.ready_date = date.fromisoformat(row["ready_date"])
    order.discount = _decimal(row["discount"])
    order.total_price = _decimal(row["total_price"])
    order.issued_at = date.fromisoformat(row["issued_at"]) if row["issued_at"] else None
    # знижку зафіксовано при оформленні; єдина політика з ненульовою знижкою — постійний клієнт
    order.discount_policy = REGULAR_CLIENT if order.discount else NO_DISCOUNT
    return order


class DryCleaningService:
    """Єдина точка доступу до операцій хімчистки для консольного меню."""

    def __init__(self, db: Database) -> None:
        self.db = db

    # ---------- Клієнти (FR-01, FR-02, BR-01) ----------

    def _load_client(self, row: sqlite3.Row) -> Client:
        """Клієнт разом із короткими даними його замовлень (потрібні для BR-05, BR-10)."""
        client = client_from_row(row)
        for order_row in self.db.fetch_all(
            "SELECT * FROM orders WHERE client_id = ? ORDER BY order_id", (client.id,)
        ):
            order_from_row(order_row, client)   # конструктор Order додає замовлення до client.orders
        return client

    def register_client(self, full_name: str, phone: str) -> Client:
        client = Client(full_name, phone)        # перевірка BR-01
        if self.db.fetch_one("SELECT 1 FROM clients WHERE phone = ?", (client.phone,)):
            raise ValidationError("Клієнт з таким телефоном уже існує.")   # E-04
        client.id = self.db.execute(
            "INSERT INTO clients (full_name, phone, registered_at) VALUES (?, ?, ?)",
            (client.full_name, client.phone, client.registered_at.isoformat()),
        )
        return client

    def list_clients(self) -> list[Client]:
        rows = self.db.fetch_all("SELECT * FROM clients ORDER BY client_id")
        return [self._load_client(r) for r in rows]

    def get_client(self, client_id: int) -> Client:
        row = self.db.fetch_one("SELECT * FROM clients WHERE client_id = ?", (client_id,))
        if row is None:
            raise NotFoundError(f"Клієнта #{client_id} не знайдено.")
        return self._load_client(row)

    def update_client(self, client_id: int, full_name: str | None = None,
                      phone: str | None = None) -> Client:
        """Змінює ПІБ і/або телефон клієнта (FR-03, BR-01)."""
        client = self.get_client(client_id)
        client.update(full_name, phone)
        if self.db.fetch_one(
            "SELECT 1 FROM clients WHERE phone = ? AND client_id <> ?", (client.phone, client.id)
        ):
            raise ValidationError("Клієнт з таким телефоном уже існує.")   # E-04
        self.db.execute(
            "UPDATE clients SET full_name = ?, phone = ? WHERE client_id = ?",
            (client.full_name, client.phone, client.id),
        )
        return client

    def check_client_deletable(self, client_id: int) -> Client:
        """Перевірка BR-10 до запиту підтвердження. Повертає клієнта."""
        client = self.get_client(client_id)
        active = client.active_orders()
        if active:
            numbers = ", ".join(f"№{o.number}" for o in active)
            raise BusinessRuleError(                                        # E-16
                f"Клієнта не можна видалити: активних замовлень — {len(active)} ({numbers})."
            )
        return client

    def delete_client(self, client_id: int) -> int:
        """Видаляє клієнта разом з історією закритих замовлень (FR-04, BR-10).

        Замовлення, речі та вибрані послуги видаляються каскадно
        (ON DELETE CASCADE). Повертає кількість видалених замовлень.
        """
        client = self.check_client_deletable(client_id)
        with self.db.transaction() as cur:
            cur.execute("DELETE FROM clients WHERE client_id = ?", (client.id,))
        return len(client.orders)

    def search_clients(self, text: str, sort_by: str = "name",
                       descending: bool = False) -> list[Client]:
        """Пошук клієнтів за частиною ПІБ (без урахування регістру) або телефону (FR-05).

        «петр» знайде «Петренко Іван»; «067 111» — телефон +380671112233.
        """
        text = " ".join(text.split())
        if not text:
            raise ValidationError("Введіть частину ПІБ або телефону.")
        if sort_by not in CLIENT_SORT_FIELDS:
            raise ValidationError("Невідоме поле сортування.")
        conditions, params = [], []
        digits = _digits(text)
        if any(ch.isalpha() for ch in text) or len(digits) < 3:
            conditions.append("UFOLD(c.full_name) LIKE ? ESCAPE '\\'")    # текст шукається буквально
            params.append(like_pattern(text))
        if len(digits) >= 3:
            conditions.append("c.phone LIKE ?")
            params.append(f"%{digits.lstrip('0') if digits.startswith('0') else digits}%")
        order_expr = CLIENT_SORT_FIELDS[sort_by][1]
        rows = self.db.fetch_all(
            f"""SELECT c.*, (SELECT COUNT(*) FROM orders o WHERE o.client_id = c.client_id) AS orders_count
                FROM clients AS c
                WHERE {' OR '.join(conditions)}
                ORDER BY {order_expr} {'DESC' if descending else 'ASC'}, c.client_id""",
            tuple(params),
        )
        return [self._load_client(r) for r in rows]

    def find_client_by_phone(self, phone: str) -> Client | None:
        row = self.db.fetch_one(
            "SELECT * FROM clients WHERE phone = ?", (normalize_phone(phone),)
        )
        return self._load_client(row) if row else None

    # ---------- Прайс-лист (FR-06 – FR-09, BR-02, BR-11) ----------

    def list_services(self, only_active: bool = False) -> list[Service]:
        sql = "SELECT * FROM services"
        if only_active:
            sql += " WHERE is_active = 1"
        sql += " ORDER BY service_id"
        return [service_from_row(r) for r in self.db.fetch_all(sql)]

    def search_services(self, text: str = "", active: bool | None = None,
                        sort_by: str = "name", descending: bool = False) -> list[Service]:
        """Пошук послуг за частиною назви, фільтр активності, сортування (SQL)."""
        if sort_by not in SERVICE_SORT_FIELDS:
            raise ValidationError("Невідоме поле сортування.")
        conditions, params = [], []
        text = " ".join(text.split())
        if text:
            conditions.append("UFOLD(name) LIKE ? ESCAPE '\\'")
            params.append(like_pattern(text))
        if active is not None:
            conditions.append("is_active = ?")
            params.append(int(active))
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        order_expr = SERVICE_SORT_FIELDS[sort_by][1]
        rows = self.db.fetch_all(
            f"SELECT * FROM services {where} "
            f"ORDER BY {order_expr} {'DESC' if descending else 'ASC'}, service_id",
            tuple(params),
        )
        return [service_from_row(r) for r in rows]

    def get_service(self, service_id: int) -> Service:
        row = self.db.fetch_one("SELECT * FROM services WHERE service_id = ?", (service_id,))
        if row is None:
            raise NotFoundError(f"Послугу #{service_id} не знайдено.")      # E-07
        return service_from_row(row)

    def _ensure_unique_name(self, name: str, except_id: int | None = None) -> None:
        # Порівняння в Python: NOCASE у SQLite не враховує регістр лише для латиниці
        wanted = name.casefold()
        rows = self.db.fetch_all("SELECT service_id, name FROM services")
        if any(r["name"].casefold() == wanted and r["service_id"] != except_id for r in rows):
            raise ValidationError("Послуга з такою назвою вже є в прайс-листі.")  # E-06

    def add_service(self, name: str, base_price, duration_days) -> Service:
        service = Service(name, base_price, duration_days)   # перевірка BR-02
        self._ensure_unique_name(service.name)
        service.id = self.db.execute(
            "INSERT INTO services (name, base_price, duration_days, is_active) VALUES (?, ?, ?, 1)",
            (service.name, str(service.base_price), service.duration_days),
        )
        return service

    def update_service(self, service_id: int, name=None, base_price=None, duration_days=None) -> Service:
        service = self.get_service(service_id)
        service.update(name, base_price, duration_days)
        self._ensure_unique_name(service.name, except_id=service.id)
        self.db.execute(
            "UPDATE services SET name = ?, base_price = ?, duration_days = ? WHERE service_id = ?",
            (service.name, str(service.base_price), service.duration_days, service.id),
        )
        return service

    def set_service_active(self, service_id: int, active: bool) -> Service:
        service = self.get_service(service_id)
        service.activate() if active else service.deactivate()
        self.db.execute(
            "UPDATE services SET is_active = ? WHERE service_id = ?",
            (int(service.is_active), service.id),
        )
        return service

    def service_usage_count(self, service_id: int) -> int:
        row = self.db.fetch_one(
            "SELECT COUNT(*) AS n FROM order_item_services WHERE service_id = ?", (service_id,)
        )
        return row["n"]

    def check_service_deletable(self, service_id: int) -> Service:
        service = self.get_service(service_id)
        used = self.service_usage_count(service.id)
        if used:
            raise BusinessRuleError(                                        # E-17, BR-11
                f"Послуга «{service.name}» використовується в замовленнях (записів: {used}), "
                "тому її не можна видалити. Деактивуйте її замість видалення."
            )
        return service

    def delete_service(self, service_id: int) -> Service:
        """Видаляє послугу, яка ще не використовувалась у жодному замовленні (BR-11)."""
        service = self.check_service_deletable(service_id)
        with self.db.transaction() as cur:
            cur.execute("DELETE FROM services WHERE service_id = ?", (service.id,))
        return service

    # ---------- Замовлення (FR-11 – FR-16, FR-23, FR-27) ----------

    def new_order(self, client: Client, is_urgent: bool = False) -> Order:
        """Чернетка замовлення: ще не збережена, без номера."""
        return Order(client, is_urgent=is_urgent)

    def save_order(self, order: Order) -> int:
        """Основний бізнес-процес, крок 1: приймання замовлення (docs/business-process.md).

        Однією транзакцією виконується:
          1) INSERT clients — якщо клієнт новий (ще не має id);
          2) INSERT orders — замовлення зі статусом «Прийнято»;
          3) INSERT order_items і order_item_services — речі та послуги з фіксацією цін;
          4) INSERT order_status_history — перший запис історії статусів.
        Якщо будь-яка перевірка чи INSERT не вдасться, не зберігається нічого (E-19).
        """
        if order.number is not None:
            raise BusinessRuleError("Замовлення вже збережене.")
        order.validate()        # BR-07
        order.recalculate()     # BR-03 – BR-06

        client = order.client
        with self.db.transaction() as cur:
            # --- повторна перевірка обмежень безпосередньо перед записом ---
            if client.id is None:
                cur.execute("SELECT 1 FROM clients WHERE phone = ?", (client.phone,))
                if cur.fetchone():
                    raise ValidationError("Клієнт з таким телефоном уже існує.")    # E-04
            else:
                cur.execute("SELECT 1 FROM clients WHERE client_id = ?", (client.id,))
                if cur.fetchone() is None:
                    raise NotFoundError(f"Клієнта #{client.id} не знайдено.")
            for item in order.items:
                for service in item.services:
                    cur.execute("SELECT is_active FROM services WHERE service_id = ?", (service.id,))
                    row = cur.fetchone()
                    if row is None or not row["is_active"]:
                        raise BusinessRuleError(                                     # E-10
                            f"Послуга «{service.name}» більше недоступна для замовлення."
                        )

            # --- запис у пов'язані таблиці ---
            client_id = client.id
            if client_id is None:
                cur.execute(
                    "INSERT INTO clients (full_name, phone, registered_at) VALUES (?, ?, ?)",
                    (client.full_name, client.phone, client.registered_at.isoformat()),
                )
                client_id = cur.lastrowid
            cur.execute(
                """INSERT INTO orders (client_id, accepted_at, ready_date, is_urgent,
                                       discount, total_price, status, issued_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, NULL)""",
                (client_id, order.accepted_at.isoformat(), order.ready_date.isoformat(),
                 int(order.is_urgent), str(order.discount), str(order.total_price),
                 order.status.name),
            )
            order_id = cur.lastrowid
            item_ids = [self._insert_item(cur, order_id, item) for item in order.items]
            self._add_history(cur, order_id, order.status, "Замовлення прийнято")
        # ідентифікатори присвоюємо лише після успішного commit
        client.id = client_id
        order.number = order_id
        for item, item_id in zip(order.items, item_ids):
            item.id = item_id
        return order_id

    # ---------- Статуси замовлення (FR-20, FR-21, BR-08, BR-09) ----------

    @staticmethod
    def _add_history(cur: sqlite3.Cursor, order_id: int, status: OrderStatus,
                     comment: str | None = None) -> None:
        cur.execute(
            """INSERT INTO order_status_history (order_id, status, changed_at, comment)
               VALUES (?, ?, ?, ?)""",
            (order_id, status.name, datetime.now().isoformat(timespec="seconds"), comment),
        )

    def _save_status(self, order: Order, old_status: OrderStatus, comment: str) -> None:
        """UPDATE orders + INSERT order_status_history в одній транзакції.

        Умова «AND status = ?» гарантує, що статус змінюється саме з того,
        який бачив користувач; інакше зміна відкочується.
        """
        with self.db.transaction() as cur:
            cur.execute(
                "UPDATE orders SET status = ?, issued_at = ? WHERE order_id = ? AND status = ?",
                (order.status.name, order.issued_at.isoformat() if order.issued_at else None,
                 order.number, old_status.name),
            )
            if cur.rowcount != 1:
                raise BusinessRuleError("Статус замовлення вже змінено. Оновіть дані й повторіть.")
            self._add_history(cur, order.number, order.status, comment)

    def next_statuses(self, order: Order) -> list[OrderStatus]:
        """Статуси, на які можна перейти через пункт «Змінити статус».

        «Видано» і «Скасовано» мають окремі операції (видача з оплатою, скасування).
        """
        return [s for s in OrderStatus
                if order.can_change_to(s) and s not in (OrderStatus.ISSUED, OrderStatus.CANCELLED)]

    def change_order_status(self, number: int, new_status: OrderStatus) -> Order:
        order = self.get_order(number)
        if new_status in (OrderStatus.ISSUED, OrderStatus.CANCELLED):
            raise BusinessRuleError(
                "Для видачі та скасування використовуйте окремі пункти меню."
            )
        old_status = order.status
        order.change_status(new_status)               # BR-08, E-12
        comment = {
            OrderStatus.IN_PROGRESS: "Речі передано в обробку",
            OrderStatus.READY: "Обробку завершено, речі чекають на клієнта",
        }.get(new_status)
        self._save_status(order, old_status, comment)
        return order

    def cancel_order(self, number: int, reason: str = "") -> Order:
        order = self.get_order(number)
        old_status = order.status
        order.cancel()                                # BR-09, E-13
        self._save_status(order, old_status, f"Скасовано: {reason}" if reason else "Скасовано")
        return order

    # ---------- Завершення процесу: видача (FR-22, BR-13) ----------

    def issue_order(self, number: int, method: PaymentMethod) -> tuple[Order, bool]:
        """Видає готове замовлення клієнту після підтвердження оплати.

        Однією транзакцією:
          UPDATE orders (статус «Видано», дата видачі) — лише якщо статус ще «Готово»;
          INSERT payments (сума, спосіб, час) — UNIQUE(order_id) не дає оплатити двічі;
          INSERT order_status_history.
        Повертає (замовлення, чи став клієнт постійним після цієї видачі).
        """
        order = self.get_order(number)
        if order.status is OrderStatus.ISSUED:                                 # повторне завершення
            raise BusinessRuleError(
                f"Замовлення №{number} вже видано {order.issued_at:%d.%m.%Y}. Повторна видача неможлива."
            )
        was_regular = order.client.is_regular()
        order.issue(payment_confirmed=True)                                    # BR-13, E-14
        paid_at = datetime.now().isoformat(timespec="seconds")
        with self.db.transaction() as cur:
            cur.execute(
                """UPDATE orders SET status = 'ISSUED', issued_at = ?
                   WHERE order_id = ? AND status = 'READY'""",
                (order.issued_at.isoformat(), order.number),
            )
            if cur.rowcount != 1:
                raise BusinessRuleError("Статус замовлення вже змінено. Видачу не виконано.")
            cur.execute(
                "INSERT INTO payments (order_id, amount, method, paid_at) VALUES (?, ?, ?, ?)",
                (order.number, str(order.total_price), method.name, paid_at),
            )
            self._add_history(
                cur, order.number, OrderStatus.ISSUED,
                f"Видано клієнту. Оплата: {method.label.lower()}, {order.total_price} грн",
            )
        became_regular = not was_regular and order.client.is_regular()
        return order, became_regular

    def get_payment(self, number: int) -> sqlite3.Row | None:
        return self.db.fetch_one("SELECT * FROM payments WHERE order_id = ?", (number,))

    # ---------- Контроль прострочених замовлень (FR-26, BR-12) ----------

    def list_overdue_orders(self, today: date | None = None) -> list[tuple[Order, int]]:
        """Замовлення «Прийнято»/«В роботі» з минулою датою готовності та дні прострочення."""
        today = today or date.today()
        rows = self.db.fetch_all(
            """SELECT o.*, c.full_name, c.phone, c.registered_at
               FROM orders AS o JOIN clients AS c ON c.client_id = o.client_id
               WHERE o.status IN ('ACCEPTED', 'IN_PROGRESS') AND o.ready_date < ?
               ORDER BY o.ready_date, o.order_id""",
            (today.isoformat(),),
        )
        result = []
        for row in rows:
            order = order_from_row(row, client_from_row(row))
            result.append((order, (today - order.ready_date).days))
        return result

    def get_status_history(self, number: int) -> list[sqlite3.Row]:
        return self.db.fetch_all(
            "SELECT * FROM order_status_history WHERE order_id = ? ORDER BY history_id",
            (number,),
        )

    @staticmethod
    def _insert_item(cur: sqlite3.Cursor, order_id: int, item: OrderItem) -> int:
        """INSERT речі та її послуг (зі збереженою ціною, BR-11). Повертає id речі."""
        cur.execute(
            """INSERT INTO order_items (order_id, item_type, material, color, defects, price)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (order_id, item.item_type, item.material.name, item.color,
             item.defects or None, str(item.price)),
        )
        item_id = cur.lastrowid
        cur.executemany(
            "INSERT INTO order_item_services (item_id, service_id, price_snapshot) VALUES (?, ?, ?)",
            [(item_id, service.id, str(price)) for service, price in item.services.items()],
        )
        return item_id

    @staticmethod
    def _update_order_totals(cur: sqlite3.Cursor, order: Order) -> None:
        cur.execute(
            """UPDATE orders SET is_urgent = ?, discount = ?, total_price = ?, ready_date = ?
               WHERE order_id = ?""",
            (int(order.is_urgent), str(order.discount), str(order.total_price),
             order.ready_date.isoformat(), order.number),
        )

    # ---------- Зміна складу замовлення (FR-17, BR-07) ----------

    def add_item_to_order(self, number: int, item: OrderItem) -> Order:
        order = self.get_order(number)
        order.add_item(item)              # перевірка статусу «Прийнято», ліміт 20 речей
        with self.db.transaction() as cur:
            item_id = self._insert_item(cur, order.number, item)
            self._update_order_totals(cur, order)
        item.id = item_id
        return order

    def remove_item_from_order(self, number: int, item_id: int) -> Order:
        order = self.get_order(number)
        item = next((i for i in order.items if i.id == item_id), None)
        if item is None:
            raise NotFoundError(f"Речі #{item_id} немає в замовленні №{number}.")
        order.remove_item(item)           # не можна прибрати останню річ (BR-07)
        with self.db.transaction() as cur:
            # послуги речі видаляються каскадно (ON DELETE CASCADE)
            cur.execute("DELETE FROM order_items WHERE item_id = ? AND order_id = ?",
                        (item.id, order.number))
            self._update_order_totals(cur, order)
        return order

    def set_order_urgent(self, number: int, is_urgent: bool) -> Order:
        order = self.get_order(number)
        order.set_urgent(is_urgent)
        with self.db.transaction() as cur:
            self._update_order_totals(cur, order)
        return order

    def search_orders(self, flt: OrderFilter,
                      today: date | None = None) -> list[tuple[Order, int]]:
        """Пошук, фільтрація та сортування замовлень одним SQL-запитом (FR-23 – FR-25).

        Повертає пари (замовлення, кількість речей). Усі умови поєднуються через AND.
        """
        if flt.sort_by not in ORDER_SORT_FIELDS:
            raise ValidationError("Невідоме поле сортування.")
        if flt.date_from and flt.date_to and flt.date_from > flt.date_to:
            raise ValidationError("Початкова дата не може бути пізнішою за кінцеву.")
        conditions, params = [], []

        if flt.number is not None:
            conditions.append("o.order_id = ?")
            params.append(flt.number)
        client_text = " ".join(flt.client_text.split())
        if client_text:
            alternatives = ["UFOLD(c.full_name) LIKE ? ESCAPE '\\'"]
            params.append(like_pattern(client_text))
            digits = _digits(client_text)
            if len(digits) >= 3:
                alternatives.append("c.phone LIKE ?")
                params.append(f"%{digits.lstrip('0') if digits.startswith('0') else digits}%")
            conditions.append(f"({' OR '.join(alternatives)})")
        item_text = " ".join(flt.item_text.split())
        if item_text:
            conditions.append(
                """EXISTS (SELECT 1 FROM order_items AS i
                           WHERE i.order_id = o.order_id
                             AND (UFOLD(i.item_type) LIKE ? ESCAPE '\\'
                                  OR UFOLD(i.color) LIKE ? ESCAPE '\\'
                                  OR UFOLD(COALESCE(i.defects, '')) LIKE ? ESCAPE '\\'))""")
            params.extend([like_pattern(item_text)] * 3)
        if flt.statuses:
            conditions.append(f"o.status IN ({', '.join('?' * len(flt.statuses))})")
            params.extend(s.name for s in flt.statuses)
        if flt.date_from:
            conditions.append("o.accepted_at >= ?")
            params.append(flt.date_from.isoformat())
        if flt.date_to:
            conditions.append("o.accepted_at <= ?")
            params.append(flt.date_to.isoformat())
        if flt.urgent_only:
            conditions.append("o.is_urgent = 1")
        if flt.overdue_only:                                             # BR-12
            conditions.append("o.status IN ('ACCEPTED', 'IN_PROGRESS') AND o.ready_date < ?")
            params.append((today or date.today()).isoformat())

        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        order_expr = ORDER_SORT_FIELDS[flt.sort_by][1]
        direction = "DESC" if flt.descending else "ASC"
        rows = self.db.fetch_all(
            f"""SELECT o.*, c.full_name, c.phone, c.registered_at,
                       (SELECT COUNT(*) FROM order_items AS i WHERE i.order_id = o.order_id) AS items_count
                FROM orders AS o JOIN clients AS c ON c.client_id = o.client_id
                {where}
                ORDER BY {order_expr} {direction}, o.order_id {direction}""",
            tuple(params),
        )
        clients: dict[int, Client] = {}
        result = []
        for row in rows:
            client = clients.get(row["client_id"]) or clients.setdefault(row["client_id"], client_from_row(row))
            result.append((order_from_row(row, client), row["items_count"]))
        return result

    def list_orders(self) -> list[Order]:
        """Усі замовлення з клієнтами (SELECT з JOIN), без складу речей."""
        rows = self.db.fetch_all(
            """SELECT o.*, c.full_name, c.phone, c.registered_at
               FROM orders AS o JOIN clients AS c ON c.client_id = o.client_id
               ORDER BY o.order_id"""
        )
        clients: dict[int, Client] = {}
        orders = []
        for row in rows:
            client = clients.get(row["client_id"])
            if client is None:
                client = clients[row["client_id"]] = client_from_row(row)
            orders.append(order_from_row(row, client))
        return orders

    def get_order(self, number: int) -> Order:
        """Повне замовлення: клієнт, речі, послуги та зафіксовані ціни."""
        row = self.db.fetch_one("SELECT client_id FROM orders WHERE order_id = ?", (number,))
        if row is None:
            raise NotFoundError(f"Замовлення №{number} не знайдено.")      # E-07
        client = self.get_client(row["client_id"])
        order = next(o for o in client.orders if o.number == number)

        for item_row in self.db.fetch_all(
            "SELECT * FROM order_items WHERE order_id = ? ORDER BY item_id", (number,)
        ):
            item = OrderItem(item_row["item_type"], Material[item_row["material"]],
                             item_row["color"], item_row["defects"] or "", item_id=item_row["item_id"])
            for srow in self.db.fetch_all(
                """SELECT s.*, ois.price_snapshot
                   FROM order_item_services AS ois
                   JOIN services AS s ON s.service_id = ois.service_id
                   WHERE ois.item_id = ? ORDER BY s.service_id""",
                (item.id,),
            ):
                item.add_service(service_from_row(srow), price=_decimal(srow["price_snapshot"]))
            item.price = _decimal(item_row["price"])
            order.items.append(item)
        return order
