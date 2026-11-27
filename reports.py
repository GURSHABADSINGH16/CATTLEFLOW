# Read-only reports. Voided bills, payments, and expenses are left out.
import sqlite3
from datetime import date

import db


def _read(work):
    """Run work(conn) for reading. This connection cannot write."""
    conn = db.connect()
    conn.isolation_level = None
    # Rows can be read by column name: row["name"].
    conn.row_factory = sqlite3.Row
    # Block inserts and updates on this connection.
    conn.execute("PRAGMA query_only = ON")
    try:
        # One snapshot, so the figures match each other.
        conn.execute("BEGIN")
        try:
            return work(conn)
        finally:
            conn.execute("ROLLBACK")
    finally:
        conn.close()


def _check_date(day):
    """Accept only a 'YYYY-MM-DD' string."""
    if not isinstance(day, str):
        raise ValueError("Date must be in year-month-day form.")
    try:
        parsed = date.fromisoformat(day)
    except ValueError:
        raise ValueError("Date must be in year-month-day form.")
    if parsed.isoformat() != day:
        raise ValueError("Date must be in year-month-day form.")
    return day


def daily_sales(day):
    """List every active bill on that day, plus the day's total sales.

    Paid and pending are the bill's own figures. A later payment still
    counts toward that bill. Voided bills are skipped.
    """
    day = _check_date(day)

    def work(conn):
        sales = conn.execute(
            """
            SELECT s.id, s.bill_no, s.customer_id, c.name AS customer, s.total,
                   COALESCE((
                       SELECT SUM(amount) FROM payments
                       WHERE sale_id = s.id AND status = 'active'
                   ), 0) AS paid
            FROM sales s
            JOIN customers c ON c.id = s.customer_id
            WHERE s.sale_date = ? AND s.status = 'active'
            ORDER BY s.bill_no
            """,
            (day,),
        ).fetchall()

        bills = []
        total_sales = 0
        for sale in sales:
            item_rows = conn.execute(
                """
                SELECT p.name AS product, si.quantity, si.rate, si.line_total
                FROM sale_items si
                JOIN products p ON p.id = si.product_id
                WHERE si.sale_id = ?
                ORDER BY si.id
                """,
                (sale["id"],),
            ).fetchall()
            paid = sale["paid"]
            total = sale["total"]
            total_sales += total
            bills.append({
                "bill_no": sale["bill_no"],
                "customer_id": sale["customer_id"],
                "customer": sale["customer"],
                "items": [dict(item) for item in item_rows],
                "total": total,
                "paid": paid,
                "pending": total - paid,
            })
        return {"date": day, "bills": bills, "total_sales": total_sales}

    return _read(work)


def daily_stock(day):
    """Opening stock, arrivals, gattas sold, and closing stock for each product.

    Opening is what was already there, plus an opening entry dated today.
    Sold is gattas on active bills only. A voided sale is ignored, including
    the stock movement that put those gattas back.
    Closing = opening + arrivals + adjustments - sold.
    """
    day = _check_date(day)

    def work(conn):
        rows = conn.execute(
            """
            SELECT
                p.id AS product_id,
                p.name,
                COALESCE(SUM(CASE
                    WHEN m.id IS NOT NULL
                     AND (m.move_date < ? OR (m.move_date = ? AND m.kind = 'opening'))
                     AND NOT (
                         m.kind IN ('sale', 'sale_void') AND s.status = 'voided'
                     )
                    THEN m.quantity ELSE 0 END), 0) AS opening_stock,
                COALESCE(SUM(CASE
                    WHEN m.move_date = ? AND m.kind = 'arrival'
                    THEN m.quantity ELSE 0 END), 0) AS arrivals,
                COALESCE((
                    SELECT SUM(si.quantity)
                    FROM sale_items si
                    JOIN sales sa ON sa.id = si.sale_id
                    WHERE si.product_id = p.id
                      AND sa.sale_date = ?
                      AND sa.status = 'active'
                ), 0) AS quantity_sold,
                COALESCE(SUM(CASE
                    WHEN m.move_date = ? AND m.kind = 'adjustment'
                    THEN m.quantity ELSE 0 END), 0) AS adjustments
            FROM products p
            LEFT JOIN stock_movements m ON m.product_id = p.id
            LEFT JOIN sale_items linked ON linked.id = m.sale_item_id
            LEFT JOIN sales s ON s.id = linked.sale_id
            GROUP BY p.id
            ORDER BY p.name
            """,
            (day, day, day, day, day),
        ).fetchall()

        products = []
        for row in rows:
            opening = row["opening_stock"]
            arrivals = row["arrivals"]
            sold = row["quantity_sold"]
            adjustments = row["adjustments"]
            products.append({
                "product_id": row["product_id"],
                "name": row["name"],
                "opening_stock": opening,
                "arrivals": arrivals,
                "quantity_sold": sold,
                "adjustments": adjustments,
                "closing_stock": opening + arrivals + adjustments - sold,
            })
        return {"date": day, "products": products}

    return _read(work)


