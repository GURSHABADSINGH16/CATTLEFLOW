"""Receipts: reads a saved bill from the database and prints two copies
(CUSTOMER COPY and SHOP COPY) as two pages of one print job.

The receipt is always built from what is saved in the database, so the
printed bill and the stored bill can never differ.

Printing is separate from saving: if the printer fails, the bill stays saved.
"""
import html
import os
import re
from datetime import datetime

from PySide6.QtGui import QTextDocument
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo

import db
import settings
from money import format_rupees

# Used only until the shop details are typed into Admin > Shop.
SHOP_NAME = "Your Shop Name"
SHOP_LINES = ["Address line here", "Phone: 00000 00000"]  # delete the lines you do not want


def load_receipt(sale_id):
    """Read everything the receipt needs from the database."""
    conn = db.connect()
    try:
        sale = conn.execute(
            """
            SELECT s.bill_no, s.created_at, s.total, s.status, c.id, c.name
            FROM sales s JOIN customers c ON c.id = s.customer_id
            WHERE s.id = ?
            """,
            (sale_id,),
        ).fetchone()
        if sale is None:
            raise ValueError("Bill not found.")
        if sale[3] != "active":
            raise ValueError("This bill was cancelled, so it cannot be printed.")
        items = conn.execute(
            """
            SELECT p.name, si.quantity, si.rate, si.line_total, si.rate_basis, si.weight_g
            FROM sale_items si JOIN products p ON p.id = si.product_id
            WHERE si.sale_id = ? ORDER BY si.id
            """,
            (sale_id,),
        ).fetchall()
        payments = conn.execute(
            "SELECT method, amount FROM payments WHERE sale_id = ? AND status = 'active' ORDER BY id",
            (sale_id,),
        ).fetchall()
    finally:
        conn.close()

    paid = sum(row[1] for row in payments)
    shop_name = settings.get("shop_name").strip() or SHOP_NAME
    shop_lines = [line for line in (settings.get("shop_address").strip(), _phone_line()) if line]
    if not shop_lines and shop_name == SHOP_NAME:
        shop_lines = list(SHOP_LINES)
    return {
        "shop_name": shop_name,
        "shop_lines": shop_lines,
        "bill_no": sale[0],
        "when": _nice_time(sale[1]),
        "date": _nice_date(sale[1]),
        "total": sale[2],
        "customer": sale[5],
        "items": [
            {"name": r[0], "quantity": r[1], "rate": r[2], "amount": r[3], "basis": r[4], "weight_g": r[5]}
            for r in items
        ],
        "payments": [{"method": r[0], "amount": r[1]} for r in payments],
        "paid": paid,
        "pending": sale[2] - paid,
    }


def _kg(grams):
    """49500 -> '49.5', 50000 -> '50'."""
    text = format(grams / 1000, ".3f").rstrip("0").rstrip(".")
    return text


def _phone_line():
    phone = settings.get("shop_phone").strip()
    return "Phone: " + phone if phone else ""


def _nice_time(text):
    """'2026-11-25 20:15:03' -> '25-11-2026  20:15'."""
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").strftime("%d-%m-%Y  %H:%M")
    except (TypeError, ValueError):
        return str(text)


def _nice_date(text):
    """'2026-11-25 20:15:03' -> '25-11-2026'."""
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").strftime("%d-%m-%Y")
    except (TypeError, ValueError):
        return str(text)[:10]


def receipt_name(data):
    """The name given to the print job / PDF: customer name, then the date."""
    name = re.sub(r'[\\/:*?"<>|]', "", data["customer"]).strip()[:60] or "Customer"
    return name + " " + data["date"]


def _free_path(folder, data):
    """A PDF path in folder that does not overwrite an earlier receipt."""
    base = receipt_name(data)
    path = os.path.join(folder, base + ".pdf")
    if os.path.exists(path):
        path = os.path.join(folder, base + " (bill " + str(data["bill_no"]) + ").pdf")
    counter = 2
    while os.path.exists(path):
        path = os.path.join(folder, base + " (bill " + str(data["bill_no"]) + "-" + str(counter) + ").pdf")
        counter += 1
    return path


