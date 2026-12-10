"""Тести патерна Strategy для розрахунку вартості (docs/design-pattern.md).

Запуск: python -m unittest discover tests
"""

import os
import sys
import tempfile
import unittest
from datetime import date
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pricing  # noqa: E402
from database import Database  # noqa: E402
from models import Client, Material, Order, OrderItem, OrderStatus, Service  # noqa: E402
from pricing import (  # noqa: E402
    NO_DISCOUNT,
    REGULAR_CLIENT,
    STANDARD,
    URGENT,
    DiscountPolicy,
    Tariff,
    discount_policy_for,
    tariff_for,
)
from services import DryCleaningService  # noqa: E402

DRY = Service("Хімчистка", 300, 3, service_id=1)
STAIN = Service("Виведення плям", 150, 2, service_id=2)


def silk_dress_order(client: Client | None = None, **kwargs) -> Order:
    """Приклад із US-06: шовкова сукня, хімчистка 300 грн -> 390 грн."""
    client = client or Client("Тест Клієнт", "0671112233", client_id=1)
    order = Order(client, accepted_at=date(2026, 12, 1), **kwargs)
    item = OrderItem("Сукня", Material.DELICATE, "синя")
    item.add_service(DRY)
    order.add_item(item)
    return order


def regular_client() -> Client:
    client = Client("Постійна Клієнтка", "0501112233", client_id=2)
    for _ in range(5):
        Order(client, status=OrderStatus.ISSUED)
    return client


class ConcreteStrategyTests(unittest.TestCase):

    def test_standard_tariff(self):
        self.assertEqual(STANDARD.apply_price(Decimal("390")), Decimal("390.00"))
        self.assertEqual(STANDARD.term_days(3), 3)

    def test_urgent_tariff(self):
        self.assertEqual(URGENT.apply_price(Decimal("390")), Decimal("585.00"))
        self.assertEqual([URGENT.term_days(d) for d in (0, 1, 2, 3, 5)], [0, 1, 1, 2, 3])

    def test_regular_discount_threshold(self):
        client = Client("Тест Клієнт", "0671112233", client_id=1)
        for issued in range(6):
            with self.subTest(issued=issued):
                self.assertIs(discount_policy_for(client), REGULAR_CLIENT if issued >= 5 else NO_DISCOUNT)
            Order(client, status=OrderStatus.ISSUED)
        self.assertEqual(REGULAR_CLIENT.discount(Decimal("585.00")), Decimal("29.25"))

    def test_strategy_selection(self):
        self.assertIs(tariff_for(False), STANDARD)
        self.assertIs(tariff_for(True), URGENT)


class ContextTests(unittest.TestCase):
    """Order делегує розрахунок стратегіям, а результат той самий, що й до рефакторингу."""

    def test_results_match_business_rules(self):
        order = silk_dress_order()
        self.assertEqual((order.total_price, order.ready_date), (Decimal("390.00"), date(2026, 12, 4)))
        order.set_urgent(True)
        self.assertIs(order.tariff, URGENT)
        self.assertTrue(order.is_urgent)
        self.assertEqual((order.total_price, order.ready_date), (Decimal("585.00"), date(2026, 12, 3)))

    def test_regular_client_gets_discount_after_tariff(self):
        order = silk_dress_order(regular_client(), is_urgent=True)
        self.assertIs(order.discount_policy, REGULAR_CLIENT)
        self.assertEqual(order.discount, Decimal("29.25"))           # 5 % від 585
        self.assertEqual(order.total_price, Decimal("555.75"))

    def test_breakdown_is_consistent(self):
        order = silk_dress_order(regular_client(), is_urgent=True)
        bd = order.price_breakdown()
        self.assertEqual((bd.items_sum, bd.markup, bd.discount, bd.total),
                         (Decimal("390.00"), Decimal("195.00"), Decimal("29.25"), Decimal("555.75")))
        self.assertEqual(bd.items_sum + bd.markup - bd.discount, bd.total)

    def test_new_strategies_plug_in_without_changing_order(self):
        """Відкритість до розширення: новий тариф і нова знижка — лише нові класи."""

        class ExpressTariff(Tariff):          # наприклад, «за 1 день, ×2»
            code, label = "EXPRESS", "Експрес"

            def apply_price(self, items_sum):
                return items_sum * 2

            def term_days(self, max_duration):
                return 1

        class PromoDiscount(DiscountPolicy):  # наприклад, акція −10 % для всіх
            label = "Акція (10 %)"

            def applies_to(self, client):
                return True

            def discount(self, amount):
                return (amount * Decimal("0.10")).quantize(Decimal("0.01"))

        order = silk_dress_order(tariff=ExpressTariff())
        self.assertEqual((order.total_price, order.ready_date), (Decimal("780.00"), date(2026, 12, 2)))

        pricing.DISCOUNT_POLICIES.insert(0, PromoDiscount())
        try:
            order.recalculate()
            self.assertEqual(order.discount_policy.label, "Акція (10 %)")
            self.assertEqual(order.total_price, Decimal("702.00"))
        finally:
            pricing.DISCOUNT_POLICIES.pop(0)

    def test_tariff_change_only_for_accepted_order(self):
        order = silk_dress_order()
        order.change_status(OrderStatus.IN_PROGRESS)
        with self.assertRaises(Exception):
            order.set_tariff(URGENT)
        self.assertIs(order.tariff, STANDARD)


class PersistenceTests(unittest.TestCase):

    def test_strategy_restored_from_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(os.path.join(tmp, "t.db"))
            db.initialize()
            app = DryCleaningService(db)
            order = app.new_order(Client("Тест Клієнт", "0671112233"), is_urgent=True)
            item = OrderItem("Сукня", Material.DELICATE, "синя")
            item.add_service(app.get_service(1))
            order.add_item(item)
            number = app.save_order(order)

            loaded = app.get_order(number)
            self.assertIs(loaded.tariff, URGENT)
            self.assertEqual(loaded.price_breakdown(), order.price_breakdown())
            db.close()


if __name__ == "__main__":
    unittest.main()