def daily_money(day):
    """Cash, UPI, udhaar, collections, and expenses for one day.

    Cash received is every active cash payment that day, including cash
    collected against old udhaar. Collections are also shown on their own.
    Udhaar given is the part of that day's bills not paid on that same day.
    Closing cash = opening cash + cash received - cash expenses.
    UPI expenses stay in the expense totals, but they are not in the drawer.
    """
    day = _check_date(day)

    def work(conn):
        cash_received = _sum_payments(conn, day, method="cash")
        upi_received = _sum_payments(conn, day, method="upi")
        collections = _sum_payments(conn, day, collections_only=True)
        supplier_payments = _sum_expenses(conn, day, "supplier_payment")
        other_expenses = _sum_expenses(conn, day, "expense")
        withdrawals = _sum_expenses(conn, day, "withdrawal")
        # Only cash leaves the drawer. UPI expenses are reported above.
        cash_expenses = _sum_expenses(conn, day, method="cash")

        sales_total = conn.execute(
            """
            SELECT COALESCE(SUM(total), 0) AS total
            FROM sales
            WHERE sale_date = ? AND status = 'active'
            """,
            (day,),
        ).fetchone()["total"]
        paid_same_day = conn.execute(
            """
            SELECT COALESCE(SUM(p.amount), 0) AS paid
            FROM payments p
            JOIN sales s ON s.id = p.sale_id
            WHERE s.sale_date = ? AND s.status = 'active'
              AND p.status = 'active' AND p.pay_date = ?
            """,
            (day, day),
        ).fetchone()["paid"]

        opening_cash = _opening_cash(conn, day)
        return {
            "date": day,
            "cash_received": cash_received,
            "upi_received": upi_received,
            "udhaar_given": sales_total - paid_same_day,
            "collections": collections,
            "supplier_payments": supplier_payments,
            "other_expenses": other_expenses,
            "withdrawals": withdrawals,
            "opening_cash": opening_cash,
            "closing_cash": opening_cash + cash_received - cash_expenses,
        }

    return _read(work)


def customer_balances(only_owing=False):
    """Outstanding for each customer. Set only_owing to hide zero balances.

    Outstanding is active bills minus active payments. Voided rows are
    already left out of v_customer_balance.
    """
    def work(conn):
        rows = conn.execute(
            """
            SELECT customer_id, name, outstanding
            FROM v_customer_balance
            WHERE (? = 0 OR outstanding > 0)
            ORDER BY name
            """,
            (1 if only_owing else 0,),
        ).fetchall()
        return [dict(row) for row in rows]

    return _read(work)