def _copy_html(data, label, last):
    esc = html.escape
    rows = ""
    for item in data["items"]:
        weighed = item["basis"] == "100kg" and item["weight_g"]
        weight_cell = _kg(item["weight_g"]) if weighed else "-"
        rate_cell = format_rupees(item["rate"]) + (" per 100 kg" if item["basis"] == "100kg" else " per bag")
        rows += (
            "<tr><td>" + esc(item["name"]) + "</td>"
            "<td align='right'>" + str(item["quantity"]) + "</td>"
            "<td align='right'>" + weight_cell + "</td>"
            "<td align='right'>" + rate_cell + "</td>"
            "<td align='right'>" + format_rupees(item["amount"]) + "</td></tr>"
        )

    pay_rows = ""
    for payment in data["payments"]:
        name = "Cash" if payment["method"] == "cash" else "UPI"
        pay_rows += (
            "<tr><td>" + name + " received</td><td align='right'>"
            + format_rupees(payment["amount"]) + "</td></tr>"
        )
    if not data["payments"]:
        pay_rows = "<tr><td>Received</td><td align='right'>" + format_rupees(0) + "</td></tr>"

    pending = ""
    if data["pending"] > 0:
        pending = (
            "<tr><td><b>Pending on this bill (udhaar)</b></td><td align='right'><b>"
            + format_rupees(data["pending"]) + "</b></td></tr>"
        )

    shop_lines = "".join("<div style='font-size:10pt;'>" + esc(line) + "</div>" for line in data["shop_lines"])
    page_break = "" if last else " style='page-break-after: always;'"
    return (
        "<div" + page_break + ">"
        "<div align='center'><div style='font-size:18pt;'><b>" + esc(data["shop_name"]) + "</b></div>"
        + shop_lines + "</div>"
        "<p align='center' style='font-size:10pt;'><b>" + label + "</b></p>"
        "<table width='100%'><tr><td>Bill No. <b>" + str(data["bill_no"]) + "</b></td>"
        "<td align='right'>" + esc(data["when"]) + "</td></tr>"
        "<tr><td colspan='2'>Customer: <b>" + esc(data["customer"]) + "</b></td></tr></table>"
        "<hr>"
        "<table width='100%' cellspacing='0' cellpadding='3'>"
        "<tr><td><b>Product</b></td><td align='right'><b>Bags</b></td><td align='right'><b>Kg</b></td>"
        "<td align='right'><b>Rate</b></td><td align='right'><b>Amount</b></td></tr>"
        + rows +
        "</table><hr>"
        "<table width='100%' cellspacing='0' cellpadding='3'>"
        "<tr><td style='font-size:13pt;'><b>TOTAL</b></td><td align='right' style='font-size:13pt;'><b>"
        + format_rupees(data["total"]) + "</b></td></tr>"
        + pay_rows + pending +
        "</table>"
        "<p align='center' style='font-size:10pt;'>Thank you</p>"
        "</div>"
    )


def build_html(data):
    """Two pages: the customer's copy, then the shop's copy."""
    return (
        "<html><body style=\"font-family: Arial, sans-serif; font-size: 11pt;\">"
        + _copy_html(data, "CUSTOMER COPY", last=False)
        + _copy_html(data, "SHOP COPY", last=True)
        + "</body></html>"
    )


def mark_printed(sale_id):
    """Note on the bill that it was printed."""
    conn = db.connect()
    try:
        conn.execute(
            "UPDATE sales SET printed_at = datetime('now', 'localtime') WHERE id = ?", (sale_id,)
        )
        conn.commit()
    finally:
        conn.close()


def print_receipt(sale_id, pdf_folder=None):
    """Print both copies to the computer's default printer.

    If pdf_folder is given, save them there as a PDF named after the customer and
    date (used in practice mode). Returns the PDF path, or None when printed.
    Raises an error with a plain message if printing is not possible.
    """
    data = load_receipt(sale_id)
    document = QTextDocument()
    document.setHtml(build_html(data))

    pdf_path = None
    if pdf_folder:
        os.makedirs(pdf_folder, exist_ok=True)
        pdf_path = _free_path(pdf_folder, data)
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(pdf_path)
    else:
        if not QPrinterInfo.defaultPrinterName():
            raise RuntimeError("No printer is set up on this computer.")
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    # The name shown for the print job. "Print to PDF" suggests it as the file name.
    printer.setDocName(receipt_name(data))

    document.print_(printer)
    mark_printed(sale_id)
    return pdf_path
