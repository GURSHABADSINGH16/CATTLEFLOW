# Saves one bill: the sale, its lines, stock, and payments.
from datetime import date

import db


def save_bill(customer_id, items, payments):
    """Save a bill. If any step fails, nothing is written.

    items: [{"product_id", "quantity", "rate"}, ...]
        quantity is gattas, rate is paise per gatta.
    payments: [{"method", "amount"}, ...]
        method is "cash" or "upi", amount is paise.
    Returns a dict with sale_id, bill_no, and total (paise).
    """
    if not items:
        raise ValueError("A bill needs at least one item.")

    # Work out each line before we touch the database.
    lines = []
    needed = {}
    total = 0
    for item in items:
        product_id = item["product_id"]
        quantity = item["quantity"]
        rate = item["rate"]

        # Gattas and paise are whole numbers. Reject fractions and negatives.
        if not isinstance(quantity, int) or isinstance(quantity, bool):
            raise ValueError("Quantity must be a whole number of gattas.")
        if quantity <= 0:
            raise ValueError("Quantity must be greater than zero.")
        if not isinstance(rate, int) or isinstance(rate, bool):
            raise ValueError("Rate must be a whole number of paise.")
        if rate < 0:
            raise ValueError("Rate cannot be negative.")

        line_total = quantity * rate
        total += line_total
        lines.append((product_id, quantity, rate, line_total))
        # Two lines of the same product both draw from the same stock.
        needed[product_id] = needed.get(product_id, 0) + quantity

    paid = 0
    clean_payments = []
    for payment in payments:
        method = str(payment["method"]).strip().lower()
        amount = payment["amount"]
        if method not in ("cash", "upi"):
            raise ValueError("Payment method must be cash or upi.")
        if not isinstance(amount, int) or isinstance(amount, bool):
            raise ValueError("Payment amount must be a whole number of paise.")
        if amount <= 0:
            raise ValueError("Payment amount must be greater than zero.")
        paid += amount
        clean_payments.append((method, amount))

    # A customer cannot hand over more money than the bill.
    if paid > total:
        raise ValueError("Payments are more than the bill total.")

    conn = db.connect()
    # We start and finish the transaction ourselves.
    conn.isolation_level = None
    try:
        # Lock now so the bill number and the stock check stay ours until commit.
        conn.execute("BEGIN IMMEDIATE")
        try:
            customer = conn.execute(
                "SELECT name FROM customers WHERE id = ?",
                (customer_id,),
            ).fetchone()
            if customer is None:
                raise ValueError("Customer not found.")

            # Walk-in has no udhaar account, so the bill must be paid in full.
            if customer[0] == "Walk-in" and paid != total:
                raise ValueError("Walk-in customers must pay the full amount.")

            # v_stock is the running total of gattas. A sale must not take it below zero.
            for product_id, quantity in needed.items():
                stock = conn.execute(
                    "SELECT name, gattas_in_stock FROM v_stock WHERE product_id = ?",
                    (product_id,),
                ).fetchone()
                if stock is None:
                    raise ValueError("Product not found.")
                if stock[1] - quantity < 0:
                    raise ValueError(f"Not enough {stock[0]} in stock.")

            # Next bill number. Voided bills keep their numbers, so we never reuse one.
            row = conn.execute(
                "SELECT COALESCE(MAX(bill_no), 0) + 1 FROM sales"
            ).fetchone()
            bill_no = row[0]
            sale_date = date.today().isoformat()

            cur = conn.execute(
                """
                INSERT INTO sales (bill_no, customer_id, sale_date, total)
                VALUES (?, ?, ?, ?)
                """,
                (bill_no, customer_id, sale_date, total),
            )
            sale_id = cur.lastrowid

            for product_id, quantity, rate, line_total in lines:
                cur = conn.execute(
                    """
                    INSERT INTO sale_items
                        (sale_id, product_id, quantity, rate, line_total)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (sale_id, product_id, quantity, rate, line_total),
                )
                sale_item_id = cur.lastrowid

                # Stock is a sum. A sale is stored as a negative number of gattas.
                conn.execute(
                    """
                    INSERT INTO stock_movements
                        (product_id, move_date, kind, quantity, sale_item_id)
                    VALUES (?, ?, 'sale', ?, ?)
                    """,
                    (product_id, sale_date, -quantity, sale_item_id),
                )

            for method, amount in clean_payments:
                conn.execute(
                    """
                    INSERT INTO payments
                        (customer_id, sale_id, pay_date, method, amount)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (customer_id, sale_id, sale_date, method, amount),
                )

            conn.execute("COMMIT")
            return {"sale_id": sale_id, "bill_no": bill_no, "total": total}
        except Exception:
            # Any failed check or insert undoes the whole bill.
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()
