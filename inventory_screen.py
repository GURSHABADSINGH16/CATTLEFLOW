"""Inventory: how many bags of each product are in stock, new arrivals,
count corrections, and the full history of every stock movement.

Anyone can record a new arrival. Correcting a stock figure after a physical
count needs the admin PIN, and a reason is saved with it.
"""
from datetime import date

from PySide6.QtCore import QStringListModel, Qt
from PySide6.QtGui import QBrush, QColor, QIntValidator
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCompleter,
    QGridLayout,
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
import lookups
import operations
import pin_dialog
import security
import stock_ops
from new_sale import find_names

KIND_NAMES = {
    "opening": "Opening stock",
    "arrival": "New arrival",
    "sale": "Sold",
    "sale_void": "Bill cancelled (bags returned)",
    "adjustment": "Stock correction",
}


def stock_summary(day=None):
    """One row per product: (name, in stock now, arrived on day, sold on day)."""
    day = day or date.today().isoformat()
    conn = db.connect()
    try:
        rows = []
        for product_id, name in conn.execute(
            "SELECT id, name FROM products WHERE is_active = 1 ORDER BY name"
        ).fetchall():
            in_stock = conn.execute(
                "SELECT COALESCE(SUM(quantity), 0) FROM stock_movements WHERE product_id = ?", (product_id,)
            ).fetchone()[0]
            arrived = conn.execute(
                "SELECT COALESCE(SUM(quantity), 0) FROM stock_movements "
                "WHERE product_id = ? AND kind = 'arrival' AND move_date = ?",
                (product_id, day),
            ).fetchone()[0]
            sold = conn.execute(
                """
                SELECT COALESCE(SUM(si.quantity), 0)
                FROM sale_items si JOIN sales s ON s.id = si.sale_id
                WHERE si.product_id = ? AND s.sale_date = ? AND s.status = 'active'
                """,
                (product_id, day),
            ).fetchone()[0]
            rows.append((name, in_stock, arrived, sold))
        return rows
    finally:
        conn.close()


def movement_history(product_text="", limit=300):
    """The newest stock movements first. Optionally only for products matching the text."""
    conn = db.connect()
    try:
        rows = conn.execute(
            """
            SELECT m.move_date, m.created_at, m.kind, p.name, m.quantity, m.note, s.bill_no
            FROM stock_movements m
            JOIN products p ON p.id = m.product_id
            LEFT JOIN sale_items si ON si.id = m.sale_item_id
            LEFT JOIN sales s ON s.id = si.sale_id
            WHERE (? = '' OR lower(p.name) LIKE '%' || lower(?) || '%')
            ORDER BY m.id DESC
            LIMIT ?
            """,
            (product_text.strip(), product_text.strip(), limit),
        ).fetchall()
    finally:
        conn.close()
    history = []
    for move_date, created, kind, product, quantity, note, bill_no in rows:
        if kind in ("sale", "sale_void") and bill_no is not None:
            details = "Bill " + str(bill_no)
        else:
            details = note or ""
        history.append({
            "date": move_date,
            "time": str(created or "")[11:16],
            "type": KIND_NAMES.get(kind, kind),
            "product": product,
            "bags": quantity,
            "details": details,
        })
    return history


