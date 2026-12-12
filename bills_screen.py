"""Bills: look at any day's bills, reprint one, or cancel one.

Opened from the New Sale screen with F11. Pick a day, click or arrow to a bill,
then Ctrl+P to reprint it or Ctrl+D to cancel it. Cancelling needs the admin PIN,
puts the bags back in stock, and cancels the bill's payments. The bill stays on
record as "Cancelled" (nothing is ever deleted).
"""
from datetime import date, timedelta

from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import db
import operations
import pin_dialog
import security
from money import format_rupees


def bills_for_day(day):
    """Every bill made on one day, including cancelled ones, oldest first.

    Raises ValueError if the day is not written as year-month-day.
    """
    message = "Date must be in year-month-day form."
    if not isinstance(day, str):
        raise ValueError(message)
    try:
        parsed = date.fromisoformat(day)
    except ValueError:
        raise ValueError(message)
    if parsed.isoformat() != day:
        raise ValueError(message)

    conn = db.connect()
    try:
        rows = conn.execute(
            """
            SELECT s.id, s.bill_no, s.created_at, c.name, s.total, s.status, s.printed_at,
                   COALESCE((SELECT SUM(amount) FROM payments
                             WHERE sale_id = s.id AND status = 'active'), 0),
                   (SELECT group_concat(p.name || ' x' || si.quantity, ', ')
                    FROM sale_items si JOIN products p ON p.id = si.product_id
                    WHERE si.sale_id = s.id)
            FROM sales s JOIN customers c ON c.id = s.customer_id
            WHERE s.sale_date = ?
            ORDER BY s.bill_no
            """,
            (day,),
        ).fetchall()
    finally:
        conn.close()

    bills = []
    for sale_id, bill_no, created, customer, total, status, printed_at, paid, items in rows:
        cancelled = status != "active"
        bills.append({
            "sale_id": sale_id,
            "bill_no": bill_no,
            "time": str(created or "")[11:16],
            "customer": customer,
            "items": items or "",
            "total": total,
            "paid": 0 if cancelled else paid,
            "pending": 0 if cancelled else total - paid,
            "cancelled": cancelled,
            "printed": printed_at is not None,
        })
    return bills


