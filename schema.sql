-- Cattle-feed shop app: SQLite schema (v1 draft)
-- Conventions:
--   * Money is stored as INTEGER paise (Rs 1 = 100), so there are no rounding errors.
--   * Quantity is INTEGER gattas.
--   * Nothing important is ever DELETEd: bills and payments are voided, edits go to audit_log.
--   * The app must run:  PRAGMA foreign_keys = ON;  PRAGMA journal_mode = WAL;  on every connection.
--   * Everything starts empty: no rates, no stock, no customers (except the Walk-in row).

PRAGMA foreign_keys = ON;

-- ---------- Users and roles ----------
CREATE TABLE users (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('admin', 'operator')),
    pin_hash      TEXT NOT NULL,
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- ---------- Products and rates ----------
CREATE TABLE products (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL UNIQUE,            -- Feed, Khal, Binola, Choker
    default_rate  INTEGER,                         -- paise (per bag or per 100 kg, see rate_basis); NULL until you set it
    rate_basis    TEXT NOT NULL DEFAULT 'bag',     -- 'bag' = rate per bag, '100kg' = rate per 100 kg
    is_active     INTEGER NOT NULL DEFAULT 1
);

-- Every change to a default rate is logged here.
CREATE TABLE rate_history (
    id            INTEGER PRIMARY KEY,
    product_id    INTEGER NOT NULL REFERENCES products(id),
    old_rate      INTEGER,
    new_rate      INTEGER NOT NULL,
    changed_by    INTEGER REFERENCES users(id),
    changed_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- ---------- Customers ----------
CREATE TABLE customers (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    phone         TEXT,
    notes         TEXT,
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX idx_customers_name ON customers(name);

-- Customer-specific rate overrides (take priority over products.default_rate).
CREATE TABLE customer_rates (
    customer_id   INTEGER NOT NULL REFERENCES customers(id),
    product_id    INTEGER NOT NULL REFERENCES products(id),
    rate          INTEGER NOT NULL,                -- paise per gatta
    updated_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    PRIMARY KEY (customer_id, product_id)
);

-- ---------- Sales (bills) ----------
CREATE TABLE sales (
    id            INTEGER PRIMARY KEY,
    bill_no       INTEGER NOT NULL UNIQUE,         -- sequential, assigned by the app
    customer_id   INTEGER NOT NULL REFERENCES customers(id),
    sale_date     TEXT NOT NULL,                   -- 'YYYY-MM-DD' (business day)
    created_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    total         INTEGER NOT NULL CHECK (total >= 0),   -- paise
    status        TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'voided')),
    void_reason   TEXT,
    voided_by     INTEGER REFERENCES users(id),
    created_by    INTEGER REFERENCES users(id),
    printed_at    TEXT                             -- NULL = not printed yet (printing is separate from saving)
);
CREATE INDEX idx_sales_date ON sales(sale_date);
CREATE INDEX idx_sales_customer ON sales(customer_id);

-- Each product line on a bill. 'rate' is the rate ACTUALLY used, frozen forever.
CREATE TABLE sale_items (
    id            INTEGER PRIMARY KEY,
    sale_id       INTEGER NOT NULL REFERENCES sales(id),
    product_id    INTEGER NOT NULL REFERENCES products(id),
    quantity      INTEGER NOT NULL CHECK (quantity > 0),  -- gattas
    rate          INTEGER NOT NULL CHECK (rate >= 0),     -- paise per bag, or per 100 kg (see rate_basis)
    line_total    INTEGER NOT NULL CHECK (line_total >= 0),
    rate_basis    TEXT NOT NULL DEFAULT 'bag',            -- how this line was priced: 'bag' or '100kg'
    weight_g      INTEGER                                 -- total grams of the line (per-100-kg lines only)
);
CREATE INDEX idx_sale_items_sale ON sale_items(sale_id);

