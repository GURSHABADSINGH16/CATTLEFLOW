# Sales, money and product figures for any range of days. Read only.
# Uses the same definitions as reports.py (the end-of-day report), added up
# day by day, so a one-day range always matches the Day Report.
from datetime import date

import db

MAX_DAYS = 400


def _parse(text, label):
    message = label + " must be written as year-month-day."
    try:
        parsed = date.fromisoformat((text or "").strip())
    except ValueError:
        raise ValueError(message)
    if parsed.isoformat() != text.strip():
        raise ValueError(message)
    return parsed


def report_for(start, end):
    """Everything for the days from start to end (both included, 'YYYY-MM-DD').

    Amounts are in paise. Raises ValueError for bad dates or a range that is too long.
    """
    first, last = _parse(start, "From date"), _parse(end, "To date")
    if last < first:
        raise ValueError("The 'To' date is before the 'From' date.")
    if (last - first).days + 1 > MAX_DAYS:
        raise ValueError("Pick a range of at most " + str(MAX_DAYS) + " days.")
    start, end = first.isoformat(), last.isoformat()

    conn = db.connect()
    try:
        def rows(sql):
            return conn.execute(sql, (start, end)).fetchall()

        days = {}

        def day(key):
            return days.setdefault(key, {
                "date": key, "sales": 0, "cash": 0, "upi": 0, "udhaar": 0, "collected": 0, "out": 0,
            })

        for key, total in rows(
            "SELECT sale_date, SUM(total) FROM sales WHERE status = 'active' "
            "AND sale_date BETWEEN ? AND ? GROUP BY sale_date"
        ):
            day(key)["sales"] = total
            day(key)["udhaar"] = total  # reduced below by what was paid the same day
        for key, paid in rows(
            """
            SELECT s.sale_date, SUM(p.amount)
            FROM payments p JOIN sales s ON s.id = p.sale_id
            WHERE s.status = 'active' AND p.status = 'active' AND p.pay_date = s.sale_date
              AND s.sale_date BETWEEN ? AND ?
            GROUP BY s.sale_date
            """
        ):
            day(key)["udhaar"] -= paid
        for key, method, amount, collected in rows(
            """
            SELECT pay_date, method, SUM(amount), SUM(CASE WHEN sale_id IS NULL THEN amount ELSE 0 END)
            FROM payments WHERE status = 'active' AND pay_date BETWEEN ? AND ?
            GROUP BY pay_date, method
            """
        ):
            day(key)["cash" if method == "cash" else "upi"] += amount
            day(key)["collected"] += collected
        withdrawals = 0
        supplier = 0
        for key, category, amount in rows(
            """
            SELECT exp_date, category, SUM(amount) FROM expenses
            WHERE status = 'active' AND exp_date BETWEEN ? AND ?
            GROUP BY exp_date, category
            """
        ):
            day(key)["out"] += amount
            if category == "withdrawal":
                withdrawals += amount
            elif category == "supplier_payment":
                supplier += amount

        products = [
            {"name": name, "bags": bags, "amount": amount}
            for name, bags, amount in rows(
                """
                SELECT p.name, SUM(si.quantity), SUM(si.line_total)
                FROM sale_items si
                JOIN sales s ON s.id = si.sale_id
                JOIN products p ON p.id = si.product_id
                WHERE s.status = 'active' AND s.sale_date BETWEEN ? AND ?
                GROUP BY p.id ORDER BY SUM(si.line_total) DESC
                """
            )
        ]
        customers = [
            {"name": name, "bills": bills, "total": total}
            for name, bills, total in rows(
                """
                SELECT c.name, COUNT(*), SUM(s.total)
                FROM sales s JOIN customers c ON c.id = s.customer_id
                WHERE s.status = 'active' AND s.sale_date BETWEEN ? AND ?
                GROUP BY c.id ORDER BY SUM(s.total) DESC LIMIT 10
                """
            )
        ]
    finally:
        conn.close()

    day_rows = [days[key] for key in sorted(days)]
    totals = {key: sum(d[key] for d in day_rows) for key in ("sales", "cash", "upi", "udhaar", "collected", "out")}
    totals["withdrawals"] = withdrawals
    totals["supplier_payments"] = supplier
    return {"start": start, "end": end, "days": day_rows, "totals": totals,
            "products": products, "customers": customers}
