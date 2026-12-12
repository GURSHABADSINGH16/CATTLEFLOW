"""Tests reports.py on a throwaway database, using made-up sample data.

Run it from the CattleFlow folder with:   py test_reports.py

Your real shop.db is only READ (to copy its table layout). It is never changed.
All amounts are in paise (Rs 1 = 100). The rates and names below are test data only.
"""
import os
import shutil
import sqlite3
import tempfile
from datetime import date

import db

# ---- 1. Build a throwaway database with the same tables as shop.db ----
real = db.connect()
layout = real.execute(
    "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'"
).fetchall()
real.close()

TMP_DIR = tempfile.mkdtemp()
TEST_DB = os.path.join(TMP_DIR, "test_shop.db")


def _test_connect():
    conn = sqlite3.connect(TEST_DB)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


setup = _test_connect()
for (statement,) in layout:
    setup.execute(statement)
import migrate  # noqa: E402
migrate.ensure_schema(setup)  # the copied layout may be an older one: bring it up to date
setup.executemany("INSERT INTO products (name) VALUES (?)",
                  [("Feed",), ("Khal",), ("Binola",), ("Choker",)])
setup.executemany("INSERT INTO customers (name) VALUES (?)",
                  [("Walk-in",), ("Vikrant",), ("Hans Raj",), ("Ramesh",)])
setup.execute("INSERT INTO users (name, role, pin_hash) VALUES ('Tester', 'admin', 'x')")
setup.commit()
setup.close()

# From here on, every module talks to the throwaway database.
db.connect = _test_connect

import billing      # noqa: E402
import cash_ops     # noqa: E402
import operations   # noqa: E402
import reports      # noqa: E402

FEED, KHAL, BINOLA, CHOKER = 1, 2, 3, 4
WALKIN, VIKRANT, HANS, RAMESH = 1, 2, 3, 4
USER = 1
today = date.today().isoformat()

failures = []


def check(name, actual, expected):
    if actual == expected:
        print("PASS  ", name)
    else:
        print("FAIL  ", name, "-> got", actual, "but expected", expected)
        failures.append(name)


def expect_error(name, fn, *args):
    try:
        fn(*args)
    except ValueError:
        print("PASS  ", name)
    else:
        print("FAIL  ", name, "-> was not rejected")
        failures.append(name)


def line(product, quantity, rate):
    return {"product_id": product, "quantity": quantity, "rate": rate}


def pay(method, amount):
    return {"method": method, "amount": amount}


# ---- 2. Sample data ----
operations.record_opening_stock(FEED, 100)
operations.record_opening_stock(KHAL, 50)
operations.record_opening_stock(CHOKER, 40)
operations.add_stock_arrival(FEED, 20)
cash_ops.set_opening_cash(today, 1_000_000, USER)

# Bill 1: Walk-in, all cash.            Feed 4 x 2000 + Choker 3 x 1900 = 13,700
b1 = billing.save_bill(WALKIN, [line(FEED, 4, 200_000), line(CHOKER, 3, 190_000)],
                       [pay("cash", 1_370_000)])
# Bill 2: Vikrant, cash + UPI.          Khal 2 x 6000 = 12,000
b2 = billing.save_bill(VIKRANT, [line(KHAL, 2, 600_000)],
                       [pay("cash", 500_000), pay("upi", 700_000)])
# Bill 3: Hans Raj, part payment.       Feed 5 x 2000 = 10,000, pays 4,000 UPI
b3 = billing.save_bill(HANS, [line(FEED, 5, 200_000)], [pay("upi", 400_000)])
# Bill 4: Ramesh, full udhaar.          Choker 2 x 1900 = 3,800, pays nothing
b4 = billing.save_bill(RAMESH, [line(CHOKER, 2, 190_000)], [])
# Bill 5: Vikrant, then voided.         Khal 1 x 6000 = 6,000
b5 = billing.save_bill(VIKRANT, [line(KHAL, 1, 600_000)], [pay("cash", 600_000)])
operations.void_bill(b5["sale_id"], "test void", USER)

# Hans Raj pays 2,000 cash against his old udhaar (not a new sale).
operations.record_customer_payment(HANS, "cash", 200_000, "old udhaar")

# Money going out.
cash_ops.add_expense("supplier_payment", "Test supplier", "cash", 300_000, "test")
cash_ops.add_expense("expense", "Electricity", "upi", 50_000, "test")
cash_ops.add_expense("withdrawal", "Owner", "cash", 100_000, "test")

# ---- 3. daily_sales ----
sales = reports.daily_sales(today)
bills = {b["bill_no"]: b for b in sales["bills"]}
check("sales: four active bills", len(sales["bills"]), 4)
check("sales: voided bill is not listed", b5["bill_no"] in bills, False)
check("sales: total sales", sales["total_sales"], 3_950_000)
check("sales: bill 1 paid / pending", (bills[b1["bill_no"]]["paid"], bills[b1["bill_no"]]["pending"]), (1_370_000, 0))
check("sales: bill 2 paid / pending", (bills[b2["bill_no"]]["paid"], bills[b2["bill_no"]]["pending"]), (1_200_000, 0))
check("sales: bill 3 paid / pending", (bills[b3["bill_no"]]["paid"], bills[b3["bill_no"]]["pending"]), (400_000, 600_000))
check("sales: bill 4 paid / pending", (bills[b4["bill_no"]]["paid"], bills[b4["bill_no"]]["pending"]), (0, 380_000))

