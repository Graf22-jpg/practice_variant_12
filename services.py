"""Бізнес-логіка хімчистки.

Шари програми:
    main.py      — консольний інтерфейс (введення/виведення);
    services.py  — сценарії роботи: викликає models.py для правил
                   і database.py для збереження (SQL INSERT / SELECT / UPDATE);
    models.py    — сутності та бізнес-правила (без БД і без print);
    database.py  — SQLite (без бізнес-правил).
"""

from __future__ import annotations

import sqlite3
from datetime import date
from decimal import Decimal

from database import Database
from models import (
    BusinessRuleError,
    Client,
    Material,
    Order,
    OrderItem,
    OrderStatus,
    Service,
    ValidationError,
    money,
    normalize_phone,
)


class NotFoundError(BusinessRuleError):
    """Об'єкт із вказаним ідентифікатором не знайдено (E-07)."""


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

    # ---------- Замовлення (FR-11 – FR-16, FR-23, FR-27) ----------

    def new_order(self, client: Client, is_urgent: bool = False) -> Order:
        """Чернетка замовлення: ще не збережена, без номера."""
        return Order(client, is_urgent=is_urgent)

    def save_order(self, order: Order) -> int:
        """Зберігає нове замовлення в 3 пов'язані таблиці однією транзакцією.

        orders -> order_items -> order_item_services. Якщо будь-який INSERT
        не вдасться, усе замовлення відкочується (E-19).
        """
        if order.number is not None:
            raise BusinessRuleError("Замовлення вже збережене.")
        if order.client.id is None:
            raise BusinessRuleError("Замовлення можна створити лише для клієнта з бази.")
        order.validate()        # BR-07
        order.recalculate()     # BR-03 – BR-06

        with self.db.transaction() as cur:
            cur.execute(
                """INSERT INTO orders (client_id, accepted_at, ready_date, is_urgent,
                                       discount, total_price, status, issued_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, NULL)""",
                (order.client.id, order.accepted_at.isoformat(), order.ready_date.isoformat(),
                 int(order.is_urgent), str(order.discount), str(order.total_price),
                 order.status.name),
            )
            order_id = cur.lastrowid
            item_ids = []
            for item in order.items:
                cur.execute(
                    """INSERT INTO order_items (order_id, item_type, material, color, defects, price)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (order_id, item.item_type, item.material.name, item.color,
                     item.defects or None, str(item.price)),
                )
                item_ids.append(cur.lastrowid)
                cur.executemany(
                    """INSERT INTO order_item_services (item_id, service_id, price_snapshot)
                       VALUES (?, ?, ?)""",
                    [(item_ids[-1], service.id, str(price))
                     for service, price in item.services.items()],
                )
        # ідентифікатори присвоюємо лише після успішного commit
        order.number = order_id
        for item, item_id in zip(order.items, item_ids):
            item.id = item_id
        return order_id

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
