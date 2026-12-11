"""Робота з базою даних SQLite (модуль sqlite3).

Модуль відповідає лише за зберігання: з'єднання, створення таблиць,
початкове заповнення прайс-листа й транзакції. Бізнес-правил тут немає,
їх перевіряють models.py та services.py.

Структура таблиць відповідає docs/er-diagram.png та docs/data-model.md.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).with_name("chemclean.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS clients (
    client_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name     TEXT    NOT NULL,
    phone         TEXT    NOT NULL UNIQUE,
    registered_at TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS services (
    service_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL UNIQUE,
    base_price    NUMERIC NOT NULL CHECK (base_price > 0 AND base_price <= 100000),
    duration_days INTEGER NOT NULL CHECK (duration_days BETWEEN 1 AND 30),
    is_active     INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS orders (
    order_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id   INTEGER NOT NULL REFERENCES clients (client_id) ON DELETE CASCADE,
    accepted_at TEXT    NOT NULL,
    ready_date  TEXT    NOT NULL,
    is_urgent   INTEGER NOT NULL DEFAULT 0 CHECK (is_urgent IN (0, 1)),
    discount    NUMERIC NOT NULL DEFAULT 0,
    total_price NUMERIC NOT NULL,
    status      TEXT    NOT NULL
                CHECK (status IN ('ACCEPTED', 'IN_PROGRESS', 'READY', 'ISSUED', 'CANCELLED')),
    issued_at   TEXT
);

CREATE TABLE IF NOT EXISTS order_items (
    item_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id  INTEGER NOT NULL REFERENCES orders (order_id) ON DELETE CASCADE,
    item_type TEXT    NOT NULL,
    material  TEXT    NOT NULL CHECK (material IN ('NORMAL', 'DELICATE', 'LEATHER_FUR')),
    color     TEXT    NOT NULL,
    defects   TEXT,
    price     NUMERIC NOT NULL
);

CREATE TABLE IF NOT EXISTS order_item_services (
    item_id        INTEGER NOT NULL REFERENCES order_items (item_id) ON DELETE CASCADE,
    service_id     INTEGER NOT NULL REFERENCES services (service_id) ON DELETE RESTRICT,
    price_snapshot NUMERIC NOT NULL,
    PRIMARY KEY (item_id, service_id)
);

CREATE TABLE IF NOT EXISTS order_status_history (
    history_id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id   INTEGER NOT NULL REFERENCES orders (order_id) ON DELETE CASCADE,
    status     TEXT    NOT NULL
               CHECK (status IN ('ACCEPTED', 'IN_PROGRESS', 'READY', 'ISSUED', 'CANCELLED')),
    changed_at TEXT    NOT NULL,
    comment    TEXT
);

CREATE TABLE IF NOT EXISTS payments (
    payment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id   INTEGER NOT NULL UNIQUE REFERENCES orders (order_id) ON DELETE CASCADE,
    amount     NUMERIC NOT NULL CHECK (amount > 0),
    method     TEXT    NOT NULL CHECK (method IN ('CASH', 'CARD')),
    paid_at    TEXT    NOT NULL
);

-- Машина станів замовлення на рівні БД (docs/states.md).
-- Дублює ALLOWED_TRANSITIONS із models.py: навіть прямий SQL-запит
-- не може створити замовлення не в початковому стані чи виконати заборонений перехід.
CREATE TRIGGER IF NOT EXISTS trg_orders_initial_status
BEFORE INSERT ON orders
WHEN NEW.status <> 'ACCEPTED'
BEGIN
    SELECT RAISE(ABORT, 'Нове замовлення має починатися зі стану ACCEPTED');
END;

CREATE TRIGGER IF NOT EXISTS trg_orders_status_transition
BEFORE UPDATE OF status ON orders
WHEN NEW.status <> OLD.status
 AND OLD.status || '>' || NEW.status NOT IN (
        'ACCEPTED>IN_PROGRESS', 'ACCEPTED>CANCELLED', 'IN_PROGRESS>READY', 'READY>ISSUED')
BEGIN
    SELECT RAISE(ABORT, 'Недопустимий перехід статусу замовлення');
END;

CREATE TRIGGER IF NOT EXISTS trg_orders_issued_date
BEFORE UPDATE OF status ON orders
WHEN NEW.status = 'ISSUED' AND NEW.issued_at IS NULL
BEGIN
    SELECT RAISE(ABORT, 'Для стану ISSUED потрібна дата видачі');
END;

CREATE INDEX IF NOT EXISTS idx_orders_client ON orders (client_id);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders (status);
CREATE INDEX IF NOT EXISTS idx_items_order   ON order_items (order_id);
CREATE INDEX IF NOT EXISTS idx_history_order ON order_status_history (order_id);
"""

# FR-10: початковий прайс-лист (назва, ціна в грн, тривалість у днях)
DEFAULT_SERVICES: list[tuple[str, str, int]] = [
    ("Хімчистка", "300.00", 3),
    ("Аквачистка", "250.00", 2),
    ("Прання", "120.00", 1),
    ("Прасування", "80.00", 1),
    ("Виведення плям", "150.00", 2),
    ("Чистка шкіри та хутра", "600.00", 5),
]


def _ufold(value):
    """SQL-функція UFOLD: рядок без урахування регістру (str.casefold)."""
    return value.casefold() if isinstance(value, str) else value


_UK_ALPHABET = "абвгґдеєжзиіїйклмнопрстуфхцчшщьюя"
_UK_ORDER = {ch: i for i, ch in enumerate(_UK_ALPHABET)}


