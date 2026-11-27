"""Prints a day's report from the PRACTICE database (demo.db).

Run it with:   py demo_report.py            (today)
          or:  py demo_report.py 2026-11-25  (another day)

It only reads demo.db. Your real shop.db is not touched.
"""
import os
import sqlite3
import sys
from datetime import date

import db

HERE = os.path.dirname(os.path.abspath(__file__))
DEMO_DB = os.path.join(HERE, "demo.db")

if not os.path.exists(DEMO_DB):
    sys.exit("demo.db not found. Run  py demo_run.py  first and enter a few bills.")


def _demo_connect():
    conn = sqlite3.connect(DEMO_DB)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


db.connect = _demo_connect  # every report now reads demo.db

import reports  # noqa: E402
from money import format_rupees as rs  # noqa: E402

day = sys.argv[1] if len(sys.argv) > 1 else date.today().isoformat()

print("=" * 60)
print("PRACTICE REPORT for", day)
print("=" * 60)

sales = reports.daily_sales(day)
print("\nBILLS")
if not sales["bills"]:
    print("  (no bills on this day)")
for bill in sales["bills"]:
    print("\n  Bill No.", bill["bill_no"], "-", bill["customer"])
    for item in bill["items"]:
        print("     ", item["product"], ":", item["quantity"], "x", rs(item["rate"]), "=", rs(item["line_total"]))
    print("      Total", rs(bill["total"]), "| Paid", rs(bill["paid"]), "| Pending", rs(bill["pending"]))
print("\n  TOTAL SALES:", rs(sales["total_sales"]))

print("\nSTOCK (gattas)")
for p in reports.daily_stock(day)["products"]:
    print("  %-8s opening %4d | arrivals %4d | sold %4d | closing %4d" % (
        p["name"], p["opening_stock"], p["arrivals"], p["quantity_sold"], p["closing_stock"]))

money = reports.daily_money(day)
print("\nMONEY")
for label, key in (
    ("Cash received", "cash_received"),
    ("UPI received", "upi_received"),
    ("Udhaar given today", "udhaar_given"),
    ("Collected against old udhaar", "collections"),
    ("Supplier payments", "supplier_payments"),
    ("Other expenses", "other_expenses"),
    ("Withdrawals", "withdrawals"),
    ("Opening cash", "opening_cash"),
    ("Closing cash", "closing_cash"),
):
    print("  %-30s %s" % (label, rs(money[key])))

print("\nCUSTOMERS WHO OWE MONEY")
owing = reports.customer_balances(only_owing=True)
if not owing:
    print("  (nobody)")
for row in owing:
    print("  %-20s %s" % (row["name"], rs(row["outstanding"])))
print()
