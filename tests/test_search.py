"""Тести пошуку, фільтрації та сортування (docs/search-check.md).

Використовують демонстраційні дані з demo_data.py.
Запуск: python -m unittest discover tests
"""

import os
import sys
import tempfile
import unittest
from datetime import date
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import Database  # noqa: E402
from demo_data import fill  # noqa: E402
from models import OrderStatus, ValidationError  # noqa: E402
from services import DryCleaningService, OrderFilter  # noqa: E402

TODAY = date(2026, 12, 10)


class SearchTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = Database(os.path.join(cls.tmp.name, "demo.db"))
        cls.db.initialize()
        cls.app = DryCleaningService(cls.db)
        fill(cls.app)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        cls.tmp.cleanup()

    def numbers(self, flt: OrderFilter) -> list[int]:
        return [o.number for o, _ in self.app.search_orders(flt, today=TODAY)]

    def test_client_search_is_case_insensitive_for_cyrillic(self):
        for query in ("петренко", "ПЕТРЕНКО", "ПеТрЕнКо"):
            with self.subTest(query):
                names = [c.full_name for c in self.app.search_clients(query)]
                self.assertEqual(names, ["Петренко Іван Олексійович"])
        self.assertEqual([c.full_name for c in self.app.search_clients("OLIVER")], ["Oliver Smith"])

    def test_client_search_by_phone_fragment(self):
        names = [c.full_name for c in self.app.search_clients("067 111")]
        self.assertEqual(names, ["Петренко Іван Олексійович"])

    def test_no_matches_returns_empty_list(self):
        self.assertEqual(self.app.search_clients("Ярема"), [])
        self.assertEqual(self.numbers(OrderFilter(client_text="коваль",
                                                  statuses=[OrderStatus.CANCELLED])), [])

    def test_special_characters_are_literal(self):
        self.assertEqual(self.app.search_clients("%"), [])
        self.assertEqual(self.app.search_clients("_"), [])
        self.assertEqual(self.numbers(OrderFilter(client_text="' OR 1=1 --")), [])

    def test_status_filter_returns_only_matching(self):
        results = self.app.search_orders(OrderFilter(statuses=[OrderStatus.ACCEPTED, OrderStatus.READY]))
        self.assertEqual(len(results), 5)
        self.assertTrue(all(o.status in (OrderStatus.ACCEPTED, OrderStatus.READY) for o, _ in results))

    def test_item_text_searches_type_color_and_defects(self):
        self.assertEqual(self.numbers(OrderFilter(item_text="ПЛЯМ")), [2, 4, 9])   # дефекти
        self.assertEqual(self.numbers(OrderFilter(item_text="сорочка")), [4, 9])   # тип
        self.assertEqual(self.numbers(OrderFilter(item_text="бежев")), [10])       # колір

    def test_date_range_urgent_and_overdue(self):
        self.assertEqual(self.numbers(OrderFilter(date_from=date(2026, 12, 3),
                                                  date_to=date(2026, 12, 7))), [3, 4, 5, 6, 7])
        self.assertEqual(self.numbers(OrderFilter(urgent_only=True)), [2, 6, 9])
        self.assertEqual(self.numbers(OrderFilter(overdue_only=True)), [3, 7])
        with self.assertRaises(ValidationError):
            self.app.search_orders(OrderFilter(date_from=date(2026, 12, 10), date_to=date(2026, 12, 1)))

    def test_combined_conditions_use_and(self):
        flt = OrderFilter(client_text="петр",
                          statuses=[OrderStatus.ACCEPTED, OrderStatus.IN_PROGRESS], sort_by="client")
        self.assertEqual(self.numbers(flt), [10, 7, 3, 9])

    def test_sorting(self):
        totals = [o.total_price for o, _ in self.app.search_orders(OrderFilter(sort_by="total", descending=True))]
        self.assertEqual(totals, sorted(totals, reverse=True))
        self.assertEqual(totals[0], Decimal("900.00"))
        ready = [o.ready_date for o, _ in self.app.search_orders(OrderFilter(sort_by="ready"))]
        self.assertEqual(ready, sorted(ready))

    def test_ukrainian_alphabetical_order(self):
        for name, phone in [("Іваненко Ігор", "0990000001"), ("Ярема Юрій", "0990000002"),
                            ("Ґудзь Галина", "0990000003")]:
            self.app.register_client(name, phone)
        try:
            names = [c.full_name.split()[0] for c in self.app.search_clients("а")]
            self.assertLess(names.index("Ґудзь"), names.index("Коваль"))
            self.assertLess(names.index("Іваненко"), names.index("Ярема"))
        finally:
            self.db.execute("DELETE FROM clients WHERE phone LIKE '+38099000000_'")

    def test_services_search_filter_sort(self):
        names = [s.name for s in self.app.search_services("ЧИСТКА", sort_by="price", descending=True)]
        self.assertEqual(names, ["Чистка шкіри та хутра", "Хімчистка", "Аквачистка", "Чистка взуття"])
        self.assertEqual([s.name for s in self.app.search_services(active=False)], ["Фарбування"])

    def test_unknown_sort_field_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.app.search_orders(OrderFilter(sort_by="o.order_id; DROP TABLE orders"))


if __name__ == "__main__":
    unittest.main()