def _uk_sort_key(text: str) -> list[tuple[int, int]]:
    """Ключ сортування за українським алфавітом; латиниця й інші символи — після кирилиці."""
    key = []
    for ch in text.casefold().replace("ʼ", "").replace("'", "").replace("’", ""):
        if ch in _UK_ORDER:
            key.append((1, _UK_ORDER[ch]))
        elif ch.isspace():
            key.append((0, 0))
        else:
            key.append((2, ord(ch)))
    return key


def _uk_collation(a: str, b: str) -> int:
    ka, kb = _uk_sort_key(a), _uk_sort_key(b)
    return (ka > kb) - (ka < kb)


def like_pattern(text: str) -> str:
    """Шаблон для «містить текст» у LIKE … ESCAPE '\\': символи % і _ шукаються буквально."""
    escaped = text.casefold().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class DatabaseError(Exception):
    """Помилка роботи з базою даних (E-19). Повідомлення зрозуміле користувачу."""


# Зрозумілі пояснення для обмежень SQLite (текст помилки sqlite3 -> повідомлення)
_CONSTRAINT_MESSAGES = [
    ("UNIQUE constraint failed: clients.phone", "клієнт з таким телефоном уже існує"),
    ("UNIQUE constraint failed: services.name", "послуга з такою назвою вже є"),
    ("UNIQUE constraint failed: payments.order_id", "це замовлення вже оплачено"),
    ("UNIQUE constraint failed: order_item_services", "цю послугу вже додано до речі"),
    ("UNIQUE constraint failed", "запис із такими даними вже існує"),
    ("FOREIGN KEY constraint failed", "запис пов'язаний з іншими даними або посилається на неіснуючий запис"),
    ("CHECK constraint failed", "значення не відповідає обмеженням таблиці"),
    ("NOT NULL constraint failed", "не заповнено обов'язкове поле"),
]


def translate_error(error: Exception) -> str:
    """Перетворює помилку sqlite3 на повідомлення українською (E-19)."""
    text = str(error)
    if isinstance(error, OverflowError):
        return "Помилка бази даних: число завелике для збереження."
    if isinstance(error, sqlite3.IntegrityError):
        for pattern, message in _CONSTRAINT_MESSAGES:
            if pattern in text:
                return f"Помилка бази даних: {message}."
        return f"Помилка бази даних: {text}."          # повідомлення тригера (RAISE)
    if isinstance(error, sqlite3.OperationalError) and "locked" in text:
        return "Помилка бази даних: база зайнята іншою програмою. Спробуйте ще раз."
    if isinstance(error, sqlite3.DatabaseError) and "not a database" in text:
        return "Помилка бази даних: файл бази пошкоджений або не є базою SQLite."
    if isinstance(error, sqlite3.OperationalError) and "unable to open" in text:
        return "Помилка бази даних: файл неможливо відкрити (немає доступу або вказано папку замість файла)."
    return f"Помилка бази даних: {text}."


class Database:
    """З'єднання з SQLite та службові операції над ним."""

    def __init__(self, path: str | Path = DEFAULT_DB_PATH) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            folder = Path(self.path).absolute().parent
            if not folder.is_dir():                              # BUG-03
                raise DatabaseError(
                    f"Не вдалося відкрити базу даних {self.path}: папки {folder} не існує.")
        try:
            self.connection = sqlite3.connect(self.path, timeout=5)
            self.connection.row_factory = sqlite3.Row
            self.connection.execute("PRAGMA foreign_keys = ON;")
            # Вбудовані LOWER() і LIKE у SQLite не враховують регістр лише для латиниці.
            # UFOLD(text) робить це для будь-якої мови (кирилиця теж) прямо в SQL-запитах.
            self.connection.create_function("UFOLD", 1, _ufold, deterministic=True)
            # Сортування текстів за українським алфавітом: ORDER BY … COLLATE UK
            self.connection.create_collation("UK", _uk_collation)
        except sqlite3.Error as error:
            raise DatabaseError(f"Не вдалося відкрити базу даних {self.path}. {translate_error(error)}") from error

    def initialize(self) -> None:
        """Створює таблиці, якщо їх ще немає (FR-29), і заповнює прайс-лист (FR-10)."""
        try:
            with self.connection:
                self.connection.executescript(SCHEMA)
            if self.fetch_one("SELECT COUNT(*) AS n FROM services")["n"] == 0:
                with self.transaction() as cur:
                    cur.executemany(
                        "INSERT INTO services (name, base_price, duration_days) VALUES (?, ?, ?)",
                        DEFAULT_SERVICES,
                    )
        except (sqlite3.Error, OverflowError) as error:
            raise DatabaseError(f"Не вдалося підготувати базу даних. {translate_error(error)}") from error

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Cursor]:
        """Кілька змін як одна операція: commit при успіху, rollback при помилці (E-19)."""
        cursor = self.connection.cursor()
        try:
            yield cursor
            self.connection.commit()
        except (sqlite3.Error, OverflowError) as error:
            self.connection.rollback()
            raise DatabaseError(translate_error(error)) from error
        except Exception:
            self.connection.rollback()
            raise
        finally:
            cursor.close()

    # Усі запити параметризовані: значення передаються через «?»
    def fetch_one(self, sql: str, params: tuple = ()) -> sqlite3.Row | None:
        try:
            return self.connection.execute(sql, params).fetchone()
        except (sqlite3.Error, OverflowError) as error:
            raise DatabaseError(translate_error(error)) from error

    def fetch_all(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        try:
            return self.connection.execute(sql, params).fetchall()
        except (sqlite3.Error, OverflowError) as error:
            raise DatabaseError(translate_error(error)) from error

    def execute(self, sql: str, params: tuple = ()) -> int:
        """Виконує одну зміну в окремій транзакції. Повертає id вставленого рядка."""
        with self.transaction() as cur:
            cur.execute(sql, params)
            return cur.lastrowid

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> Database:
        return self

    def __exit__(self, *exc) -> None:
        self.close()