-- ---------- Payments received ----------
-- One bill can have several rows (cash + UPI, or partial now and more later).
-- sale_id set      -> money paid against that bill
-- sale_id NULL     -> collection against the customer's old udhaar
CREATE TABLE payments (
    id            INTEGER PRIMARY KEY,
    customer_id   INTEGER NOT NULL REFERENCES customers(id),
    sale_id       INTEGER REFERENCES sales(id),
    pay_date      TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    method        TEXT NOT NULL CHECK (method IN ('cash', 'upi')),
    amount        INTEGER NOT NULL CHECK (amount > 0),
    note          TEXT,
    status        TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'voided')),
    created_by    INTEGER REFERENCES users(id)
);
CREATE INDEX idx_payments_customer ON payments(customer_id);
CREATE INDEX idx_payments_date ON payments(pay_date);

-- ---------- Stock ----------
-- Current stock = SUM(quantity) per product. Sales are negative, arrivals positive.
CREATE TABLE stock_movements (
    id            INTEGER PRIMARY KEY,
    product_id    INTEGER NOT NULL REFERENCES products(id),
    move_date     TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    kind          TEXT NOT NULL CHECK (kind IN ('opening', 'arrival', 'sale', 'sale_void', 'adjustment')),
    quantity      INTEGER NOT NULL CHECK (quantity <> 0),  -- signed gattas
    sale_item_id  INTEGER REFERENCES sale_items(id),
    note          TEXT,
    created_by    INTEGER REFERENCES users(id)
);
CREATE INDEX idx_stock_product_date ON stock_movements(product_id, move_date);

-- ---------- Money going out ----------
CREATE TABLE expenses (
    id            INTEGER PRIMARY KEY,
    exp_date      TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    category      TEXT NOT NULL CHECK (category IN ('supplier_payment', 'expense', 'withdrawal')),
    payee         TEXT,                            -- supplier or person
    method        TEXT NOT NULL CHECK (method IN ('cash', 'upi')),
    amount        INTEGER NOT NULL CHECK (amount > 0),
    description   TEXT,
    status        TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'voided')),
    created_by    INTEGER REFERENCES users(id)
);
CREATE INDEX idx_expenses_date ON expenses(exp_date);

-- ---------- End of day ----------
CREATE TABLE daily_closing (
    day            TEXT PRIMARY KEY,               -- 'YYYY-MM-DD'
    opening_cash   INTEGER NOT NULL,
    counted_cash   INTEGER,                        -- physically counted at close
    notes          TEXT,
    closed_by      INTEGER REFERENCES users(id),
    closed_at      TEXT
);

-- ---------- Audit trail ----------
-- Every correction (edit, void, rate change) writes a row here with old and new values.
CREATE TABLE audit_log (
    id            INTEGER PRIMARY KEY,
    at            TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    user_id       INTEGER REFERENCES users(id),
    table_name    TEXT NOT NULL,
    row_id        INTEGER NOT NULL,
    action        TEXT NOT NULL,                   -- 'edit', 'void', 'create'
    old_values    TEXT,                            -- JSON
    new_values    TEXT,                            -- JSON
    reason        TEXT
);

-- ---------- Handy views ----------
CREATE VIEW v_stock AS
SELECT p.id AS product_id, p.name,
       COALESCE(SUM(m.quantity), 0) AS gattas_in_stock
FROM products p
LEFT JOIN stock_movements m ON m.product_id = p.id
GROUP BY p.id;

-- Udhaar balance = active bills minus active payments.
CREATE VIEW v_customer_balance AS
SELECT c.id AS customer_id, c.name,
       COALESCE((SELECT SUM(total)  FROM sales    WHERE customer_id = c.id AND status = 'active'), 0)
     - COALESCE((SELECT SUM(amount) FROM payments WHERE customer_id = c.id AND status = 'active'), 0)
       AS outstanding
FROM customers c;

-- Per-bill paid and pending amounts.
CREATE VIEW v_sale_status AS
SELECT s.id AS sale_id, s.bill_no, s.customer_id, s.total,
       COALESCE((SELECT SUM(amount) FROM payments
                 WHERE sale_id = s.id AND status = 'active'), 0) AS paid,
       s.total - COALESCE((SELECT SUM(amount) FROM payments
                 WHERE sale_id = s.id AND status = 'active'), 0) AS pending
FROM sales s
WHERE s.status = 'active';

-- ---------- Seed data (no rates, no stock) ----------
INSERT INTO products (name) VALUES ('Feed'), ('Khal'), ('Binola'), ('Choker');
INSERT INTO customers (name) VALUES ('Walk-in');
