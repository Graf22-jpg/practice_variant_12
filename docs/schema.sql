-- SQL-схема бази даних chemclean.db (SQLite)
-- Таблиці створюються програмно: database.py, Database.initialize()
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
