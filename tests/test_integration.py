"""Інтеграційні (наскрізні) сценарії: програма запускається повністю.

Кожен тест запускає main.py як окремий процес з окремою тимчасовою базою,
вводить команди так, як це робив би користувач, і перевіряє вивід
програми та вміст таблиць SQLite. Так разом перевіряються всі модулі:
console -> main -> services -> models/pricing -> database -> SQLite.

Запуск: python -m unittest discover tests
"""

import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABLES = ("clients", "services", "orders", "order_items", "order_item_services",
          "order_status_history", "payments")


class EndToEndTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "integration.db")

    def tearDown(self):
        self.tmp.cleanup()

    def run_app(self, *inputs: str) -> str:
        result = subprocess.run(
            [sys.executable, os.path.join(ROOT, "main.py"), "--db", self.db_path],
            input="\n".join(inputs) + "\n", capture_output=True, text=True,
            encoding="utf-8", timeout=60,
        )
        output = result.stdout + result.stderr
        self.assertNotIn("Traceback", output)
        self.assertNotIn("Непередбачена помилка", output)
        self.assertEqual(result.returncode, 0)
        self.assertIn("Роботу програми завершено", output)
        return output

    def query(self, sql: str, params: tuple = ()) -> list[tuple]:
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()          # «with sqlite3.connect» лише завершує транзакцію, а не закриває файл

    def counts(self) -> dict[str, int]:
        return {t: self.query(f"SELECT COUNT(*) FROM {t}")[0][0] for t in TABLES}

    # ---------- Сценарій 1 ----------

    def test_scenario_1_full_order_lifecycle(self):
        """Новий клієнт здає 2 речі терміново -> в роботі -> готово -> видача з оплатою."""
        out = self.run_app(
            "3", "0991112233", "так", "Нова Клієнтка",
            "Сукня", "2", "синя", "пляма", "1,5", "так",
            "Сорочка", "1", "біла", "", "3", "ні",
            "так", "так", "",
            "6", "1", "так", "",
            "6", "1", "так", "",
            "8", "1", "2", "так", "",
            "4", "2", "1", "", "0",
            "0",
        )
        self.assertIn("Клієнта зареєстровано. ID: 1", out)
        self.assertIn("Замовлення прийнято. Номер квитанції: 1", out)
        self.assertIn("1057.50 грн", out)                    # (585 + 120) × 1.5
        self.assertIn("Статус замовлення №1: Готово.", out)
        self.assertIn("Замовлення №1 видано", out)
        self.assertIn("Оплачено: 1057.50 грн (картка)", out)

        self.assertEqual(self.query("SELECT status, total_price, is_urgent FROM orders"),
                         [("ISSUED", 1057.5, 1)])
        self.assertEqual(self.query("SELECT amount, method FROM payments"), [(1057.5, "CARD")])
        self.assertEqual([r[0] for r in self.query(
            "SELECT status FROM order_status_history ORDER BY history_id")],
            ["ACCEPTED", "IN_PROGRESS", "READY", "ISSUED"])
        self.assertEqual(self.counts()["order_item_services"], 3)

        # Перезапуск програми: дані збереглися
        out = self.run_app("4", "1", "", "0", "1", "2", "", "0", "0")
        self.assertIn("Видано (терм.)", out)
        self.assertIn("Нова Клієнтка", out)

    # ---------- Сценарій 2 ----------

    def test_scenario_2_edit_cancel_and_delete_client(self):
        """Зміна складу замовлення -> скасування -> видалення клієнта з каскадом."""
        out = self.run_app(
            "3", "0671112233", "так", "Петренко Іван",
            "Пальто", "1", "чорне", "", "1", "ні", "ні", "так", "",
            "5", "1",
            "1", "Куртка", "3", "коричнева", "", "6", "",
            "2", "1", "так", "",
            "3", "так", "",
            "0",
            "7", "1", "клієнт передумав", "так", "",
            "1", "6", "1", "так", "", "0",
            "0",
        )
        self.assertIn("Річ додано", out)
        self.assertIn("Річ видалено", out)
        self.assertIn("1350.00 грн", out)                    # куртка 600 × 1.5 (шкіра) × 1.5 (терміново)
        self.assertIn("Замовлення №1 скасовано.", out)
        self.assertIn("Клієнта #1 видалено.", out)

        counts = self.counts()
        self.assertEqual(counts["services"], 6)
        for table in ("clients", "orders", "order_items", "order_item_services",
                      "order_status_history", "payments"):
            with self.subTest(table):
                self.assertEqual(counts[table], 0, "каскадне видалення не залишило записів")

    # ---------- Сценарій 3 ----------

    def test_scenario_3_price_list_changes_and_search(self):
        """Зміна прайс-листа не впливає на старі замовлення; неактивна послуга недоступна."""
        out = self.run_app(
            "3", "0671112233", "так", "Петренко Іван",
            "Сорочка", "1", "біла", "", "4", "ні", "ні", "так", "",
            "2",
            "3", "4", "", "95", "", "",
            "4", "2", "так", "",
            "6", "прас", "", "", "", "",
            "0",
            "3", "0671112233",
            "Штани", "1", "сірі", "", "2", "4", "ні", "ні", "так", "",
            "4", "2", "1", "", "2", "2", "", "0",
            "0",
        )
        self.assertIn("Послугу оновлено: #4 Прасування: 95.00 грн", out)
        self.assertIn("Аквачистка: 250.00 грн, 2 дн. (неактивна)", out)
        self.assertIn("Знайдено послуг: 1", out)
        self.assertIn("Послуга «Аквачистка» неактивна і недоступна для замовлення.", out)
        self.assertIn("• Прасування: 80.00 грн", out)       # старе замовлення — стара ціна
        self.assertIn("• Прасування: 95.00 грн", out)       # нове — нова ціна

        self.assertEqual(self.query("SELECT order_id, total_price FROM orders ORDER BY order_id"),
                         [(1, 80.0), (2, 95.0)])
        self.assertEqual(self.query("SELECT is_active FROM services WHERE service_id = 2"), [(0,)])

    # ---------- Сценарій 4 ----------

    def test_scenario_4_wrong_input_does_not_break_the_flow(self):
        """Неправильне введення на кожному кроці не перериває оформлення замовлення."""
        out = self.run_app(
            "abc", "99", "",
            "3", "123", "0671112233", "так", "Іван3", "Іван Петренко",
            "", "Пальто", "9", "1", "", "чорне", "",
            "abc", "77", "1,1", "1", "може", "ні", "ні", "так", "",
            "0",
        )
        for message in ("Невірний вибір", "Телефон: неправильний формат", "ПІБ: від 2 до 100",
                        "Значення не може бути порожнім", "Оберіть номер від 1 до 3",
                        "Введіть ID послуг через кому", "Послугу #77 не знайдено",
                        "вже додано до цієї речі", "Введіть «так» або «ні»"):
            with self.subTest(message):
                self.assertIn(message, out)
        self.assertIn("Замовлення прийнято. Номер квитанції: 1", out)
        self.assertEqual(self.counts()["orders"], 1)


if __name__ == "__main__":
    unittest.main()
