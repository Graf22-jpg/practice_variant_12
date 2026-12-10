"""Тести машини станів замовлення (docs/states.md).

Запуск: python -m unittest discover tests
"""

import itertools
import os
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import Database, DatabaseError  # noqa: E402
from models import (  # noqa: E402
    ALLOWED_TRANSITIONS,
    INITIAL_STATUS,
    BusinessRuleError,
    Client,
    InvalidTransitionError,
    Material,
    Order,
    OrderItem,
    OrderStatus,
    PaymentMethod,
    Service,
)
from services import DryCleaningService  # noqa: E402

ALL_PAIRS = list(itertools.product(OrderStatus, OrderStatus))
ALLOWED_PAIRS = {(a, b) for a, targets in ALLOWED_TRANSITIONS.items() for b in targets}
FORBIDDEN_PAIRS = [(a, b) for a, b in ALL_PAIRS if a is not b and (a, b) not in ALLOWED_PAIRS]


def make_order(status: OrderStatus = INITIAL_STATUS) -> Order:
    client = Client("Тест Клієнт", "0671112233", client_id=1)
    item = OrderItem("Пальто", Material.NORMAL, "чорне")
    item.add_service(Service("Хімчистка", 300, 3, service_id=1))
    order = Order(client, accepted_at=date(2026, 12, 1), status=status)
    order.items.append(item)
    return order


class OrderStateModelTests(unittest.TestCase):
    """Перевірка переходів у класі Order."""

    def test_new_order_starts_in_initial_state(self):
        self.assertIs(make_order().status, OrderStatus.ACCEPTED)

    def test_full_happy_path(self):
        order = make_order()
        for target in (OrderStatus.IN_PROGRESS, OrderStatus.READY):
            order.change_status(target)
        self.assertTrue(order.issue(payment_confirmed=True, issued_at=date(2026, 12, 4)))
        self.assertIs(order.status, OrderStatus.ISSUED)
        self.assertEqual(order.issued_at, date(2026, 12, 4))

    def test_every_allowed_transition_is_accepted(self):
        for current, target in ALLOWED_PAIRS:
            with self.subTest(f"{current.name} -> {target.name}"):
                order = make_order(current)
                order.change_status(target)
                self.assertIs(order.status, target)

    def test_every_forbidden_transition_is_rejected(self):
        self.assertEqual(len(FORBIDDEN_PAIRS), 16)
        for current, target in FORBIDDEN_PAIRS:
            with self.subTest(f"{current.name} -> {target.name}"):
                order = make_order(current)
                with self.assertRaises(InvalidTransitionError):
                    order.change_status(target)
                self.assertIs(order.status, current, "стан не повинен змінитися")

    def test_final_states_have_no_exits(self):
        self.assertTrue(OrderStatus.ISSUED.is_final)
        self.assertTrue(OrderStatus.CANCELLED.is_final)
        self.assertFalse(any(s.is_final for s in (
            OrderStatus.ACCEPTED, OrderStatus.IN_PROGRESS, OrderStatus.READY)))

    def test_cancel_only_from_accepted(self):
        make_order(OrderStatus.ACCEPTED).cancel()
        for status in (OrderStatus.IN_PROGRESS, OrderStatus.READY, OrderStatus.ISSUED):
            with self.subTest(status.name), self.assertRaises(BusinessRuleError):
                make_order(status).cancel()

    def test_issue_without_payment_keeps_state(self):
        order = make_order(OrderStatus.READY)
        self.assertFalse(order.issue(payment_confirmed=False))
        self.assertIs(order.status, OrderStatus.READY)


class OrderStatePersistenceTests(unittest.TestCase):
    """Збереження стану в SQLite та захист переходів на рівні бази даних."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.tmp.name, "test.db"))
        self.db.initialize()
        self.app = DryCleaningService(self.db)
        client = self.app.register_client("Тест Клієнт", "0671112233")
        order = self.app.new_order(client)
        item = OrderItem("Пальто", Material.NORMAL, "чорне")
        item.add_service(self.app.get_service(1))
        order.add_item(item)
        self.number = self.app.save_order(order)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def stored_status(self) -> str:
        return self.db.fetch_one(
            "SELECT status FROM orders WHERE order_id = ?", (self.number,))["status"]

    def test_state_and_history_are_saved(self):
        self.app.change_order_status(self.number, OrderStatus.IN_PROGRESS)
        self.app.change_order_status(self.number, OrderStatus.READY)
        self.app.issue_order(self.number, PaymentMethod.CARD)

        self.db.close()                                   # «перезапуск програми»
        self.db = Database(self.db.path)
        self.app = DryCleaningService(self.db)
        self.assertIs(self.app.get_order(self.number).status, OrderStatus.ISSUED)
        history = [r["status"] for r in self.app.get_status_history(self.number)]
        self.assertEqual(history, ["ACCEPTED", "IN_PROGRESS", "READY", "ISSUED"])

    def test_forbidden_transition_via_service_changes_nothing(self):
        with self.assertRaises(InvalidTransitionError):
            self.app.change_order_status(self.number, OrderStatus.READY)
        self.assertEqual(self.stored_status(), "ACCEPTED")
        self.assertEqual(len(self.app.get_status_history(self.number)), 1)

    def test_db_trigger_matches_model_for_all_pairs(self):
        """Тригер SQLite дозволяє рівно ті переходи, що й ALLOWED_TRANSITIONS."""
        for current, target in ALL_PAIRS:
            if current is target:
                continue
            with self.subTest(f"{current.name} -> {target.name}"):
                # ставимо вихідний стан в обхід тригера (лише для тесту)
                self.db.connection.execute("DROP TRIGGER trg_orders_status_transition")
                self.db.execute("UPDATE orders SET status = ?, issued_at = '2026-12-04' "
                                "WHERE order_id = ?", (current.name, self.number))
                self.db.initialize()                      # тригер створюється знову
                update = lambda: self.db.execute(
                    "UPDATE orders SET status = ? WHERE order_id = ?", (target.name, self.number))
                if (current, target) in ALLOWED_PAIRS:
                    update()
                    self.assertEqual(self.stored_status(), target.name)
                else:
                    with self.assertRaises(DatabaseError):
                        update()
                    self.assertEqual(self.stored_status(), current.name)

    def test_db_rejects_order_created_in_non_initial_state(self):
        with self.assertRaises(DatabaseError):
            self.db.execute(
                """INSERT INTO orders (client_id, accepted_at, ready_date, is_urgent,
                                       discount, total_price, status)
                   VALUES (1, '2026-12-01', '2026-12-04', 0, 0, 100, 'READY')""")

    def test_db_requires_issue_date_for_issued_state(self):
        self.app.change_order_status(self.number, OrderStatus.IN_PROGRESS)
        self.app.change_order_status(self.number, OrderStatus.READY)
        with self.assertRaises(DatabaseError):
            self.db.execute("UPDATE orders SET status = 'ISSUED' WHERE order_id = ?", (self.number,))
        self.assertEqual(self.stored_status(), "READY")


if __name__ == "__main__":
    unittest.main()
