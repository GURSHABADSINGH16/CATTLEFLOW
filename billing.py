"""Saving a bill. Everything is saved together in ONE transaction, or nothing is.

    save_bill(customer_id, items, payments)  ->  {"sale_id", "bill_no", "total"}

Each item is a dict:
    {"product_id": 1, "quantity": 4, "rate": 100000}                        priced per bag
    {"product_id": 2, "quantity": 4, "rate": 200000,
     "rate_basis": "100kg", "weight_g": 198000}                             priced per 100 kg
(quantity = bags; rate = paise per bag, or paise per 100 kg; weight_g = TOTAL grams of the line.)

Each payment is {"method": "cash" or "upi", "amount": paise}.

What is saved: the bill with the next bill number, a line for each item (with how it was priced),
the bags taken out of stock, and the payments. It is refused (and nothing is saved) if a quantity
is not above zero, if the stock is not enough, if the payments add up to more than the bill, or if
a Walk-in customer does not pay in full.
"""
from datetime import date

import db
import pricing

WALK_IN = "walk-in"
METHODS = ("cash", "upi")


def _whole(value):
    return isinstance(value, int) and not isinstance(value, bool)


def save_bill(customer_id, items, payments):
    if not items:
        raise ValueError("Add at least one product to the bill.")
    conn = db.connect()
    conn.isolation_level = None  # we control BEGIN / COMMIT ourselves
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            result = _save(conn, customer_id, items, payments or [])
            conn.execute("COMMIT")
            return result
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def _save(conn, customer_id, items, payments):
    customer = conn.execute(
        "SELECT id, name FROM customers WHERE id = ? AND is_active = 1", (customer_id,)
    ).fetchone()
    if customer is None:
        raise ValueError("Customer not found.")

    # --- check every line and work out its amount ---
    lines = []
    for item in items:
        product = conn.execute(
            "SELECT id, name FROM products WHERE id = ?", (item.get("product_id"),)
        ).fetchone()
        if product is None:
            raise ValueError("Product not found.")
        quantity, rate = item.get("quantity"), item.get("rate")
        if not _whole(quantity) or quantity <= 0:
            raise ValueError("The number of bags for " + product[1] + " must be above zero.")
        if not _whole(rate) or rate < 0:
            raise ValueError("The rate for " + product[1] + " is not valid.")
        basis = item.get("rate_basis", pricing.BAG)
        pricing.check_basis(basis)
        weight_g = item.get("weight_g") if basis == pricing.PER_100KG else None
        if basis == pricing.PER_100KG and (not _whole(weight_g) or weight_g <= 0):
            raise ValueError("Type the weight for " + product[1] + " (it is priced per 100 kg).")
        lines.append({
            "product_id": product[0], "name": product[1], "quantity": quantity, "rate": rate,
            "basis": basis, "weight_g": weight_g,
            "amount": pricing.line_total(basis, quantity, rate, weight_g),
        })
    total = sum(line["amount"] for line in lines)

    # --- enough stock? (several lines of the same product are added together) ---
    wanted = {}
    names = {}
    for line in lines:
        wanted[line["product_id"]] = wanted.get(line["product_id"], 0) + line["quantity"]
        names[line["product_id"]] = line["name"]
    for product_id, bags in wanted.items():
        in_stock = conn.execute(
            "SELECT COALESCE(SUM(quantity), 0) FROM stock_movements WHERE product_id = ?", (product_id,)
        ).fetchone()[0]
        if bags > in_stock:
            raise ValueError("Only " + str(in_stock) + " bags of " + names[product_id] + " in stock.")

    # --- payments ---
    paid = 0
    for payment in payments:
        if payment.get("method") not in METHODS:
            raise ValueError("A payment must be cash or UPI.")
        if not _whole(payment.get("amount")) or payment["amount"] <= 0:
            raise ValueError("A payment amount must be above zero.")
        paid += payment["amount"]
    if paid > total:
        raise ValueError("The payments add up to more than the bill total.")
    if customer[1].strip().lower() == WALK_IN and paid != total:
        raise ValueError("Walk-in customers must pay the full amount.")

    # --- save ---
    today = date.today().isoformat()
    bill_no = conn.execute("SELECT COALESCE(MAX(bill_no), 0) + 1 FROM sales").fetchone()[0]
    cur = conn.execute(
        "INSERT INTO sales (bill_no, customer_id, sale_date, total) VALUES (?, ?, ?, ?)",
        (bill_no, customer_id, today, total),
    )
    sale_id = cur.lastrowid
    for line in lines:
        item_id = conn.execute(
            """
            INSERT INTO sale_items (sale_id, product_id, quantity, rate, line_total, rate_basis, weight_g)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (sale_id, line["product_id"], line["quantity"], line["rate"], line["amount"],
             line["basis"], line["weight_g"]),
        ).lastrowid
        conn.execute(
            """
            INSERT INTO stock_movements (product_id, move_date, kind, quantity, sale_item_id)
            VALUES (?, ?, 'sale', ?, ?)
            """,
            (line["product_id"], today, -line["quantity"], item_id),
        )
    for payment in payments:
        conn.execute(
            """
            INSERT INTO payments (customer_id, sale_id, pay_date, method, amount)
            VALUES (?, ?, ?, ?, ?)
            """,
            (customer_id, sale_id, today, payment["method"], payment["amount"]),
        )
    return {"sale_id": sale_id, "bill_no": bill_no, "total": total}
