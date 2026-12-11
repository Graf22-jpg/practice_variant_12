"""Тести відкритих дефектів з docs/bug-reports.md (виявлені на дні 17).

Тести описують правильну поведінку, тому зараз вони не проходять.
Декоратор @unittest.expectedFailure позначає це явно: у підсумку запуску
вони рахуються як «expected failures» і не роблять увесь набір червоним.
Після виправлення дефекту тест почне проходити й unittest повідомить про
«unexpected success». Тоді декоратор потрібно прибрати.

Запуск: python -m unittest discover -s tests -v
"""

import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import Database, DatabaseError  # noqa: E402
from models import Client, Material, OrderItem  # noqa: E402
from services import DryCleaningService  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_app(db_path: str, inputs: list[str]) -> str:
    result = subprocess.run(
        [sys.executable, os.path.join(ROOT, "main.py"), "--db", db_path],
        input="\n".join(inputs) + "\n", capture_output=True, text=True, encoding="utf-8", timeout=60)
    return result.stdout + result.stderr


class KnownBugsTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "bugs.db")

    def tearDown(self):
        self.tmp.cleanup()

    @unittest.expectedFailure
    def test_bug_01_order_with_20_items_can_be_saved(self):
        """BUG-01 (TC-26): після 20-ї речі не пропонувати 21-шу, замовлення зберігається."""
        items = []
        for i in range(21):
            items += [f"Річ {i + 1}", "1", "біла", "", "3", "так" if i < 20 else "ні"]
        out = run_app(self.db_path, ["3", "0671112233", "так", "Петренко Іван"]
                      + items + ["ні", "так", "", "0"])
        self.assertIn("Замовлення прийнято. Номер квитанції: 1", out)

    @unittest.expectedFailure
    def test_bug_02_full_order_rejects_new_item_before_input(self):
        """BUG-02 (TC-27): ліміт 20 речей перевіряється до запиту даних нової речі."""
        db = Database(self.db_path)
        db.initialize()
        app = DryCleaningService(db)
        order = app.new_order(Client("Тест Клієнт", "0501112233"))
        for i in range(20):
            item = OrderItem(f"Річ {i}", Material.NORMAL, "біла")
            item.add_service(app.get_service(3))
            order.add_item(item)
        app.save_order(order)
        db.close()
        out = run_app(self.db_path, ["5", "1", "1", "Куртка", "1", "чорна", "", "3", "", "0", "0"])
        self.assertNotIn("Тип виробу", out)

    @unittest.expectedFailure
    def test_bug_03_missing_folder_message_is_ukrainian(self):
        """BUG-03 (TC-28): повідомлення без англійського тексту SQLite."""
        with self.assertRaises(DatabaseError) as ctx:
            Database(os.path.join(self.tmp.name, "немає", "папки", "x.db"))
        self.assertNotIn("unable to open database file", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
