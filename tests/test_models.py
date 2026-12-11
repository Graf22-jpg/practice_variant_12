"""Модульні тести класів предметної області (models.py).

Тести не використовують базу даних: класи перевіряються окремо від SQLite.
Запуск: python -m unittest discover -s tests -v
"""

import os
import sys
import unittest
from datetime import date
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from models import (  # noqa: E402
    BusinessRuleError,
    Client,
    Material,
    Order,
    OrderItem,
    OrderStatus,
    Service,
    ValidationError,
)


class ClientTests(unittest.TestCase):

    def setUp(self):
        self.client = Client("Петренко Іван", "067 111 22 33", client_id=1)

    def test_client_is_created_with_normalized_phone(self):
        self.assertEqual(self.client.full_name, "Петренко Іван")
        self.assertEqual(self.client.phone, "+380671112233")
        self.assertEqual(self.client.orders, [])
        self.assertEqual(self.client.registered_at, date.today())

    def test_update_changes_only_given_fields(self):
        self.client.update(full_name="Петренко Іван Іванович")
        self.assertEqual(self.client.full_name, "Петренко Іван Іванович")
        self.assertEqual(self.client.phone, "+380671112233")

    def test_failed_update_keeps_old_data(self):
        with self.assertRaises(ValidationError):
            self.client.update(full_name="Нове Імʼя", phone="12345")
        self.assertEqual(self.client.full_name, "Петренко Іван")

    def test_active_orders_depend_on_status(self):
        active = Order(self.client, status=OrderStatus.IN_PROGRESS)
        Order(self.client, status=OrderStatus.ISSUED)
        Order(self.client, status=OrderStatus.CANCELLED)
        self.assertEqual(self.client.active_orders(), [active])
        self.assertTrue(self.client.has_active_orders())
        self.assertEqual(self.client.issued_orders_count(), 1)


class ServiceTests(unittest.TestCase):

    def setUp(self):
        self.service = Service("Хімчистка", "300", 3, service_id=1)

    def test_service_is_created_active_with_decimal_price(self):
        self.assertEqual(self.service.base_price, Decimal("300.00"))
        self.assertTrue(self.service.is_available())

    def test_update_and_deactivate(self):
        self.service.update(base_price="350,50")
        self.service.deactivate()
        self.assertEqual(self.service.base_price, Decimal("350.50"))
        self.assertEqual(self.service.name, "Хімчистка")
        self.assertFalse(self.service.is_available())
        self.service.activate()
        self.assertTrue(self.service.is_available())

    def test_services_with_same_id_are_equal(self):
        same = Service("Хімчистка (копія з БД)", 300, 3, service_id=1)
        self.assertEqual(self.service, same)
        self.assertEqual(len({self.service, same}), 1)
        self.assertNotEqual(self.service, Service("Хімчистка", 300, 3, service_id=2))


class OrderItemTests(unittest.TestCase):

    def setUp(self):
        self.dry = Service("Хімчистка", 300, 3, service_id=1)
        self.stain = Service("Виведення плям", 150, 2, service_id=5)

    def test_price_uses_material_coefficient(self):
        cases = [(Material.NORMAL, "450.00"), (Material.DELICATE, "585.00"),
                 (Material.LEATHER_FUR, "675.00")]
        for material, expected in cases:
            with self.subTest(material.name):
                item = OrderItem("Пальто", material, "чорне")
                item.add_service(self.dry)
                item.add_service(self.stain)
                self.assertEqual(item.price, Decimal(expected))      # (300 + 150) × коефіцієнт
                self.assertEqual(item.max_duration(), 3)

    def test_duplicate_service_is_rejected(self):
        item = OrderItem("Пальто", Material.NORMAL, "чорне")
        item.add_service(self.dry)
        with self.assertRaises(BusinessRuleError):
            item.add_service(Service("Хімчистка", 300, 3, service_id=1))
        self.assertEqual(len(item.services), 1)

    def test_removing_service_recalculates_price(self):
        item = OrderItem("Пальто", Material.NORMAL, "чорне")
        item.add_service(self.dry)
        item.add_service(self.stain)
        item.remove_service(self.stain)
        self.assertEqual(item.price, Decimal("300.00"))

    def test_price_snapshot_is_kept_when_service_price_changes(self):
        item = OrderItem("Пальто", Material.NORMAL, "чорне")
        item.add_service(self.dry)
        self.dry.update(base_price=999)
        self.assertEqual(item.calculate_price(), Decimal("300.00"))


class OrderTests(unittest.TestCase):

    def setUp(self):
        self.client = Client("Петренко Іван", "0671112233", client_id=1)
        self.order = Order(self.client, accepted_at=date(2026, 12, 1))

    def make_item(self, service_price=120, days=1) -> OrderItem:
        item = OrderItem("Сорочка", Material.NORMAL, "біла")
        item.add_service(Service(f"Послуга {service_price}", service_price, days,
                                 service_id=service_price))
        return item

    def test_new_order_is_linked_to_client(self):
        self.assertIs(self.order.status, OrderStatus.ACCEPTED)
        self.assertIn(self.order, self.client.orders)
        self.assertIsNone(self.order.number)

    def test_adding_and_removing_items_recalculates_total_and_date(self):
        first, second = self.make_item(120, 1), self.make_item(300, 3)
        self.order.add_item(first)
        self.order.add_item(second)
        self.assertEqual(self.order.total_price, Decimal("420.00"))
        self.assertEqual(self.order.ready_date, date(2026, 12, 4))
        self.order.remove_item(second)
        self.assertEqual(self.order.total_price, Decimal("120.00"))
        self.assertEqual(self.order.ready_date, date(2026, 12, 2))

    def test_last_item_cannot_be_removed(self):
        item = self.make_item()
        self.order.add_item(item)
        with self.assertRaises(BusinessRuleError):
            self.order.remove_item(item)

    def test_empty_order_fails_validation(self):
        with self.assertRaises(BusinessRuleError):
            self.order.validate()

    def test_item_without_services_is_rejected(self):
        with self.assertRaises(BusinessRuleError):
            self.order.add_item(OrderItem("Сорочка", Material.NORMAL, "біла"))

    def test_overdue_only_for_active_unfinished_orders(self):
        self.order.add_item(self.make_item(120, 1))                     # готовність 02.12.2026
        self.assertFalse(self.order.is_overdue(today=date(2026, 12, 2)))
        self.assertTrue(self.order.is_overdue(today=date(2026, 12, 3)))
        self.order.change_status(OrderStatus.IN_PROGRESS)
        self.order.change_status(OrderStatus.READY)
        self.assertFalse(self.order.is_overdue(today=date(2026, 12, 10)))

    def test_string_representation(self):
        self.order.add_item(self.make_item())
        self.order.number = 7
        text = str(self.order)
        for part in ("Замовлення №7", "Петренко Іван", "Прийнято", "120.00 грн", "02.12.2026"):
            with self.subTest(part):
                self.assertIn(part, text)


if __name__ == "__main__":
    unittest.main()
