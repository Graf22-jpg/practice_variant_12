"""Регресійні тести дефектів BUG-01..03 (docs/bug-reports.md).

Дефекти знайдено під час ручного тестування (день 17), виправлено на дні 19.
До виправлення тести цих дефектів були позначені @unittest.expectedFailure
і не проходили; тепер вони проходять і стежать, щоб дефекти не з'явилися знову.

Запуск: python -m unittest discover -s tests -v
"""

import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import Database, DatabaseError, translate_error  # noqa: E402
from models import (  # noqa: E402
    MAX_ITEMS_IN_ORDER,
    BusinessRuleError,
    Client,
    Material,
    Order,
    OrderItem,
    Service,
)
from services import DryCleaningService  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_app(db_path: str, inputs: list[str]) -> str:
    result = subprocess.run(
        [sys.executable, os.path.join(ROOT, "main.py"), "--db", db_path],
        input="\n".join(inputs) + "\n", capture_output=True, text=True, encoding="utf-8", timeout=60)
    return result.stdout + result.stderr


def item_inputs(name: str) -> list[str]:
    """Тип, матеріал, колір, дефекти (Enter), послуга «Прання»."""
    return [name, "1", "біла", "", "3"]


class Bug01Tests(unittest.TestCase):
    """BUG-01 (TC-26): після 20-ї речі не пропонувати 21-шу, замовлення зберігається."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "bug01.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_order_with_20_items_is_saved_without_21st_question(self):
        inputs = ["3", "0671112233", "так", "Петренко Іван"]
        for i in range(1, 21):
            inputs += item_inputs(f"Річ {i}")
            if i < 20:
                inputs.append("так")                     # «Додати ще одну річ?»
        inputs += ["ні", "так", "", "0"]                 # терміновість, підтвердження, пауза, вихід

        out = run_app(self.db_path, inputs)

        self.assertIn("Досягнуто максимальної кількості речей у замовленні (20).", out)
        self.assertNotIn("Річ №21", out)
        self.assertEqual(out.count("Додати ще одну річ?"), 19)
        self.assertIn("Замовлення прийнято. Номер квитанції: 1", out)
        conn = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM order_items").fetchone()[0], 20)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM clients").fetchone()[0], 1)
        finally:
            conn.close()

    def test_order_model_reports_full(self):
        order = Order(Client("Тест Клієнт", "0501112233"))
        service = Service("Прання", 120, 1, service_id=3)
        for i in range(MAX_ITEMS_IN_ORDER):
            self.assertFalse(order.is_full())
            item = OrderItem(f"Річ {i}", Material.NORMAL, "біла")
            item.add_service(service)
            order.add_item(item)
        self.assertTrue(order.is_full())


class Bug02Tests(unittest.TestCase):
    """BUG-02 (TC-27): ліміт 20 речей перевіряється до запиту даних нової речі."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "bug02.db")
        db = Database(self.db_path)
        try:
            db.initialize()
            app = DryCleaningService(db)
            order = app.new_order(Client("Тест Клієнт", "0501112233"))
            for i in range(MAX_ITEMS_IN_ORDER):
                item = OrderItem(f"Річ {i}", Material.NORMAL, "біла")
                item.add_service(app.get_service(3))
                order.add_item(item)
            app.save_order(order)
        finally:
            db.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_full_order_rejects_new_item_before_input(self):
        out = run_app(self.db_path, ["5", "1", "1", "", "0", "0"])
        menu_part = out.split("Зміна замовлення №1", 1)[1]
        self.assertIn("Помилка: У замовленні може бути не більше 20 речей.", menu_part)
        self.assertNotIn("Тип виробу", menu_part)

    def test_ensure_can_add_item_raises_for_full_order(self):
        db = Database(self.db_path)
        try:
            order = DryCleaningService(db).get_order(1)
            with self.assertRaises(BusinessRuleError):
                order.ensure_can_add_item()
        finally:
            db.close()


class Bug03Tests(unittest.TestCase):
    """BUG-03 (TC-28): зрозуміле повідомлення українською, коли базу неможливо відкрити."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_folder_message_is_ukrainian(self):
        path = os.path.join(self.tmp.name, "немає", "папки", "x.db")
        with self.assertRaises(DatabaseError) as ctx:
            Database(path)
        message = str(ctx.exception)
        self.assertNotIn("unable to open database file", message)
        self.assertIn("не існує", message)
        self.assertIn(os.path.join(self.tmp.name, "немає", "папки"), message)

    def test_folder_instead_of_file_is_translated(self):
        with self.assertRaises(DatabaseError) as ctx:
            Database(self.tmp.name)                      # шлях до папки, а не до файла
        self.assertNotIn("unable to open", str(ctx.exception))
        self.assertIn("файл неможливо відкрити", str(ctx.exception))

    def test_translate_error_for_unable_to_open(self):
        message = translate_error(sqlite3.OperationalError("unable to open database file"))
        self.assertIn("файл неможливо відкрити", message)

    def test_program_prints_message_and_exits_without_traceback(self):
        out = run_app(os.path.join(self.tmp.name, "немає", "x.db"), ["0"])
        self.assertIn("не існує", out)
        self.assertNotIn("Traceback", out)
        self.assertNotIn("unable to open", out)


if __name__ == "__main__":
    unittest.main()
