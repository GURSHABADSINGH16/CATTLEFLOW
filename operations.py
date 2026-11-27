# Day-to-day shop operations: stock, payments, voids, and rates.
import json
import sqlite3
from datetime import date

import db


def _transaction(work):
    """Run work(conn) in one transaction. Roll back if any step fails."""
    conn = db.connect()
    # We start and finish the transaction ourselves.
    conn.isolation_level = None
    # Rows can be read by column name: row["status"].
    conn.row_factory = sqlite3.Row
    try:
        # Lock now so checks and writes stay together until commit.
        conn.execute("BEGIN IMMEDIATE")
        try:
            result = work(conn)
            conn.execute("COMMIT")
            return result
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def _blank_to_none(note):
    """Store a missing or blank note as NULL."""
    if note is None:
        return None
    text = str(note).strip()
    if text == "":
        return None
    return text


def _whole_gattas(quantity):
    """Quantity is a positive whole number of gattas."""
    if not isinstance(quantity, int) or isinstance(quantity, bool):
        raise ValueError("Quantity must be a whole number of gattas.")
    if quantity <= 0:
        raise ValueError("Quantity must be greater than zero.")


def _whole_paise(amount, label):
    """Money is a whole number of paise, and cannot be negative."""
    if not isinstance(amount, int) or isinstance(amount, bool):
        raise ValueError(f"{label} must be a whole number of paise.")
    if amount < 0:
        raise ValueError(f"{label} cannot be negative.")


def _add_stock(product_id, quantity, kind, note):
    """Insert one positive stock movement."""
    _whole_gattas(quantity)
    note = _blank_to_none(note)
    move_date = date.today().isoformat()

    def work(conn):
        product = conn.execute(
            "SELECT id FROM products WHERE id = ?",
            (product_id,),
        ).fetchone()
        if product is None:
            raise ValueError("Product not found.")

        # Arrivals and opening stock add gattas, so the quantity is positive.
        cur = conn.execute(
            """
            INSERT INTO stock_movements
                (product_id, move_date, kind, quantity, note)
            VALUES (?, ?, ?, ?, ?)
            """,
            (product_id, move_date, kind, quantity, note),
        )
        return {"movement_id": cur.lastrowid}

    return _transaction(work)


def add_stock_arrival(product_id, quantity, note=None):
    """Record gattas that arrived today."""
    return _add_stock(product_id, quantity, "arrival", note)


def record_opening_stock(product_id, quantity, note=None):
    """Record gattas already on hand when the books start."""
    return _add_stock(product_id, quantity, "opening", note)


def record_customer_payment(customer_id, method, amount, note=None):
    """Save a collection against old udhaar. No bill is attached."""
    method = str(method).strip().lower()
    if method not in ("cash", "upi"):
        raise ValueError("Payment method must be cash or upi.")
    if not isinstance(amount, int) or isinstance(amount, bool):
        raise ValueError("Payment amount must be a whole number of paise.")
    if amount <= 0:
        raise ValueError("Payment amount must be greater than zero.")
    note = _blank_to_none(note)
    pay_date = date.today().isoformat()

    def work(conn):
        customer = conn.execute(
            "SELECT id FROM customers WHERE id = ?",
            (customer_id,),
        ).fetchone()
        if customer is None:
            raise ValueError("Customer not found.")

        # sale_id stays NULL: this money is not for one new bill.
        cur = conn.execute(
            """
            INSERT INTO payments
                (customer_id, sale_id, pay_date, method, amount, note)
            VALUES (?, NULL, ?, ?, ?, ?)
            """,
            (customer_id, pay_date, method, amount, note),
        )
        return {"payment_id": cur.lastrowid}

    return _transaction(work)


