# Correcting the stock figure after a physical count.
# One transaction: the correction is saved together with a record of the old and
# new stock in the audit log, or nothing is saved.
import json
from datetime import date

from cash_ops import _run


def adjust_stock(product_id, change, note, user_id=None):
    """Add (positive) or remove (negative) bags so the stock matches a count.

    A reason is required. The stock can never go below zero.
    Returns the stock after the correction.
    """
    if isinstance(change, bool) or not isinstance(change, int) or change == 0:
        raise ValueError("The correction must be a whole number of bags, not zero.")
    note = (note or "").strip()
    if note == "":
        raise ValueError("Give a reason for the correction.")

    def work(conn):
        if conn.execute("SELECT id FROM products WHERE id = ?", (product_id,)).fetchone() is None:
            raise ValueError("Product not found.")
        if user_id is not None and conn.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone() is None:
            raise ValueError("User not found.")
        before = conn.execute(
            "SELECT COALESCE(SUM(quantity), 0) FROM stock_movements WHERE product_id = ?", (product_id,)
        ).fetchone()[0]
        after = before + change
        if after < 0:
            raise ValueError("That would leave less than zero bags in stock.")
        cur = conn.execute(
            """
            INSERT INTO stock_movements (product_id, move_date, kind, quantity, note, created_by)
            VALUES (?, ?, 'adjustment', ?, ?, ?)
            """,
            (product_id, date.today().isoformat(), change, note, user_id),
        )
        conn.execute(
            """
            INSERT INTO audit_log (user_id, table_name, row_id, action, old_values, new_values, reason)
            VALUES (?, 'stock_movements', ?, 'create', ?, ?, ?)
            """,
            (user_id, cur.lastrowid, json.dumps({"stock": before}), json.dumps({"stock": after}), note),
        )
        return after

    return _run(work)