class InventoryPage(QWidget):
    def __init__(self):
        super().__init__()
        self.products = []

        title = QLabel("Inventory")
        title.setObjectName("title")

        self.summary_table = self._table(["Product", "In stock now (bags)", "Arrived today", "Sold today"])
        self.history_table = self._table(["Date", "Time", "Type", "Product", "Bags", "Details"])
        self.history_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self.product_model = QStringListModel(self)
        self.product = QLineEdit()
        self.product.setPlaceholderText("Product")
        completer = QCompleter(self.product_model, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.product.setCompleter(completer)
        self.product.returnPressed.connect(lambda: self.bags.setFocus())

        self.bags = QLineEdit()
        self.bags.setPlaceholderText("Bags")
        self.bags.setValidator(QIntValidator(0, 1000000, self))
        self.bags.returnPressed.connect(lambda: self.note.setFocus())
        self.note = QLineEdit()
        self.note.setPlaceholderText("Note, e.g. supplier name (Enter = record arrival)")
        self.note.returnPressed.connect(self.record_arrival)

        arrival_button = QPushButton("Record new arrival")
        arrival_button.clicked.connect(lambda *_: self.record_arrival())
        count_button = QPushButton("Set stock to counted number (PIN)")
        count_button.setObjectName("secondary")
        count_button.clicked.connect(lambda *_: self.correct_stock())

        form = QGridLayout()
        form.addWidget(QLabel("Record stock"), 0, 0, 1, 4)
        form.addWidget(self.product, 1, 0)
        form.addWidget(self.bags, 1, 1)
        form.addWidget(self.note, 1, 2)
        form.addWidget(arrival_button, 1, 3)
        form.addWidget(count_button, 2, 3)
        form.setColumnStretch(0, 2)
        form.setColumnStretch(1, 1)
        form.setColumnStretch(2, 3)

        self.filter_box = QLineEdit()
        self.filter_box.setPlaceholderText("Show history for one product (type its name)")
        self.filter_box.textChanged.connect(lambda *_: self.refresh_history())

        self.status = QLabel("")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(10)
        layout.addWidget(title)
        layout.addWidget(self.summary_table)
        layout.addLayout(form)
        layout.addWidget(self.status)
        layout.addWidget(QLabel("History of every stock movement"))
        layout.addWidget(self.filter_box)
        layout.addWidget(self.history_table, 1)
        self.summary_table.setMaximumHeight(210)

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

    def on_show(self):
        self.products = lookups.list_products()
        self.product_model.setStringList([p[1] for p in self.products])
        self.summary_table.setRowCount(0)
        for name, in_stock, arrived, sold in stock_summary():
            row = self.summary_table.rowCount()
            self.summary_table.insertRow(row)
            for column, text in enumerate([name, str(in_stock), str(arrived), str(sold)]):
                item = QTableWidgetItem(text)
                if column > 0:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.summary_table.setItem(row, column, item)
        self.refresh_history()

    def focus_first(self):
        self.product.setFocus()

    def refresh_history(self):
        self.history_table.setRowCount(0)
        for entry in movement_history(self.filter_box.text()):
            row = self.history_table.rowCount()
            self.history_table.insertRow(row)
            sign = "+" if entry["bags"] > 0 else ""
            values = [entry["date"], entry["time"], entry["type"], entry["product"],
                      sign + str(entry["bags"]), entry["details"]]
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                if column == 4:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    item.setForeground(QBrush(QColor("#2f855a" if entry["bags"] > 0 else "#c0392b")))
                self.history_table.setItem(row, column, item)

    def _pick_product(self):
        hits = find_names(self.product.text(), [p[1] for p in self.products])
        if len(hits) != 1:
            self.say("Pick one product from the list.", error=True)
            self.product.setFocus()
            return None
        return next(p for p in self.products if p[1] == hits[0])

    def _bags(self):
        text = self.bags.text().strip()
        if not text.isdigit():
            self.say("Type how many bags.", error=True)
            self.bags.setFocus()
            return None
        return int(text)

    # ------------------------------------------------------------------
    def record_arrival(self):
        product = self._pick_product()
        if product is None:
            return
        bags = self._bags()
        if bags is None:
            return
        if bags < 1:
            self.say("An arrival must be at least 1 bag.", error=True)
            return
        note = self.note.text().strip() or None
        try:
            operations.add_stock_arrival(product[0], bags, note)
        except Exception as error:
            self.say(str(error), error=True)
            return
        self.product.clear()
        self.bags.clear()
        self.note.clear()
        self.on_show()
        self.say("Recorded " + str(bags) + " bags of " + product[1] + " as a new arrival.")
        self.product.setFocus()

    def correct_stock(self):
        """Make the stock match a physical count (needs the admin PIN and a reason)."""
        product = self._pick_product()
        if product is None:
            return
        counted = self._bags()
        if counted is None:
            return
        current = lookups.stock_for(product[0])
        change = counted - current
        if change == 0:
            self.say("The stock already matches: " + str(current) + " bags of " + product[1] + ".")
            return
        if not pin_dialog.require_admin(self):
            self.say("Correcting stock needs the admin PIN.", error=True)
            return
        action = ("add " if change > 0 else "remove ") + str(abs(change)) + " bags"
        yes_no = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        answer = QMessageBox.question(
            self,
            "Correct the stock?",
            "The program shows " + str(current) + " bags of " + product[1] + ".\nYou counted " + str(counted)
            + ".\n\nThis will " + action + ".",
            yes_no,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        reason, ok = QInputDialog.getText(self, "Reason", "Why is the stock different? (for example: damaged bags)")
        if not ok or not reason.strip():
            self.say("A reason is needed to correct the stock.", error=True)
            return
        try:
            stock_ops.adjust_stock(product[0], change, reason, security.admin_user_id())
        except Exception as error:
            QMessageBox.warning(self, "Stock NOT corrected", str(error))
            return
        self.product.clear()
        self.bags.clear()
        self.note.clear()
        self.on_show()
        self.say("Stock of " + product[1] + " is now " + str(counted) + " bags.")
