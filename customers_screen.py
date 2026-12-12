"""Customers and payments: see who owes what, read a customer's history,
and record money received against old udhaar.

Opened from the New Sale screen with F9. Type a name and press Enter to open
that customer, type the amount, press Enter to record it. F2 fills in the
full amount they owe. Money is recorded through operations.record_customer_payment.
"""
from PySide6.QtCore import QRegularExpression, Qt
from PySide6.QtGui import QBrush, QColor, QKeySequence, QRegularExpressionValidator, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import operations
import reports
from money import format_rupees, parse_rupees, plain_rupees


class CustomersPage(QWidget):
    def __init__(self, parent=None, preselect=None):
        super().__init__()
        self.rows = []         # every customer: dicts with customer_id, name, outstanding
        self.shown = []        # the ones matching the search box
        self.current_id = None
        self.current_owed = 0
        self._filling = False  # true while the list is being rebuilt

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search customer, then Enter to open")
        self.search.textChanged.connect(lambda *_: self.refilter())
        self.search.returnPressed.connect(self.pick_first)

        self.list_table = QTableWidget(0, 2)
        self.list_table.setHorizontalHeaderLabels(["Customer", "Owes"])
        self.list_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.list_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list_table.verticalHeader().setVisible(False)
        self.list_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.list_table.itemSelectionChanged.connect(self._row_changed)

        self.title_label = QLabel("Select a customer")
        self.title_label.setStyleSheet("font-size: 22px; font-weight: 700;")
        self.owes_label = QLabel("")
        self.owes_label.setStyleSheet("font-size: 18px; font-weight: 600;")

        self.history_table = QTableWidget(0, 4)
        self.history_table.setHorizontalHeaderLabels(["Date", "Details", "Amount", "Balance"])
        self.history_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.history_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.history_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.history_table.verticalHeader().setVisible(False)
        self.history_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)

        amount_rule = QRegularExpressionValidator(QRegularExpression(r"\d{0,9}(\.\d{0,2})?"), self)
        self.amount = QLineEdit()
        self.amount.setPlaceholderText("Amount received (₹)  -  F2 = everything they owe")
        self.amount.setValidator(amount_rule)
        self.amount.returnPressed.connect(self.save_payment)
        self.method = QComboBox()
        self.method.addItem("Cash", "cash")
        self.method.addItem("UPI", "upi")
        self.note = QLineEdit()
        self.note.setPlaceholderText("Note (optional)")
        self.note.returnPressed.connect(self.save_payment)
        save_button = QPushButton("Record payment")
        save_button.clicked.connect(lambda *_: self.save_payment())

        form = QGridLayout()
        form.addWidget(QLabel("Record a payment received"), 0, 0, 1, 4)
        form.addWidget(self.amount, 1, 0)
        form.addWidget(self.method, 1, 1)
        form.addWidget(self.note, 1, 2)
        form.addWidget(save_button, 1, 3)
        form.setColumnStretch(0, 3)
        form.setColumnStretch(2, 2)

        header = QHBoxLayout()
        header.addWidget(self.title_label, 1)
        header.addWidget(self.owes_label)

        left = QVBoxLayout()
        left.addWidget(self.search)
        left.addWidget(self.list_table, 1)
        right = QVBoxLayout()
        right.addLayout(header)
        right.addWidget(self.history_table, 1)
        right.addLayout(form)
        body = QHBoxLayout()
        body.addLayout(left, 2)
        body.addSpacing(16)
        body.addLayout(right, 4)

        self.status = QLabel("")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        page_title = QLabel("Customers")
        page_title.setObjectName("title")
        layout.addWidget(page_title)
        layout.addLayout(body, 1)
        layout.addWidget(self.status)

        shortcut = QShortcut(QKeySequence("F2"), self)
        shortcut.activated.connect(self.full_balance)

        self.reload()
        if preselect:
            self.search.setText(preselect)
            self.pick_first()
        else:
            self.search.setFocus()

    # ------------------------------------------------------------------
    def on_show(self):
        self.reload()

    def focus_first(self):
        self.search.setFocus()

    def open_customer(self, name):
        """Open one customer by name (used when coming from New Sale)."""
        self.search.setText(name)
        self.pick_first()

    def say(self, text="", error=False):
        self.status.setStyleSheet("color: #c0392b;" if error else "color: #2f855a;")
        self.status.setText(text)

    def reload(self):
        """Read all balances again (customers who owe money come first)."""
        self.rows = sorted(
            reports.customer_balances(), key=lambda r: (-r["outstanding"], r["name"].lower())
        )
        self.refilter()
        if self.current_id is not None:
            self.show_customer(self.current_id)

    def refilter(self):
        typed = self.search.text().strip().lower()
        self.shown = [r for r in self.rows if typed in r["name"].lower()]
        self._filling = True
        self.list_table.setRowCount(0)
        for entry in self.shown:
            row = self.list_table.rowCount()
            self.list_table.insertRow(row)
            owes = format_rupees(entry["outstanding"]) if entry["outstanding"] > 0 else "-"
            self.list_table.setItem(row, 0, QTableWidgetItem(entry["name"]))
            self.list_table.setItem(row, 1, QTableWidgetItem(owes))
        self._filling = False

    def _row_changed(self):
        if self._filling:
            return
        row = self.list_table.currentRow()
        if 0 <= row < len(self.shown):
            self.show_customer(self.shown[row]["customer_id"])

    def pick_first(self):
        """Enter in the search box: open the first matching customer."""
        if not self.shown:
            self.say("No customer found with that name.", error=True)
            return
        self.list_table.selectRow(0)
        self.show_customer(self.shown[0]["customer_id"])
        self.say("")
        self.amount.setFocus()

    def show_customer(self, customer_id):
        """Show one customer's balance and full history."""
        data = reports.customer_statement(customer_id)
        self.current_id = customer_id
        self.current_owed = data["outstanding"]
        self.title_label.setText(data["name"])
        if data["outstanding"] > 0:
            self.owes_label.setText("Owes " + format_rupees(data["outstanding"]))
        else:
            self.owes_label.setText("Nothing pending")

        self.history_table.setRowCount(0)
        for entry in data["rows"]:
            if entry["kind"] == "sale":
                details = "Bill " + str(entry["bill_no"])
                amount, colour = "+" + format_rupees(entry["sales"]), None
            elif entry["kind"] == "payment":
                details = "Paid on bill " + str(entry["bill_no"])
                amount, colour = "-" + format_rupees(entry["received"]), "#2f855a"
            else:
                details = "Payment received (old udhaar)"
                amount, colour = "-" + format_rupees(entry["collection"]), "#2f855a"
            row = self.history_table.rowCount()
            self.history_table.insertRow(row)
            for column, text in enumerate([entry["date"], details, amount, format_rupees(entry["balance"])]):
                item = QTableWidgetItem(text)
                if column >= 2:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if column == 2 and colour:
                    item.setForeground(QBrush(QColor(colour)))
                self.history_table.setItem(row, column, item)

    def full_balance(self):
        """F2: fill in everything this customer owes."""
        if self.current_id is None or self.current_owed <= 0:
            self.say("Open a customer who owes money first.", error=True)
            return
        self.amount.setText(plain_rupees(self.current_owed))
        self.amount.setFocus()

    def save_payment(self):
        if self.current_id is None:
            self.say("Open a customer first.", error=True)
            self.search.setFocus()
            return
        amount = parse_rupees(self.amount.text())
        if not amount:
            self.say("Type the amount received.", error=True)
            self.amount.setFocus()
            return
        if amount > self.current_owed:
            self.say(
                "This customer only owes " + format_rupees(max(self.current_owed, 0))
                + ". The amount is too high.",
                error=True,
            )
            self.amount.setFocus()
            return
        method = self.method.currentData()
        note = self.note.text().strip() or None
        name = self.title_label.text()
        try:
            operations.record_customer_payment(self.current_id, method, amount, note)
        except Exception as error:
            self.say(str(error), error=True)
            return
        self.amount.clear()
        self.note.clear()
        self.reload()
        self.say(
            "Recorded " + format_rupees(amount) + " from " + name + ". They now owe "
            + format_rupees(max(self.current_owed, 0)) + "."
        )
        self.search.setFocus()
        self.search.selectAll()


CustomersDialog = CustomersPage  # the older name still works