# ---- 4. daily_stock ----
stock = {p["name"]: p for p in reports.daily_stock(today)["products"]}
check("stock: Feed opening/arrivals/sold/closing",
      tuple(stock["Feed"][k] for k in ("opening_stock", "arrivals", "quantity_sold", "closing_stock")),
      (100, 20, 9, 111))
check("stock: Khal (voided bill ignored)",
      tuple(stock["Khal"][k] for k in ("opening_stock", "arrivals", "quantity_sold", "closing_stock")),
      (50, 0, 2, 48))
check("stock: Choker",
      tuple(stock["Choker"][k] for k in ("opening_stock", "arrivals", "quantity_sold", "closing_stock")),
      (40, 0, 5, 35))
check("stock: Binola all zero",
      tuple(stock["Binola"][k] for k in ("opening_stock", "arrivals", "quantity_sold", "closing_stock")),
      (0, 0, 0, 0))

# ---- 5. daily_money ----
money = reports.daily_money(today)
check("money: cash received", money["cash_received"], 2_070_000)
check("money: UPI received", money["upi_received"], 1_100_000)
check("money: collections", money["collections"], 200_000)
check("money: udhaar given", money["udhaar_given"], 980_000)
check("money: supplier payments", money["supplier_payments"], 300_000)
check("money: other expenses", money["other_expenses"], 50_000)
check("money: withdrawals", money["withdrawals"], 100_000)
check("money: opening cash", money["opening_cash"], 1_000_000)
check("money: closing cash (UPI expense not in drawer)", money["closing_cash"], 2_670_000)

# ---- 6. customer_balances and customer_statement ----
balances = {r["name"]: r["outstanding"] for r in reports.customer_balances()}
check("balances: Walk-in", balances["Walk-in"], 0)
check("balances: Vikrant (voided bill ignored)", balances["Vikrant"], 0)
check("balances: Hans Raj", balances["Hans Raj"], 400_000)
check("balances: Ramesh", balances["Ramesh"], 380_000)
owing = {r["name"] for r in reports.customer_balances(only_owing=True)}
check("balances: only owing", owing, {"Hans Raj", "Ramesh"})

st = reports.customer_statement(HANS)
check("statement: Hans Raj row kinds", [r["kind"] for r in st["rows"]], ["sale", "payment", "collection"])
check("statement: running balance", [r["balance"] for r in st["rows"]], [1_000_000, 600_000, 400_000])
check("statement: totals", (st["total_sales"], st["total_received"], st["total_collections"], st["outstanding"]),
      (1_000_000, 400_000, 200_000, 400_000))

# ---- 7. Reports must agree with each other ----
check("agree: pending on bills = udhaar given",
      sum(b["pending"] for b in sales["bills"]), money["udhaar_given"])
check("agree: customer balances = udhaar given - collections",
      sum(balances.values()), money["udhaar_given"] - money["collections"])
conn = _test_connect()
live = {name: qty for name, qty in conn.execute("SELECT name, gattas_in_stock FROM v_stock")}
conn.close()
check("agree: closing stock = live stock",
      {n: p["closing_stock"] for n, p in stock.items()}, live)

# ---- 8. The cash functions ----
expect_error("cash: unknown expense category rejected", cash_ops.add_expense, "bad", "x", "cash", 100)
expect_error("cash: bad payment method rejected", cash_ops.add_expense, "expense", "x", "card", 100)
expect_error("cash: zero amount rejected", cash_ops.add_expense, "expense", "x", "cash", 0)
expect_error("cash: counted cash needs opening cash first", cash_ops.set_counted_cash, "2000-01-01", 5)
cash_ops.set_opening_cash(today, 1_200_000, USER)
cash_ops.set_opening_cash(today, 1_000_000, USER)
cash_ops.set_counted_cash(today, 2_670_000, USER, "count matches")
conn = _test_connect()
audit_rows = conn.execute("SELECT COUNT(*) FROM audit_log WHERE table_name = 'daily_closing'").fetchone()[0]
counted = conn.execute("SELECT counted_cash FROM daily_closing WHERE day = ?", (today,)).fetchone()[0]
conn.close()
check("cash: every opening cash change is logged", audit_rows, 4)
check("cash: counted cash saved", counted, 2_670_000)
check("cash: reports unchanged after edits", reports.daily_money(today)["closing_cash"], 2_670_000)

# ---- 9. Result ----
shutil.rmtree(TMP_DIR, ignore_errors=True)
print()
if failures:
    print(len(failures), "check(s) FAILED:", ", ".join(failures))
else:
    print("All checks passed. Your real shop.db was not changed.")
