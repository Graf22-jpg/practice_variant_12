"""Демонстраційні дані для перевірки пошуку, фільтрації та сортування.

Створює окрему базу (за замовчуванням demo.db), робочу chemclean.db не змінює:

    python demo_data.py            # створити demo.db
    python main.py --db demo.db    # запустити програму з демонстраційною базою

Усі дані додаються через ті самі методи services.py, що й у програмі,
тому проходять усі перевірки бізнес-правил.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from database import Database, DatabaseError
from models import Client, Material, Order, OrderItem, OrderStatus, PaymentMethod
from services import DryCleaningService

CLIENTS = [
    ("Петренко Іван Олексійович", "0671112233"),
    ("Коваль Ольга Петрівна", "0501234567"),
    ("Мельник Петро Іванович", "0931112233"),
    ("Шевченко Олена Василівна", "0662223344"),
    ("Бондаренко Андрій Сергійович", "0973334455"),
    ("Ткаченко Марія Олегівна", "0634445566"),
    ("Кравченко Олег Петрович", "0685556677"),
    ("Oliver Smith", "0956667788"),
]

# (клієнт, дата приймання, терміново, речі [(тип, матеріал, колір, дефекти, ID послуг)], кінцевий стан)
ORDERS = [
    (0, date(2026, 12, 1), False, [("Пальто", Material.NORMAL, "чорне", "", [1, 4])], OrderStatus.ISSUED),
    (1, date(2026, 12, 2), True, [("Сукня шовкова", Material.DELICATE, "синя", "пляма від вина", [1, 5])], OrderStatus.ISSUED),
    (2, date(2026, 12, 3), False, [("Куртка", Material.LEATHER_FUR, "коричнева", "потертий рукав", [6])], OrderStatus.IN_PROGRESS),
    (3, date(2026, 12, 4), False, [("Костюм", Material.DELICATE, "сірий", "", [1, 4]),
                                   ("Сорочка", Material.NORMAL, "біла", "пляма на комірі", [3, 4])], OrderStatus.READY),
    (4, date(2026, 12, 5), False, [("Шуба", Material.LEATHER_FUR, "чорна", "", [6])], OrderStatus.ACCEPTED),
    (5, date(2026, 12, 6), True, [("Пуховик", Material.NORMAL, "червоний", "", [2])], OrderStatus.CANCELLED),
    (6, date(2026, 12, 7), False, [("Штани", Material.NORMAL, "чорні", "", [3, 4])], OrderStatus.IN_PROGRESS),
    (7, date(2026, 12, 8), False, [("Coat", Material.DELICATE, "beige", "", [1])], OrderStatus.READY),
    (0, date(2026, 12, 9), True, [("Сорочка", Material.NORMAL, "блакитна", "", [3]),
                                  ("Краватка", Material.DELICATE, "синя", "пляма", [5])], OrderStatus.ACCEPTED),
    (1, date(2026, 12, 10), False, [("Пальто кашемірове", Material.DELICATE, "бежеве", "", [1])], OrderStatus.ACCEPTED),
]

PATH_TO = {
    OrderStatus.ACCEPTED: [],
    OrderStatus.IN_PROGRESS: [OrderStatus.IN_PROGRESS],
    OrderStatus.READY: [OrderStatus.IN_PROGRESS, OrderStatus.READY],
    OrderStatus.ISSUED: [OrderStatus.IN_PROGRESS, OrderStatus.READY],
    OrderStatus.CANCELLED: [],
}


def fill(app: DryCleaningService) -> None:
    app.add_service("Чистка взуття", "200", 2)
    app.add_service("Фарбування", "450", 4)
    app.set_service_active(8, False)                     # «Фарбування» більше не надається

    clients = [app.register_client(name, phone) for name, phone in CLIENTS]
    for client_index, accepted_at, urgent, items, final in ORDERS:
        client = app.get_client(clients[client_index].id)
        order = Order(client, is_urgent=urgent, accepted_at=accepted_at)
        for item_type, material, color, defects, service_ids in items:
            item = OrderItem(item_type, material, color, defects)
            for service_id in service_ids:
                item.add_service(app.get_service(service_id))
            order.add_item(item)
        number = app.save_order(order)
        for status in PATH_TO[final]:
            app.change_order_status(number, status)
        if final is OrderStatus.ISSUED:
            app.issue_order(number, PaymentMethod.CASH)
        elif final is OrderStatus.CANCELLED:
            app.cancel_order(number, "клієнт передумав")


def main() -> None:
    parser = argparse.ArgumentParser(description="Створити базу з демонстраційними даними.")
    parser.add_argument("path", nargs="?", default="demo.db", help="файл бази (за замовчуванням demo.db)")
    args = parser.parse_args()
    path = Path(args.path)
    if path.exists():
        print(f"Файл {path} уже існує. Вкажіть інше ім'я або видаліть файл вручну.")
        sys.exit(1)
    try:
        with Database(path) as db:
            db.initialize()
            fill(DryCleaningService(db))
    except DatabaseError as error:
        print(error)
        sys.exit(1)
    print(f"Створено {path}: {len(CLIENTS)} клієнтів, 8 послуг, {len(ORDERS)} замовлень.")
    print(f"Запуск: python main.py --db {path}")


if __name__ == "__main__":
    main()
