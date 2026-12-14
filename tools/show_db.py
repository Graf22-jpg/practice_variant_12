"""Показ вмісту бази SQLite для демонстрації: таблиці, зв'язки, одне замовлення.

База відкривається лише для читання, нічого не змінюється.

Запуск з кореня проєкту:
    python tools/show_db.py                      # chemclean.db
    python tools/show_db.py demo.db              # інша база
    python tools/show_db.py demo.db 11           # + усі записи замовлення №11 з пов'язаних таблиць
"""
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def print_rows(title: str, cursor: sqlite3.Cursor) -> None:
    rows = cursor.fetchall()
    names = [d[0] for d in cursor.description]
    print(f"\n{title}")
    if not rows:
        print("  (немає записів)")
        return
    widths = [max(len(str(n)), *(len(str(r[i])) for r in rows)) for i, n in enumerate(names)]
    print("  " + " | ".join(str(n).ljust(w) for n, w in zip(names, widths)))
    print("  " + "-+-".join("-" * w for w in widths))
    for r in rows:
        print("  " + " | ".join(str(v).ljust(w) for v, w in zip(r, widths)))


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "chemclean.db"
    if not path.is_file():
        print(f"Файл бази {path} не знайдено. Спочатку запустіть програму: python main.py")
        return
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)   # лише читання
    try:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid")]
        print(f"База даних: {path}")
        print("\nТаблиці та кількість записів:")
        for t in tables:
            print(f"  {t:<22} {conn.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]:>5}")

        print("\nЗв'язки (зовнішні ключі):")
        for t in tables:
            for fk in conn.execute(f"PRAGMA foreign_key_list({t})"):
                print(f"  {t + '.' + fk[3]:<34} → {fk[2] + '.' + fk[4]:<24} ON DELETE {fk[6]}")

        triggers = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")]
        print("\nТригери: " + ", ".join(triggers))

        if len(sys.argv) > 2:
            number = int(sys.argv[2])
            print_rows(f"orders (замовлення №{number}):", conn.execute(
                """SELECT o.order_id, c.full_name AS client, o.accepted_at, o.ready_date, o.is_urgent,
                          o.discount, o.total_price, o.status, o.issued_at
                   FROM orders o JOIN clients c ON c.client_id = o.client_id
                   WHERE o.order_id = ?""", (number,)))
            print_rows("order_items:", conn.execute(
                "SELECT item_id, item_type, material, color, defects, price FROM order_items WHERE order_id = ?",
                (number,)))
            print_rows("order_item_services (ціна на момент оформлення):", conn.execute(
                """SELECT ois.item_id, s.name AS service, ois.price_snapshot, s.base_price AS price_now
                   FROM order_item_services ois
                   JOIN services s ON s.service_id = ois.service_id
                   JOIN order_items i ON i.item_id = ois.item_id
                   WHERE i.order_id = ?""", (number,)))
            print_rows("order_status_history:", conn.execute(
                "SELECT status, changed_at, comment FROM order_status_history WHERE order_id = ? ORDER BY history_id",
                (number,)))
            print_rows("payments:", conn.execute(
                "SELECT amount, method, paid_at FROM payments WHERE order_id = ?", (number,)))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
