"""Тести валідації введених даних та обробки помилок (docs/validation.md).

Запуск: python -m unittest discover tests
"""

import os
import sys
import tempfile
import unittest
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import Database, DatabaseError  # noqa: E402
from console import parse_choice, parse_number  # noqa: E402
from models import (  # noqa: E402
    BusinessRuleError,
    Client,
    Material,
    OrderItem,
    ValidationError,
    normalize_phone,
    validate_color,
    validate_defects,
    validate_duration,
    validate_full_name,
    validate_price,
)
from services import DryCleaningService, NotFoundError  # noqa: E402


class FieldValidationTests(unittest.TestCase):

    def test_numbers_only_ascii_digits_and_limited_length(self):
        self.assertEqual(parse_number(" 42 "), 42)
        for bad in ["", "abc", "-5", "1.5", "²", "٣", "1 2", "99999999999999999999"]:
            with self.subTest(bad), self.assertRaises(ValidationError):
                parse_number(bad)

    def test_menu_choice_range(self):
        self.assertEqual(parse_choice("2", 3), 1)
        for bad in ["0", "4", "x", "²"]:
            with self.subTest(bad), self.assertRaises(ValidationError):
                parse_choice(bad, 3)

    def test_full_name(self):
        self.assertEqual(validate_full_name("  Оʼконнор   Марія-Анна "), "Оʼконнор Марія-Анна")
        for bad in ["", "   ", "О", "Іван123", "Іван@", "Я" * 101]:
            with self.subTest(bad), self.assertRaises(ValidationError):
                validate_full_name(bad)

    def test_phone_is_normalized(self):
        for raw in ["0671234567", "+380671234567", "380671234567", "(067) 123-45-67"]:
            with self.subTest(raw):
                self.assertEqual(normalize_phone(raw), "+380671234567")
        for bad in ["", "12345", "+38067", "06712345678", "067123456a"]:
            with self.subTest(bad), self.assertRaises(ValidationError):
                normalize_phone(bad)

    def test_price_range_type_and_kopecks(self):
        self.assertEqual(validate_price("10,5"), Decimal("10.50"))
        for bad in ["", "абв", "0", "-10", "100000.01", "10.555", "nan", "inf", True]:
            with self.subTest(bad), self.assertRaises(ValidationError):
                validate_price(bad)

    def test_duration_range_and_type(self):
        self.assertEqual(validate_duration(" 30 "), 30)
        for bad in ["0", "31", "2.5", "abc", "", True]:
            with self.subTest(bad), self.assertRaises(ValidationError):
                validate_duration(bad)

    def test_text_length_limits(self):
        with self.assertRaises(ValidationError):
            validate_color("ч" * 51)
        self.assertEqual(validate_defects(""), "")
        with self.assertRaises(ValidationError):
            validate_defects("д" * 301)
        with self.assertRaises(ValidationError):
            OrderItem("П" * 101, Material.NORMAL, "чорне")


class DatabaseErrorTests(unittest.TestCase):
    """Обмеження SQLite і поведінка програми при помилках бази даних."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "test.db")
        self.db = Database(self.path)
        self.db.initialize()
        self.app = DryCleaningService(self.db)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def count(self, table: str) -> int:
        return self.db.fetch_one(f"SELECT COUNT(*) AS n FROM {table}")["n"]

    def test_sqlite_constraints_give_readable_messages(self):
        self.app.register_client("Петренко Іван", "0671112233")
        cases = {
            "INSERT INTO clients (full_name, phone, registered_at) "
            "VALUES ('Інший', '+380671112233', '2026-12-10')": "телефоном уже існує",
            "INSERT INTO services (name, base_price, duration_days) VALUES ('Х', -5, 1)": "обмеженням таблиці",
            "INSERT INTO orders (client_id, accepted_at, ready_date, total_price, status) "
            "VALUES (999, '2026-12-10', '2026-12-11', 10, 'ACCEPTED')": "пов'язаний",
            "INSERT INTO clients (full_name, phone, registered_at) "
            "VALUES (NULL, '+380000000000', '2026-12-10')": "обов'язкове поле",
        }
        for sql, expected in cases.items():
            with self.subTest(expected), self.assertRaises(DatabaseError) as ctx:
                self.db.execute(sql)
            self.assertIn(expected, str(ctx.exception))
        self.assertEqual(self.count("clients"), 1)

    def test_too_large_id_does_not_crash(self):
        with self.assertRaises(DatabaseError):
            self.app.get_client(10 ** 20)

    def test_nonexistent_ids(self):
        for call in (lambda: self.app.get_client(42), lambda: self.app.get_service(42),
                     lambda: self.app.get_order(42)):
            with self.assertRaises(NotFoundError):
                call()

    def test_failed_order_leaves_no_partial_data(self):
        order = self.app.new_order(Client("Новий Клієнт", "0931112233"))
        item = OrderItem("Пальто", Material.NORMAL, "чорне")
        item.add_service(self.app.get_service(1))
        order.add_item(item)
        self.app.set_service_active(1, False)        # послугу вимкнули під час оформлення
        with self.assertRaises(BusinessRuleError):
            self.app.save_order(order)
        for table in ("clients", "orders", "order_items", "order_item_services",
                      "order_status_history"):
            with self.subTest(table):
                self.assertEqual(self.count(table), 0)

    def test_corrupted_database_file_is_reported(self):
        bad = os.path.join(self.tmp.name, "bad.db")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("це не база даних")
        broken = Database(bad)
        with self.assertRaises(DatabaseError) as ctx:
            broken.initialize()
        self.assertIn("пошкоджений", str(ctx.exception))
        broken.close()


if __name__ == "__main__":
    unittest.main()
