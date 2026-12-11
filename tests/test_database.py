"""Тести модуля database.py: структура, транзакції, обмеження, збереження.

Використовуються база в оперативній пам'яті (":memory:") і тимчасові файли.
Основна база chemclean.db не відкривається.
Запуск: python -m unittest discover -s tests -v
"""

import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import Database, DatabaseError, like_pattern, translate_error  # noqa: E402

TABLES = {"clients", "services", "orders", "order_items", "order_item_services",
          "order_status_history", "payments"}
TRIGGERS = {"trg_orders_initial_status", "trg_orders_status_transition", "trg_orders_issued_date"}


class DatabaseTests(unittest.TestCase):

    def setUp(self):
        self.db = Database(":memory:")
        self.db.initialize()

    def tearDown(self):
        self.db.close()

    def names(self, kind: str) -> set[str]:
        rows = self.db.fetch_all("SELECT name FROM sqlite_master WHERE type = ?", (kind,))
        return {r["name"] for r in rows if not r["name"].startswith("sqlite_")}

    def add_client(self, phone: str = "+380671112233") -> int:
        return self.db.execute(
            "INSERT INTO clients (full_name, phone, registered_at) VALUES (?, ?, ?)",
            ("Тест Клієнт", phone, "2026-12-11"))

    def test_initialize_creates_tables_and_triggers(self):
        self.assertEqual(self.names("table"), TABLES)
        self.assertEqual(self.names("trigger"), TRIGGERS)

    def test_initialize_is_idempotent_and_seeds_price_list_once(self):
        self.db.initialize()
        self.db.initialize()
        self.assertEqual(self.db.fetch_one("SELECT COUNT(*) AS n FROM services")["n"], 6)

    def test_foreign_keys_are_enabled(self):
        self.assertEqual(self.db.fetch_one("PRAGMA foreign_keys")[0], 1)
        with self.assertRaises(DatabaseError):
            self.db.execute("INSERT INTO orders (client_id, accepted_at, ready_date, total_price, status) "
                            "VALUES (999, '2026-12-11', '2026-12-12', 10, 'ACCEPTED')")

    def test_execute_returns_new_id(self):
        self.assertEqual(self.add_client(), 1)
        self.assertEqual(self.add_client("+380501112233"), 2)

    def test_transaction_rolls_back_on_python_error(self):
        with self.assertRaises(RuntimeError):
            with self.db.transaction() as cur:
                cur.execute("INSERT INTO clients (full_name, phone, registered_at) VALUES ('А Б', '+380000000001', 'x')")
                raise RuntimeError("збій посеред операції")
        self.assertEqual(self.db.fetch_one("SELECT COUNT(*) AS n FROM clients")["n"], 0)

    def test_transaction_rolls_back_on_sqlite_error(self):
        self.add_client()
        with self.assertRaises(DatabaseError) as ctx:
            with self.db.transaction() as cur:
                cur.execute("INSERT INTO clients (full_name, phone, registered_at) VALUES ('Новий', '+380000000002', 'x')")
                cur.execute("INSERT INTO clients (full_name, phone, registered_at) VALUES ('Дубль', '+380671112233', 'x')")
        self.assertIn("телефоном уже існує", str(ctx.exception))
        self.assertEqual(self.db.fetch_one("SELECT COUNT(*) AS n FROM clients")["n"], 1)

    def test_check_constraint_on_price(self):
        with self.assertRaises(DatabaseError):
            self.db.execute("INSERT INTO services (name, base_price, duration_days) VALUES ('Х', 0, 1)")

    def test_ufold_and_like_pattern_work_for_cyrillic(self):
        self.add_client()
        row = self.db.fetch_one(
            "SELECT COUNT(*) AS n FROM clients WHERE UFOLD(full_name) LIKE ? ESCAPE '\\'",
            (like_pattern("ТЕСТ"),))
        self.assertEqual(row["n"], 1)
        self.assertEqual(like_pattern("50%_"), "%50\\%\\_%")

    def test_ukrainian_collation(self):
        for i, name in enumerate(["Ярема", "Іваненко", "Ґудзь", "Гнатюк", "Oliver"]):
            self.db.execute("INSERT INTO clients (full_name, phone, registered_at) VALUES (?, ?, ?)",
                            (name, f"+38099000000{i}", "2026-12-11"))
        rows = self.db.fetch_all("SELECT full_name FROM clients ORDER BY full_name COLLATE UK")
        self.assertEqual([r[0] for r in rows], ["Гнатюк", "Ґудзь", "Іваненко", "Ярема", "Oliver"])

    def test_translate_error_messages(self):
        cases = [
            (sqlite3.IntegrityError("UNIQUE constraint failed: services.name"), "послуга з такою назвою вже є"),
            (sqlite3.IntegrityError("CHECK constraint failed: base_price > 0"), "значення не відповідає обмеженням"),
            (sqlite3.OperationalError("database is locked"), "база зайнята іншою програмою"),
            (OverflowError("Python int too large"), "число завелике"),
        ]
        for error, expected in cases:
            with self.subTest(expected):
                self.assertIn(expected, translate_error(error))


class PersistenceTests(unittest.TestCase):

    def test_data_persistence_after_reopen(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "test.db"
            first = Database(db_path)
            try:
                first.initialize()
                client_id = first.execute(
                    "INSERT INTO clients (full_name, phone, registered_at) VALUES (?, ?, ?)",
                    ("Коваль Ольга", "+380671112233", "2026-12-11"))
            finally:
                first.close()

            second = Database(db_path)
            try:
                second.initialize()                       # повторний запуск програми
                row = second.fetch_one("SELECT full_name FROM clients WHERE client_id = ?", (client_id,))
                self.assertIsNotNone(row)
                self.assertEqual(row["full_name"], "Коваль Ольга")
                self.assertEqual(second.fetch_one("SELECT COUNT(*) AS n FROM services")["n"], 6)
            finally:
                second.close()

    def test_corrupted_file_is_reported(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            bad = Path(temp_dir) / "bad.db"
            bad.write_text("не база даних", encoding="utf-8")
            db = Database(bad)
            try:
                with self.assertRaises(DatabaseError):
                    db.initialize()
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
