# Everything the Admin "Day Report" tab shows for one day. Read only.
# The money figures come from reports.py, so they always match the end-of-day reports.
import db
import reports

CATEGORY_NAMES = {
    "supplier_payment": "Supplier payment",
    "expense": "Expense",
    "withdrawal": "Withdrawal (personal)",
}
METHOD_NAMES = {"cash": "Cash", "upi": "UPI"}


def _clock(created_at):
    """'2026-11-25 20:15:03' -> '20:15'."""
    text = str(created_at or "")
    return text[11:16] if len(text) >= 16 else ""


def _query(sql, params):
    conn = db.connect()
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def day_data(day):
    """Gather the whole day: summary, bills, money history, and who owes money.

    Amounts are in paise. Raises ValueError if the day is not 'YYYY-MM-DD'.
    """
    money = reports.daily_money(day)  # also checks the date
    sales = reports.daily_sales(day)

    # --- bills of the day (with the time each was made) ---
    times = {
        row[0]: _clock(row[1])
        for row in _query(
            "SELECT bill_no, created_at FROM sales WHERE sale_date = ? AND status = 'active'",
            (day,),
        )
    }
    bills = []
    for bill in sales["bills"]:
        bills.append({
            "bill_no": bill["bill_no"],
            "time": times.get(bill["bill_no"], ""),
            "customer": bill["customer"],
            "items": ", ".join(i["product"] + " x" + str(i["quantity"]) for i in bill["items"]),
            "total": bill["total"],
            "paid": bill["paid"],
            "pending": bill["pending"],
        })

    # --- money history, newest first, like a payment app ---
    history = []
    for created, method, amount, bill_no, customer, sale_id in _query(
        """
        SELECT p.created_at, p.method, p.amount, s.bill_no, c.name, p.sale_id
        FROM payments p
        JOIN customers c ON c.id = p.customer_id
        LEFT JOIN sales s ON s.id = p.sale_id
        WHERE p.status = 'active' AND p.pay_date = ?
        """,
        (day,),
    ):
        if sale_id is None:
            kind, details = "Old udhaar collected", customer
        else:
            kind = METHOD_NAMES[method] + " received"
            details = customer + " (bill " + str(bill_no) + ")"
        history.append({
            "stamp": created, "time": _clock(created), "type": kind, "details": details,
            "method": METHOD_NAMES[method], "amount": amount, "direction": "in",
        })
    for created, category, payee, method, amount, description in _query(
        """
        SELECT created_at, category, payee, method, amount, description
        FROM expenses WHERE status = 'active' AND exp_date = ?
        """,
        (day,),
    ):
        details = " - ".join(part for part in (payee, description) if part)
        history.append({
            "stamp": created, "time": _clock(created), "type": CATEGORY_NAMES[category],
            "details": details, "method": METHOD_NAMES[method], "amount": amount,
            "direction": "out",
        })
    history.sort(key=lambda row: str(row["stamp"]), reverse=True)

    counted = _query("SELECT counted_cash FROM daily_closing WHERE day = ?", (day,))
    return {
        "day": day,
        "opening_cash": money["opening_cash"],
        "counted_cash": counted[0][0] if counted else None,
        "closing_cash": money["closing_cash"],
        "total_sales": sales["total_sales"],
        "cash_received": money["cash_received"],
        "upi_received": money["upi_received"],
        "udhaar_given": money["udhaar_given"],
        "collections": money["collections"],
        "money_out": money["supplier_payments"] + money["other_expenses"] + money["withdrawals"],
        "withdrawals": money["withdrawals"],
        "bills": bills,
        "history": history,
        "owing": reports.customer_balances(only_owing=True),
    }
