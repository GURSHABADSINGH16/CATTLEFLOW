"""Practice mode for the New Sale screen.   Run it with:   py demo_run.py

It opens the screen on a SEPARATE file called demo.db, filled with made-up
products, rates, stock and customers. Your real shop.db is only read (to copy
its table layout) and is never changed. Delete demo.db to start the demo over.
"""
import os
import sqlite3

import db
import migrate

HERE = os.path.dirname(os.path.abspath(__file__))
DEMO_DB = os.path.join(HERE, "demo.db")

# Made-up practice data (rates are in paise: 200000 = Rs 2,000).
# (name, rate in paise, bags in stock, how it is priced: 'bag' or '100kg')
DEMO_PRODUCTS = [
    ("Feed", 200000, 100, "bag"),
    ("Khal", 350000, 50, "100kg"),
    ("Binola", 280000, 30, "100kg"),
    ("Choker", 190000, 40, "bag"),
]
DEMO_CUSTOMERS = ["Walk-in", "Vikrant", "Hans Raj", "Ramesh"]


def _connect_to(path):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _build_demo():
    """Create demo.db with the same tables as shop.db, then add practice data."""
    real = db.connect()
    layout = real.execute(
        "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    real.close()

    temp_path = DEMO_DB + ".building"
    if os.path.exists(temp_path):
        os.remove(temp_path)
    conn = _connect_to(temp_path)
    for (statement,) in layout:
        conn.execute(statement)
    migrate.ensure_schema(conn)  # in case shop.db has the older layout
    for name, rate, stock, basis in DEMO_PRODUCTS:
        cur = conn.execute("INSERT INTO products (name, default_rate, rate_basis) VALUES (?, ?, ?)", (name, rate, basis))
        conn.execute(
            "INSERT INTO stock_movements (product_id, move_date, kind, quantity, note) "
            "VALUES (?, date('now', 'localtime'), 'opening', ?, 'demo')",
            (cur.lastrowid, stock),
        )
    for name in DEMO_CUSTOMERS:
        conn.execute("INSERT INTO customers (name) VALUES (?)", (name,))
    # One customer-specific rate, so you can see that working: Hans Raj pays less for Feed.
    conn.execute(
        "INSERT INTO customer_rates (customer_id, product_id, rate) "
        "SELECT c.id, p.id, 195000 FROM customers c, products p "
        "WHERE c.name = 'Hans Raj' AND p.name = 'Feed'"
    )
    conn.execute("INSERT INTO users (name, role, pin_hash) VALUES ('Demo', 'admin', 'x')")
    conn.commit()
    conn.close()
    os.replace(temp_path, DEMO_DB)


if not os.path.exists(DEMO_DB):
    _build_demo()
_conn = _connect_to(DEMO_DB)
migrate.ensure_schema(_conn)  # an older demo.db is brought up to date, nothing is lost
_conn.close()

# From here on, every part of the app talks to demo.db instead of shop.db.
db.connect = lambda: _connect_to(DEMO_DB)

import main_window  # noqa: E402  (imported after the switch on purpose)

main_window.run("CattleFlow - PRACTICE MODE (demo.db, not your real data)", backup_on_close=False, print_to_pdf=True)
