"""Бізнес-логіка хімчистки.

Шари програми:
    main.py      — консольний інтерфейс (введення/виведення);
    services.py  — сценарії роботи: викликає models.py для правил
                   і database.py для збереження;
    models.py    — сутності та бізнес-правила (без БД і без print);
    database.py  — SQLite (без бізнес-правил).

Зараз реалізовано перетворення рядків БД в об'єкти та прайс-лист.
Клієнти й замовлення додаються на наступних етапах.
"""

from __future__ import annotations

import sqlite3
from decimal import Decimal

from database import Database
from models import BusinessRuleError, Service, ValidationError


# ---------- Перетворення рядків БД <-> об'єкти ----------

def service_from_row(row: sqlite3.Row) -> Service:
    return Service(
        name=row["name"],
        base_price=Decimal(str(row["base_price"])),
        duration_days=row["duration_days"],
        is_active=bool(row["is_active"]),
        service_id=row["service_id"],
    )


class DryCleaningService:
    """Єдина точка доступу до операцій хімчистки для консольного меню."""

    def __init__(self, db: Database) -> None:
        self.db = db

    # ---------- Прайс-лист (FR-06 – FR-09, BR-02, BR-11) ----------

    def list_services(self, only_active: bool = False) -> list[Service]:
        sql = "SELECT * FROM services"
        if only_active:
            sql += " WHERE is_active = 1"
        sql += " ORDER BY name"
        return [service_from_row(r) for r in self.db.fetch_all(sql)]

    def get_service(self, service_id: int) -> Service:
        row = self.db.fetch_one("SELECT * FROM services WHERE service_id = ?", (service_id,))
        if row is None:
            raise BusinessRuleError(f"Послугу #{service_id} не знайдено.")      # E-07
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
