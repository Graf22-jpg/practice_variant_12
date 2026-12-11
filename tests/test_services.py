"""Тести бізнес-логіки (services.py) на окремій базі SQLite в оперативній пам'яті.

Кожен тест отримує нову базу ":memory:", тож основна база chemclean.db
не використовується й не змінюється.
Запуск: python -m unittest discover -s tests -v
"""

import os
import sys
import unittest
from datetime import date, timedelta
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import Database  # noqa: E402
from models import (  # noqa: E402
    BusinessRuleError,
    Client,
    Material,
    Order,
    OrderItem,
    OrderStatus,
    PaymentMethod,
    ValidationError,
)
from services import DryCleaningService, NotFoundError  # noqa: E402


class ServiceLayerTestCase(unittest.TestCase):

    def setUp(self):
        self.db = Database(":memory:")
        self.db.initialize()
        self.app = DryCleaningService(self.db)

    def tearDown(self):
        self.db.close()

    def count(self, table: str) -> int:
        return self.db.fetch_one(f"SELECT COUNT(*) AS n FROM {table}")["n"]

    def place_order(self, client: Client, service_ids=(3,), urgent=False,
                    accepted_at: date | None = None) -> int:
        order = Order(client, is_urgent=urgent, accepted_at=accepted_at)
        item = OrderItem("Сорочка", Material.NORMAL, "біла")
        for service_id in service_ids:
            item.add_service(self.app.get_service(service_id))
        order.add_item(item)
        return self.app.save_order(order)

    def issue(self, number: int) -> bool:
        self.app.change_order_status(number, OrderStatus.IN_PROGRESS)
        self.app.change_order_status(number, OrderStatus.READY)
        return self.app.issue_order(number, PaymentMethod.CASH)[1]


class ClientOperationsTests(ServiceLayerTestCase):

    def test_register_and_find_by_phone_in_any_format(self):
        client = self.app.register_client("Коваль Ольга", "0671112233")
        found = self.app.find_client_by_phone("+38 (067) 111-22-33")
        self.assertEqual(found.id, client.id)
        self.assertEqual(found.full_name, "Коваль Ольга")

    def test_phone_must_stay_unique_on_update(self):
        first = self.app.register_client("Коваль Ольга", "0671112233")
        second = self.app.register_client("Мельник Петро", "0501112233")
        with self.assertRaises(ValidationError):
            self.app.update_client(second.id, phone="0671112233")
        self.assertEqual(self.app.get_client(second.id).phone, "+380501112233")
        self.assertEqual(self.app.update_client(first.id, phone="0671112233").phone, "+380671112233")

    def test_delete_client_with_closed_orders_removes_history(self):
        client = self.app.register_client("Коваль Ольга", "0671112233")
        self.issue(self.place_order(client))
        self.assertEqual(self.app.delete_client(client.id), 1)
        for table in ("clients", "orders", "order_items", "order_item_services",
                      "order_status_history", "payments"):
            with self.subTest(table):
                self.assertEqual(self.count(table), 0)

    def test_get_missing_client_raises_not_found(self):
        with self.assertRaises(NotFoundError):
            self.app.get_client(42)


class PriceListTests(ServiceLayerTestCase):

    def test_default_price_list_and_new_service(self):
        self.assertEqual(len(self.app.list_services()), 6)
        service = self.app.add_service("Чистка взуття", "200", 2)
        self.assertEqual(service.id, 7)
        self.assertEqual(self.app.get_service(7).base_price, Decimal("200.00"))

    def test_deactivated_service_is_not_offered(self):
        self.app.set_service_active(2, False)
        active_ids = [s.id for s in self.app.list_services(only_active=True)]
        self.assertNotIn(2, active_ids)
        self.assertEqual(len(active_ids), 5)

    def test_service_name_is_unique_ignoring_case(self):
        with self.assertRaises(ValidationError):
            self.app.add_service("ХІМЧИСТКА", 100, 1)


class OrderProcessTests(ServiceLayerTestCase):

    def setUp(self):
        super().setUp()
        self.client = self.app.register_client("Петренко Іван", "0671112233")

    def test_save_order_writes_all_related_tables(self):
        number = self.place_order(self.app.get_client(self.client.id), service_ids=(1, 4))
        self.assertEqual(number, 1)
        self.assertEqual([self.count(t) for t in ("orders", "order_items", "order_item_services",
                                                  "order_status_history")], [1, 1, 2, 1])
        order = self.app.get_order(number)
        self.assertEqual(order.total_price, Decimal("380.00"))
        self.assertEqual([s.name for s in order.items[0].services], ["Хімчистка", "Прасування"])

    def test_new_client_is_saved_together_with_order(self):
        number = self.place_order(Client("Новий Клієнт", "0931112233"))
        self.assertEqual(self.app.get_order(number).client.full_name, "Новий Клієнт")
        self.assertEqual(self.count("clients"), 2)

    def test_editing_order_updates_stored_total(self):
        number = self.place_order(self.app.get_client(self.client.id))
        item = OrderItem("Куртка", Material.LEATHER_FUR, "коричнева")
        item.add_service(self.app.get_service(6))
        self.app.add_item_to_order(number, item)
        self.app.set_order_urgent(number, True)
        row = self.db.fetch_one("SELECT total_price, is_urgent FROM orders WHERE order_id = ?", (number,))
        self.assertEqual((Decimal(str(row["total_price"])), row["is_urgent"]),
                         (Decimal("1530"), 1))                         # (120 + 900) × 1.5

    def test_regular_client_discount_after_fifth_issue(self):
        """BR-05 наскрізно через базу: 5 видач -> знижка 5 % на наступне замовлення."""
        became_regular = [self.issue(self.place_order(self.app.get_client(self.client.id)))
                          for _ in range(5)]
        self.assertEqual(became_regular, [False, False, False, False, True])
        number = self.place_order(self.app.get_client(self.client.id))
        order = self.app.get_order(number)
        self.assertEqual((order.discount, order.total_price), (Decimal("6.00"), Decimal("114.00")))

    def test_cancel_writes_reason_to_history(self):
        number = self.place_order(self.app.get_client(self.client.id))
        self.app.cancel_order(number, "клієнт передумав")
        history = self.app.get_status_history(number)
        self.assertEqual([r["status"] for r in history], ["ACCEPTED", "CANCELLED"])
        self.assertEqual(history[-1]["comment"], "Скасовано: клієнт передумав")

    def test_overdue_list_uses_ready_date(self):
        old = self.place_order(self.app.get_client(self.client.id),
                               accepted_at=date.today() - timedelta(days=5))
        self.place_order(self.app.get_client(self.client.id))
        overdue = self.app.list_overdue_orders()
        self.assertEqual([(o.number, items, days) for o, items, days in overdue], [(old, 1, 4)])

    def test_issue_requires_ready_status(self):
        number = self.place_order(self.app.get_client(self.client.id))
        with self.assertRaises(BusinessRuleError):
            self.app.issue_order(number, PaymentMethod.CARD)
        self.assertEqual(self.count("payments"), 0)


if __name__ == "__main__":
    unittest.main()