def void_bill(sale_id, reason, user_id):
    """Void a bill, its payments, and put the gattas back."""
    if reason is None or str(reason).strip() == "":
        raise ValueError("A void needs a reason.")
    reason = str(reason).strip()
    move_date = date.today().isoformat()

    def work(conn):
        sale = conn.execute(
            """
            SELECT id, bill_no, total, status, void_reason, voided_by
            FROM sales WHERE id = ?
            """,
            (sale_id,),
        ).fetchone()
        if sale is None:
            raise ValueError("Bill not found.")
        if sale["status"] == "voided":
            raise ValueError("This bill is already voided.")

        user = conn.execute(
            "SELECT id FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if user is None:
            raise ValueError("User not found.")

        items = conn.execute(
            """
            SELECT id, product_id, quantity
            FROM sale_items WHERE sale_id = ?
            """,
            (sale_id,),
        ).fetchall()
        payments = conn.execute(
            """
            SELECT id, method, amount, status
            FROM payments
            WHERE sale_id = ? AND status = 'active'
            """,
            (sale_id,),
        ).fetchall()

        conn.execute(
            """
            UPDATE sales
            SET status = 'voided', void_reason = ?, voided_by = ?
            WHERE id = ?
            """,
            (reason, user_id, sale_id),
        )

        # Payments on this bill are voided, not deleted. Udhaar payments stay.
        conn.execute(
            """
            UPDATE payments
            SET status = 'voided'
            WHERE sale_id = ? AND status = 'active'
            """,
            (sale_id,),
        )

        # Each sold line gets its gattas back as a positive sale_void movement.
        for item in items:
            conn.execute(
                """
                INSERT INTO stock_movements
                    (product_id, move_date, kind, quantity, sale_item_id, note)
                VALUES (?, ?, 'sale_void', ?, ?, ?)
                """,
                (item["product_id"], move_date, item["quantity"], item["id"], reason),
            )

        old_sale = {
            "status": sale["status"],
            "void_reason": sale["void_reason"],
            "voided_by": sale["voided_by"],
            "bill_no": sale["bill_no"],
            "total": sale["total"],
        }
        new_sale = {
            "status": "voided",
            "void_reason": reason,
            "voided_by": user_id,
            "bill_no": sale["bill_no"],
            "total": sale["total"],
        }
        _audit(conn, user_id, "sales", sale_id, "void", old_sale, new_sale, reason)

        for payment in payments:
            _audit(
                conn,
                user_id,
                "payments",
                payment["id"],
                "void",
                {"status": payment["status"], "method": payment["method"], "amount": payment["amount"]},
                {"status": "voided", "method": payment["method"], "amount": payment["amount"]},
                reason,
            )

        return {"sale_id": sale_id}

    return _transaction(work)


def set_product_rate(product_id, new_rate):
    """Change a product's default rate and keep the old rate in history."""
    _whole_paise(new_rate, "Rate")

    def work(conn):
        product = conn.execute(
            "SELECT id, default_rate FROM products WHERE id = ?",
            (product_id,),
        ).fetchone()
        if product is None:
            raise ValueError("Product not found.")

        old_rate = product["default_rate"]
        conn.execute(
            "UPDATE products SET default_rate = ? WHERE id = ?",
            (new_rate, product_id),
        )
        # old_rate is NULL the first time a price is set.
        conn.execute(
            """
            INSERT INTO rate_history (product_id, old_rate, new_rate)
            VALUES (?, ?, ?)
            """,
            (product_id, old_rate, new_rate),
        )
        # Every rate change is also an audit row.
        _audit(
            conn,
            None,
            "products",
            product_id,
            "edit",
            {"default_rate": old_rate},
            {"default_rate": new_rate},
            None,
        )
        return {"product_id": product_id, "old_rate": old_rate, "new_rate": new_rate}

    return _transaction(work)


def set_customer_rate(customer_id, product_id, rate):
    """Save the rate this customer pays for one product."""
    _whole_paise(rate, "Rate")

    def work(conn):
        customer = conn.execute(
            "SELECT id FROM customers WHERE id = ?",
            (customer_id,),
        ).fetchone()
        if customer is None:
            raise ValueError("Customer not found.")
        product = conn.execute(
            "SELECT id FROM products WHERE id = ?",
            (product_id,),
        ).fetchone()
        if product is None:
            raise ValueError("Product not found.")

        # One rate per customer and product. A second save replaces the first.
        conn.execute(
            """
            INSERT INTO customer_rates (customer_id, product_id, rate)
            VALUES (?, ?, ?)
            ON CONFLICT (customer_id, product_id) DO UPDATE SET
                rate = excluded.rate,
                updated_at = datetime('now', 'localtime')
            """,
            (customer_id, product_id, rate),
        )
        return {"customer_id": customer_id, "product_id": product_id, "rate": rate}

    return _transaction(work)


def add_product(name, rate=None):
    """Add a product. The name must be unique. Rate is optional."""
    if name is None or str(name).strip() == "":
        raise ValueError("Product name is required.")
    name = str(name).strip()
    if rate is not None:
        _whole_paise(rate, "Rate")

    def work(conn):
        # Same spelling with different capitals still counts as the same product.
        taken = conn.execute(
            "SELECT id FROM products WHERE name = ? COLLATE NOCASE",
            (name,),
        ).fetchone()
        if taken is not None:
            raise ValueError("A product with this name already exists.")

        cur = conn.execute(
            """
            INSERT INTO products (name, default_rate)
            VALUES (?, ?)
            """,
            (name, rate),
        )
        product_id = cur.lastrowid

        # The first price is a change from no rate to this rate.
        if rate is not None:
            conn.execute(
                """
                INSERT INTO rate_history (product_id, old_rate, new_rate)
                VALUES (?, NULL, ?)
                """,
                (product_id, rate),
            )
        return {"product_id": product_id, "name": name}

    return _transaction(work)


def _audit(conn, user_id, table_name, row_id, action, old_values, new_values, reason):
    """Write one audit row. old_values and new_values are stored as JSON."""
    conn.execute(
        """
        INSERT INTO audit_log
            (user_id, table_name, row_id, action, old_values, new_values, reason)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            table_name,
            row_id,
            action,
            json.dumps(old_values),
            json.dumps(new_values),
            reason,
        ),
    )
