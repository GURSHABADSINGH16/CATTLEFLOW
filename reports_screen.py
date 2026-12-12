"""Reports: totals for today, the last 7 days, this month, last month,
or any range of days you type. Shows sales, cash and UPI received, udhaar,
money out, a day-by-day table, what sold the most, and the top customers.

Needs the admin PIN to open (it shows the shop's money).
"""
from datetime import date, timedelta

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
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

import range_report
from money import format_rupees

CARDS = [
    ("Total sales", "sales"),
    ("Cash received", "cash"),
    ("UPI received", "upi"),
    ("Udhaar given", "udhaar"),
    ("Old udhaar collected", "collected"),
    ("Money out", "out"),
    ("Personal withdrawals", "withdrawals"),
]


def preset_range(name, today=None):
    """The (start, end) days for a quick button."""
    today = today or date.today()
    if name == "today":
        return today, today
    if name == "week":
        return today - timedelta(days=6), today
    if name == "month":
        return today.replace(day=1), today
    if name == "last_month":
        end = today.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end
    raise ValueError("Unknown range.")


class ReportsPage(QWidget):
    def __init__(self):
        super().__init__()
        title = QLabel("Reports")
        title.setObjectName("title")

        self.from_box = QLineEdit()
        self.from_box.setFixedWidth(150)
        self.to_box = QLineEdit()
        self.to_box.setFixedWidth(150)
        self.from_box.returnPressed.connect(lambda: self.to_box.setFocus())
        self.to_box.returnPressed.connect(self.refresh)

        bar = QHBoxLayout()
        for label, key in (("Today", "today"), ("Last 7 days", "week"), ("This month", "month"), ("Last month", "last_month")):
            button = QPushButton(label)
            button.setObjectName("secondary")
            button.clicked.connect(lambda *_, k=key: self.use_preset(k))
            bar.addWidget(button)
        bar.addSpacing(20)
        bar.addWidget(QLabel("From"))
        bar.addWidget(self.from_box)
        bar.addWidget(QLabel("To"))
        bar.addWidget(self.to_box)
        show_button = QPushButton("Show")
        show_button.clicked.connect(lambda *_: self.refresh())
        bar.addWidget(show_button)
        bar.addStretch(1)

        self.cards = {}
        cards = QGridLayout()
        for column, (caption, key) in enumerate(CARDS):
            caption_label = QLabel(caption)
            caption_label.setObjectName("hint")
            value_label = QLabel("₹0")
            value_label.setStyleSheet("font-size: 18px; font-weight: 700;")
            cards.addWidget(caption_label, 0, column)
            cards.addWidget(value_label, 1, column)
            self.cards[key] = value_label

        self.days_table = self._table(["Date", "Sales", "Cash", "UPI", "Udhaar given", "Old udhaar collected", "Money out"])
        self.products_table = self._table(["Product sold", "Bags", "Amount"])
        self.customers_table = self._table(["Top customers", "Bills", "Total"])

        days_box = QVBoxLayout()
        days_box.addWidget(QLabel("Day by day"))
        days_box.addWidget(self.days_table)
        side_box = QVBoxLayout()
        side_box.addWidget(self.products_table)
        side_box.addWidget(self.customers_table)
        middle = QHBoxLayout()
        middle.addLayout(days_box, 3)
        middle.addLayout(side_box, 2)

        self.status = QLabel("")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(10)
        layout.addWidget(title)
        layout.addLayout(bar)
        layout.addLayout(cards)
        layout.addLayout(middle, 1)
        layout.addWidget(self.status)

        self.use_preset("today", show=False)

    # ------------------------------------------------------------------
    def _table(self, headers):
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        return table

    def say(self, text="", error=False):
        self.status.setStyleSheet("color: #c0392b;" if error else "color: #2f855a;")
        self.status.setText(text)

    def _fill(self, table, rows, right_from=1):
        table.setRowCount(0)
        for values in rows:
            row = table.rowCount()
            table.insertRow(row)
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                if column >= right_from:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                table.setItem(row, column, item)

    def use_preset(self, name, show=True):
        start, end = preset_range(name)
        self.from_box.setText(start.isoformat())
        self.to_box.setText(end.isoformat())
        if show:
            self.refresh()

    def on_show(self):
        self.refresh()

    def focus_first(self):
        self.from_box.setFocus()

    def refresh(self):
        try:
            data = range_report.report_for(self.from_box.text(), self.to_box.text())
        except ValueError as error:
            self.say(str(error), error=True)
            return
        for key, label in self.cards.items():
            label.setText(format_rupees(data["totals"][key]))
        self._fill(self.days_table, [
            (d["date"], format_rupees(d["sales"]), format_rupees(d["cash"]), format_rupees(d["upi"]),
             format_rupees(d["udhaar"]), format_rupees(d["collected"]), format_rupees(d["out"]))
            for d in data["days"]
        ])
        self._fill(self.products_table, [
            (p["name"], str(p["bags"]), format_rupees(p["amount"])) for p in data["products"]
        ])
        self._fill(self.customers_table, [
            (c["name"], str(c["bills"]), format_rupees(c["total"])) for c in data["customers"]
        ])
        self.say("Showing " + data["start"] + " to " + data["end"] + ".")