class BillsPage(QWidget):
    def __init__(self, owner=None):
        super().__init__()
        self.owner = owner  # the New Sale screen, used for printing
        self.all_bills = []
        self.shown = []

        self.day_box = QLineEdit()
        self.day_box.setText(date.today().isoformat())
        self.day_box.setFixedWidth(150)
        self.day_box.returnPressed.connect(self.refresh)
        self.find_box = QLineEdit()
        self.find_box.setPlaceholderText("Find by bill number or customer name")
        self.find_box.textChanged.connect(lambda *_: self.apply_filter())

        nav = QHBoxLayout()
        previous_button = QPushButton("◀")
        previous_button.clicked.connect(lambda *_: self.shift_day(-1))
        next_button = QPushButton("▶")
        next_button.clicked.connect(lambda *_: self.shift_day(1))
        today_button = QPushButton("Today")
        today_button.clicked.connect(lambda *_: self.go_today())
        nav.addWidget(previous_button)
        nav.addWidget(self.day_box)
        nav.addWidget(next_button)
        nav.addWidget(today_button)
        nav.addSpacing(20)
        nav.addWidget(self.find_box, 1)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["Bill", "Time", "Customer", "Items", "Total", "Paid", "Pending", "Status"]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)

        reprint_button = QPushButton("Reprint  (Ctrl+P)")
        reprint_button.clicked.connect(lambda *_: self.reprint())
        cancel_button = QPushButton("Cancel bill  (Ctrl+D)")
        cancel_button.setObjectName("secondary")
        cancel_button.clicked.connect(lambda *_: self.cancel_bill())
        buttons = QHBoxLayout()
        buttons.addWidget(cancel_button)
        buttons.addStretch(1)
        buttons.addWidget(reprint_button)

        self.status = QLabel("")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        page_title = QLabel("Bills")
        page_title.setObjectName("title")
        layout.addWidget(page_title)
        layout.addLayout(nav)
        layout.addWidget(self.table, 1)
        layout.addLayout(buttons)
        layout.addWidget(self.status)

        for key, action in (("Ctrl+P", self.reprint), ("Ctrl+D", self.cancel_bill)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(action)

        self.refresh()
        self.table.setFocus()

    # ------------------------------------------------------------------
    def on_show(self):
        self.refresh()

    def focus_first(self):
        self.table.setFocus()

    def say(self, text="", error=False):
        self.status.setStyleSheet("color: #c0392b;" if error else "color: #2f855a;")
        self.status.setText(text)

    def shift_day(self, days):
        try:
            current = date.fromisoformat(self.day_box.text().strip())
        except ValueError:
            self.say("Type the day as year-month-day.", error=True)
            return
        self.day_box.setText((current + timedelta(days=days)).isoformat())
        self.refresh()

    def go_today(self):
        self.day_box.setText(date.today().isoformat())
        self.refresh()

    def refresh(self):
        """Read the day's bills again."""
        try:
            self.all_bills = bills_for_day(self.day_box.text().strip())
        except ValueError as error:
            self.say(str(error), error=True)
            return
        self.say("")
        self.apply_filter()

    def apply_filter(self):
        typed = self.find_box.text().strip().lower()
        self.shown = [
            b for b in self.all_bills
            if not typed or typed == str(b["bill_no"]) or typed in b["customer"].lower()
        ]
        self.table.setRowCount(0)
        for bill in self.shown:
            if bill["cancelled"]:
                status = "Cancelled"
            else:
                status = "Printed" if bill["printed"] else ""
            values = [
                str(bill["bill_no"]), bill["time"], bill["customer"], bill["items"],
                format_rupees(bill["total"]), format_rupees(bill["paid"]),
                format_rupees(bill["pending"]) if bill["pending"] else "-", status,
            ]
            row = self.table.rowCount()
            self.table.insertRow(row)
            for column, text in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(text))

    def selected_bill(self):
        row = self.table.currentRow()
        if 0 <= row < len(self.shown):
            return self.shown[row]
        self.say("Click a bill in the list first.", error=True)
        return None

    # ------------------------------------------------------------------
    def reprint(self):
        bill = self.selected_bill()
        if bill is None:
            return
        if bill["cancelled"]:
            self.say("This bill was cancelled, so it cannot be printed.", error=True)
            return
        self.owner.print_bill({"sale_id": bill["sale_id"], "bill_no": bill["bill_no"], "total": bill["total"]})
        self.refresh()

    def cancel_bill(self):
        bill = self.selected_bill()
        if bill is None:
            return
        if bill["cancelled"]:
            self.say("This bill is already cancelled.", error=True)
            return
        if not pin_dialog.require_admin(self):
            self.say("Cancelling a bill needs the admin PIN.", error=True)
            return
        yes_no = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        answer = QMessageBox.question(
            self,
            "Cancel this bill?",
            "Bill " + str(bill["bill_no"]) + " for " + bill["customer"] + " (" + format_rupees(bill["total"])
            + ")\n\nThe bags go back into stock and the payments on this bill are cancelled."
            + "\nThe bill stays on record as Cancelled. This cannot be undone.",
            yes_no,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        reason, ok = QInputDialog.getText(self, "Reason", "Why is this bill being cancelled?")
        reason = reason.strip()
        if not ok or not reason:
            self.say("A reason is needed to cancel a bill.", error=True)
            return
        try:
            operations.void_bill(bill["sale_id"], reason, security.admin_user_id())
        except Exception as error:
            QMessageBox.warning(self, "Bill NOT cancelled", str(error))
            return
        self.refresh()
        self.say("Bill " + str(bill["bill_no"]) + " cancelled.")


BillsDialog = BillsPage  # the older name still works