def customer_statement(customer_id):
    """One customer's bills and payments, oldest first, with a running balance.

    Sales, money received on a bill, and old-udhaar collections stay in
    separate figures. A sale raises the balance. Either kind of payment
    lowers it.
    """
    def work(conn):
        customer = conn.execute(
            "SELECT id, name FROM customers WHERE id = ?",
            (customer_id,),
        ).fetchone()
        if customer is None:
            raise ValueError("Customer not found.")

        events = []
        sales = conn.execute(
            """
            SELECT id, bill_no, sale_date, total
            FROM sales
            WHERE customer_id = ? AND status = 'active'
            """,
            (customer_id,),
        ).fetchall()
        for sale in sales:
            events.append({
                "id": sale["id"],
                "date": sale["sale_date"],
                "kind": "sale",
                "bill_no": sale["bill_no"],
                "sales": sale["total"],
                "received": 0,
                "collection": 0,
            })

        payments = conn.execute(
            """
            SELECT p.id, p.pay_date, p.amount, p.sale_id, s.bill_no
            FROM payments p
            LEFT JOIN sales s ON s.id = p.sale_id
            WHERE p.customer_id = ? AND p.status = 'active'
            """,
            (customer_id,),
        ).fetchall()
        for payment in payments:
            # No sale_id means this was collected against old udhaar.
            is_collection = payment["sale_id"] is None
            events.append({
                "id": payment["id"],
                "date": payment["pay_date"],
                "kind": "collection" if is_collection else "payment",
                "bill_no": None if is_collection else payment["bill_no"],
                "sales": 0,
                "received": 0 if is_collection else payment["amount"],
                "collection": payment["amount"] if is_collection else 0,
            })

        # Bills before payments on the same day, then the order they were saved.
        events.sort(key=lambda row: (row["date"], 0 if row["kind"] == "sale" else 1, row["id"]))

        balance = 0
        rows = []
        total_sales = 0
        total_received = 0
        total_collections = 0
        for event in events:
            balance += event["sales"] - event["received"] - event["collection"]
            total_sales += event["sales"]
            total_received += event["received"]
            total_collections += event["collection"]
            rows.append({
                "date": event["date"],
                "kind": event["kind"],
                "bill_no": event["bill_no"],
                "sales": event["sales"],
                "received": event["received"],
                "collection": event["collection"],
                "balance": balance,
            })

        return {
            "customer_id": customer["id"],
            "name": customer["name"],
            "rows": rows,
            "total_sales": total_sales,
            "total_received": total_received,
            "total_collections": total_collections,
            "outstanding": balance,
        }

    return _read(work)


def _sum_payments(conn, day, method=None, collections_only=False):
    """Sum active payments on one day. Collections are payments with no bill."""
    sql = """
        SELECT COALESCE(SUM(amount), 0) AS total
        FROM payments
        WHERE status = 'active' AND pay_date = ?
    """
    params = [day]
    if method is not None:
        sql += " AND method = ?"
        params.append(method)
    if collections_only:
        sql += " AND sale_id IS NULL"
    return conn.execute(sql, params).fetchone()["total"]


def _sum_expenses(conn, day, category=None, method=None):
    """Sum active expenses on one day. Pass method='cash' for the drawer."""
    sql = """
        SELECT COALESCE(SUM(amount), 0) AS total
        FROM expenses
        WHERE status = 'active' AND exp_date = ?
    """
    params = [day]
    if category is not None:
        sql += " AND category = ?"
        params.append(category)
    if method is not None:
        sql += " AND method = ?"
        params.append(method)
    return conn.execute(sql, params).fetchone()["total"]


def _cash_change(conn, start, end):
    """Cash in minus cash out from start up to, but not including, end."""
    received = conn.execute(
        """
        SELECT COALESCE(SUM(amount), 0) AS total
        FROM payments
        WHERE status = 'active' AND method = 'cash'
          AND pay_date >= ? AND pay_date < ?
        """,
        (start, end),
    ).fetchone()["total"]
    spent = conn.execute(
        """
        SELECT COALESCE(SUM(amount), 0) AS total
        FROM expenses
        WHERE status = 'active' AND method = 'cash'
          AND exp_date >= ? AND exp_date < ?
        """,
        (start, end),
    ).fetchone()["total"]
    return received - spent


def _opening_cash(conn, day):
    """Opening cash recorded for this morning, or carried forward from the last one."""
    recorded = conn.execute(
        "SELECT opening_cash FROM daily_closing WHERE day = ?",
        (day,),
    ).fetchone()
    if recorded is not None:
        return recorded["opening_cash"]

    previous = conn.execute(
        """
        SELECT day, opening_cash
        FROM daily_closing
        WHERE day < ?
        ORDER BY day DESC
        LIMIT 1
        """,
        (day,),
    ).fetchone()
    if previous is None:
        # No morning count yet. Start from zero and apply earlier cash.
        return _cash_change(conn, "0000-01-01", day)
    return previous["opening_cash"] + _cash_change(conn, previous["day"], day)
