# Money-out and cash-drawer operations.
# Each function does its work in one transaction: all of it saves, or none of it.
import json
from datetime import date

import db

EXPENSE_CATEGORIES = ("supplier_payment", "expense", "withdrawal")
PAYMENT_METHODS = ("cash", "upi")


def _run(work):
    """Run work(conn) in one transaction. Commit if it works, roll back if not."""
    conn = db.connect()
    conn.isolation_level = None  # we control BEGIN / COMMIT ourselves
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            result = work(conn)
            conn.execute("COMMIT")
            return result
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def _check_day(day):
    """Accept only a 'YYYY-MM-DD' string."""
    message = "Date must be in year-month-day form."
    if not isinstance(day, str):
        raise ValueError(message)
    try:
        parsed = date.fromisoformat(day)
    except ValueError:
        raise ValueError(message)
    if parsed.isoformat() != day:
        raise ValueError(message)
    return day


def _check_paise(amount, label, allow_zero=False):
    """Amounts are whole numbers of paise. True/False are not amounts."""
    if isinstance(amount, bool) or not isinstance(amount, int):
        raise ValueError(label + " must be a whole number of paise.")
    if amount < 0 or (amount == 0 and not allow_zero):
        raise ValueError(label + " must be greater than zero." if not allow_zero
                         else label + " cannot be negative.")
    return amount


def _check_user(conn, user_id):
    """A user id is optional, but if given it must exist."""
    if user_id is None:
        return
    row = conn.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise ValueError("User not found.")


def _audit(conn, user_id, row_id, action, old, new):
    """Record what changed, with old and new values as JSON."""
    conn.execute(
        """
        INSERT INTO audit_log (user_id, table_name, row_id, action, old_values, new_values)
        VALUES (?, 'daily_closing', ?, ?, ?, ?)
        """,
        (
            user_id,
            row_id,
            action,
            None if old is None else json.dumps(old),
            json.dumps(new),
        ),
    )


def add_expense(category, payee, method, amount, description=None,
                exp_date=None, user_id=None):
    """Record money going out: a supplier payment, an expense, or a withdrawal.

    Amount is in paise. The date defaults to today. Returns the new expense id.
    """
    if category not in EXPENSE_CATEGORIES:
        raise ValueError("Category must be one of: " + ", ".join(EXPENSE_CATEGORIES))
    if method not in PAYMENT_METHODS:
        raise ValueError("Method must be cash or upi.")
    _check_paise(amount, "Amount")
    exp_date = date.today().isoformat() if exp_date is None else _check_day(exp_date)

    def work(conn):
        _check_user(conn, user_id)
        cur = conn.execute(
            """
            INSERT INTO expenses
                (exp_date, category, payee, method, amount, description, created_by)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (exp_date, category, payee, method, amount, description, user_id),
        )
        return cur.lastrowid

    return _run(work)


def set_opening_cash(day, opening_cash, user_id=None):
    """Record the cash in the drawer at the start of a day (paise).

    If the day already has an entry it is updated, and the old and new
    values go to the audit log.
    """
    day = _check_day(day)
    _check_paise(opening_cash, "Opening cash", allow_zero=True)

    def work(conn):
        _check_user(conn, user_id)
        old = conn.execute(
            "SELECT rowid, opening_cash FROM daily_closing WHERE day = ?", (day,)
        ).fetchone()
        if old is None:
            conn.execute(
                "INSERT INTO daily_closing (day, opening_cash) VALUES (?, ?)",
                (day, opening_cash),
            )
            row_id = conn.execute(
                "SELECT rowid FROM daily_closing WHERE day = ?", (day,)
            ).fetchone()[0]
            _audit(conn, user_id, row_id, "create", None, {"opening_cash": opening_cash})
        elif old[1] != opening_cash:
            conn.execute(
                "UPDATE daily_closing SET opening_cash = ? WHERE day = ?",
                (opening_cash, day),
            )
            _audit(conn, user_id, old[0], "edit",
                   {"opening_cash": old[1]}, {"opening_cash": opening_cash})

    _run(work)


def set_counted_cash(day, counted_cash, user_id=None, notes=None):
    """Record the cash actually counted at the end of the day (paise).

    The day must already have an opening cash entry. Counting again
    replaces the earlier count, and the change is logged.
    """
    day = _check_day(day)
    _check_paise(counted_cash, "Counted cash", allow_zero=True)

    def work(conn):
        _check_user(conn, user_id)
        old = conn.execute(
            "SELECT rowid, counted_cash, notes FROM daily_closing WHERE day = ?", (day,)
        ).fetchone()
        if old is None:
            raise ValueError("Set opening cash for this day first.")
        conn.execute(
            """
            UPDATE daily_closing
            SET counted_cash = ?, notes = COALESCE(?, notes),
                closed_by = ?, closed_at = datetime('now', 'localtime')
            WHERE day = ?
            """,
            (counted_cash, notes, user_id, day),
        )
        _audit(conn, user_id, old[0], "edit",
               {"counted_cash": old[1], "notes": old[2]},
               {"counted_cash": counted_cash, "notes": notes if notes is not None else old[2]})

    _run(work)
