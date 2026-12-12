"""The Admin window: rates, stock, products and cash.

Opened from the New Sale screen with F10. Every change goes through the
functions in operations.py and cash_ops.py (the same ones that were tested),
so the screen never writes to the database by itself.
(A PIN so only admins can open this comes later.)
"""
from datetime import date, timedelta

from PySide6.QtCore import QRegularExpression, QStringListModel, Qt
from PySide6.QtGui import QBrush, QColor, QIntValidator, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QCompleter,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

import backup
import cash_ops
import day_view
import lookups
import operations
import pin_dialog
import pricing
import security
import settings
from money import format_rupees, parse_rupees
from new_sale import find_names

# The summary boxes at the top of the Day Report: (caption, key in day_view.day_data)
SUMMARY_CARDS = [
    ("Total sales", "total_sales"),
    ("Cash received", "cash_received"),
    ("UPI received", "upi_received"),
    ("Udhaar given", "udhaar_given"),
    ("Old udhaar collected", "collections"),
    ("Money out", "money_out"),
    ("Cash in drawer (expected)", "closing_cash"),
]


class AdminPage(QWidget):
    def __init__(self, parent=None):
        super().__init__()
        self.products = []
        self.customers = []
        self.amount_rule = QRegularExpressionValidator(QRegularExpression(r"\d{0,9}(\.\d{0,2})?"), self)
        self.product_model = QStringListModel(self)
        self.customer_model = QStringListModel(self)
        self.status = QLabel("")

        tabs = QTabWidget()
        tabs.addTab(self._day_tab(), "Day Report")
        tabs.addTab(self._rates_tab(), "Rates")
        tabs.addTab(self._stock_tab(), "Stock")
        tabs.addTab(self._products_tab(), "Products")
        tabs.addTab(self._cash_tab(), "Cash")
        tabs.addTab(self._shop_tab(), "Shop")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        page_title = QLabel("Admin")
        page_title.setObjectName("title")
        layout.addWidget(page_title)
        layout.addWidget(tabs, 1)
        layout.addWidget(self.status)
        self.reload()

    # ------------------------------------------------------------------
    def on_show(self):
        self.say("")
        self.reload()

    def focus_first(self):
        pass

    # ------------------------------------------------------------------
    # Small helpers
    # ------------------------------------------------------------------
    def say(self, text="", error=False):
        self.status.setStyleSheet("color: #c0392b;" if error else "color: #2f855a;")
        self.status.setText(text)

    def _amount_field(self, placeholder):
        field = QLineEdit()
        field.setPlaceholderText(placeholder)
        field.setValidator(self.amount_rule)
        return field

    def _name_field(self, placeholder, model):
        """A text box that suggests names as you type."""
        field = QLineEdit()
        field.setPlaceholderText(placeholder)
        completer = QCompleter(model, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        field.setCompleter(completer)
        return field

    def _table(self, headers):
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        return table

    def _fill(self, table, rows):
        table.setRowCount(0)
        for values in rows:
            row = table.rowCount()
            table.insertRow(row)
            for column, text in enumerate(values):
                table.setItem(row, column, QTableWidgetItem(text))

    def _button(self, text, action):
        button = QPushButton(text)
        button.clicked.connect(lambda *_: action())
        return button

    def _do(self, action, done_message):
        """Run one change. Show a red message if it fails. Returns True if it worked."""
        try:
            action()
        except Exception as error:
            self.say(str(error), error=True)
            return False
        self.reload()
        self.say(done_message)
        return True

    def _pick_product(self, text):
        hits = find_names(text, [p[1] for p in self.products])
        if len(hits) != 1:
            self.say("Pick one product from the list.", error=True)
            return None
        return next(p for p in self.products if p[1] == hits[0])

    def _pick_customer(self, text):
        hits = find_names(text, [name for _, name in self.customers])
        if len(hits) != 1:
            self.say("Pick one customer from the list. New customers are added on the New Sale screen.", error=True)
            return None
        return next(c for c in self.customers if c[1] == hits[0])

    def reload(self):
        """Read everything from the database again and refresh the lists."""
        self.products = lookups.list_products()
        self.customers = lookups.list_customers()
        self.product_model.setStringList([p[1] for p in self.products])
        self.customer_model.setStringList([name for _, name in self.customers])
        self._fill(
            self.rates_table,
            [
                (p[1], pricing.BASIS_WORDS[p[3]], format_rupees(p[2]) if p[2] is not None else "not set")
                for p in self.products
            ],
        )
        self._fill(
            self.stock_table,
            [(p[1], str(lookups.stock_for(p[0]))) for p in self.products],
        )
        self.refresh_day()

    # ------------------------------------------------------------------
    # Day Report tab
    # ------------------------------------------------------------------
    def _day_tab(self):
        tab = QWidget()
        self.day_box = QLineEdit()
        self.day_box.setText(date.today().isoformat())
        self.day_box.setFixedWidth(150)
        self.day_box.returnPressed.connect(self.refresh_day)

        nav = QHBoxLayout()
        nav.addWidget(self._button("◀", lambda: self._shift_day(-1)))
        nav.addWidget(self.day_box)
        nav.addWidget(self._button("▶", lambda: self._shift_day(1)))
        nav.addWidget(self._button("Today", self._go_today))
        nav.addStretch(1)

        # Opening cash sits in the top right corner.
        self.opening_label = QLabel("")
        self.opening_label.setStyleSheet("font-size: 20px; font-weight: 700;")
        self.opening_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.counted_label = QLabel("")
        self.counted_label.setObjectName("hint")
        self.counted_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        corner = QVBoxLayout()
        corner.addWidget(self.opening_label)
        corner.addWidget(self.counted_label)

        top = QHBoxLayout()
        top.addLayout(nav, 1)
        top.addLayout(corner)

        self.day_cards = {}
        cards = QGridLayout()
        for column, (caption, key) in enumerate(SUMMARY_CARDS):
            caption_label = QLabel(caption)
            caption_label.setObjectName("hint")
            value_label = QLabel("₹0")
            value_label.setStyleSheet("font-size: 18px; font-weight: 700;")
            cards.addWidget(caption_label, 0, column)
            cards.addWidget(value_label, 1, column)
            self.day_cards[key] = value_label

        self.bills_table = self._table(["Bill", "Time", "Customer", "Items", "Total", "Paid", "Pending"])
        self.owing_table = self._table(["Customer", "Owes"])
        self.history_table = self._table(["Time", "Type", "Details", "Method", "Amount"])

        bills_box = QVBoxLayout()
        bills_box.addWidget(QLabel("Purchases"))
        bills_box.addWidget(self.bills_table)
        owing_box = QVBoxLayout()
        owing_box.addWidget(QLabel("Customers who owe money"))
        owing_box.addWidget(self.owing_table)
        middle = QHBoxLayout()
        middle.addLayout(bills_box, 3)
        middle.addLayout(owing_box, 1)

        layout = QVBoxLayout(tab)
        layout.addLayout(top)
        layout.addLayout(cards)
        layout.addLayout(middle, 1)
        layout.addWidget(QLabel("Money history"))
        layout.addWidget(self.history_table, 1)
        return tab

    def _shift_day(self, days):
        try:
            current = date.fromisoformat(self.day_box.text().strip())
        except ValueError:
            self.say("Type the day as year-month-day.", error=True)
            return
        self.day_box.setText((current + timedelta(days=days)).isoformat())
        self.refresh_day()

    def _go_today(self):
        self.day_box.setText(date.today().isoformat())
        self.refresh_day()

    def refresh_day(self):
        """Fill the Day Report for the day in the box."""
        day = self.day_box.text().strip()
        try:
            data = day_view.day_data(day)
        except Exception as error:
            self.say(str(error), error=True)
            return

        self.opening_label.setText("Opening cash: " + format_rupees(data["opening_cash"]))
        if data["counted_cash"] is None:
            self.counted_label.setText("Counted at closing: not entered")
        else:
            self.counted_label.setText("Counted at closing: " + format_rupees(data["counted_cash"]))
        for key, label in self.day_cards.items():
            label.setText(format_rupees(data[key]))

        self._fill(self.bills_table, [
            (
                str(b["bill_no"]), b["time"], b["customer"], b["items"],
                format_rupees(b["total"]), format_rupees(b["paid"]),
                format_rupees(b["pending"]) if b["pending"] else "-",
            )
            for b in data["bills"]
        ])
        self._fill(self.owing_table, [(o["name"], format_rupees(o["outstanding"])) for o in data["owing"]])

        # Money history: green for money in, red for money out.
        self.history_table.setRowCount(0)
        for entry in data["history"]:
            row = self.history_table.rowCount()
            self.history_table.insertRow(row)
            money_in = entry["direction"] == "in"
            values = [
                entry["time"], entry["type"], entry["details"], entry["method"],
                ("+" if money_in else "-") + format_rupees(entry["amount"]),
            ]
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                if column == 4:
                    item.setForeground(QBrush(QColor("#2f855a" if money_in else "#c0392b")))
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.history_table.setItem(row, column, item)

    # ------------------------------------------------------------------
    # Rates tab
    # ------------------------------------------------------------------
    def _rates_tab(self):
        tab = QWidget()
        self.rates_table = self._table(["Product", "Priced", "Default rate"])

        self.rate_product = self._name_field("Product", self.product_model)
        self.rate_value = self._amount_field("New default rate (₹)")
        self.rate_value.returnPressed.connect(self.save_default_rate)

        self.special_customer = self._name_field("Customer", self.customer_model)
        self.special_product = self._name_field("Product", self.product_model)
        self.special_value = self._amount_field("Special rate (₹)")
        self.special_value.returnPressed.connect(self.save_special_rate)

        self.basis_product = self._name_field("Product", self.product_model)
        self.basis_choice = QComboBox()
        self.basis_choice.addItem("Rate per bag", pricing.BAG)
        self.basis_choice.addItem("Rate per 100 kg", pricing.PER_100KG)
        self.basis_value = self._amount_field("New rate (₹)")
        self.basis_value.returnPressed.connect(self.save_basis)

        grid = QGridLayout()
        grid.addWidget(QLabel("Change a default rate (in the way the product is already priced)"), 0, 0, 1, 3)
        grid.addWidget(self.rate_product, 1, 0)
        grid.addWidget(self.rate_value, 1, 1)
        grid.addWidget(self._button("Save", self.save_default_rate), 1, 2)
        grid.addWidget(QLabel("Special rate for one customer"), 2, 0, 1, 3)
        grid.addWidget(self.special_customer, 3, 0)
        grid.addWidget(self.special_product, 3, 1)
        grid.addWidget(self.special_value, 3, 2)
        grid.addWidget(self._button("Save special rate", self.save_special_rate), 4, 2)
        grid.addWidget(QLabel("Change how a product is priced (per bag / per 100 kg)"), 5, 0, 1, 3)
        grid.addWidget(self.basis_product, 6, 0)
        grid.addWidget(self.basis_choice, 6, 1)
        grid.addWidget(self.basis_value, 6, 2)
        grid.addWidget(self._button("Change pricing", self.save_basis), 7, 2)

        layout = QVBoxLayout(tab)
        layout.addWidget(self.rates_table, 1)
        layout.addLayout(grid)
        return tab

    def save_default_rate(self):
        product = self._pick_product(self.rate_product.text())
        if product is None:
            return
        rate = parse_rupees(self.rate_value.text())
        if not rate:
            self.say("Type a rate above zero.", error=True)
            return
        message = "Default rate for " + product[1] + " is now " + pricing.rate_text(product[3], rate) + "."
        if self._do(lambda: operations.set_product_rate(product[0], rate), message):
            self.rate_product.clear()
            self.rate_value.clear()
            self.rate_product.setFocus()

    def save_special_rate(self):
        customer = self._pick_customer(self.special_customer.text())
        if customer is None:
            return
        product = self._pick_product(self.special_product.text())
        if product is None:
            return
        rate = parse_rupees(self.special_value.text())
        if not rate:
            self.say("Type a rate above zero.", error=True)
            return
        message = customer[1] + " now pays " + pricing.rate_text(product[3], rate) + " for " + product[1] + "."
        if self._do(lambda: operations.set_customer_rate(customer[0], product[0], rate), message):
            self.special_product.clear()
            self.special_value.clear()
            self.special_product.setFocus()

    def save_basis(self):
        """Switch a product between 'rate per bag' and 'rate per 100 kg' (needs a new rate)."""
        product = self._pick_product(self.basis_product.text())
        if product is None:
            return
        basis = self.basis_choice.currentData()
        rate = parse_rupees(self.basis_value.text())
        if not rate:
            self.say("Type the new rate for the new pricing.", error=True)
            return
        if basis == product[3]:
            self.say(product[1] + " is already priced " + pricing.BASIS_WORDS[basis] + ". Use 'Change a default rate' above.", error=True)
            return
        yes_no = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        answer = QMessageBox.question(
            self,
            "Change how " + product[1] + " is priced?",
            product[1] + " will be priced " + pricing.rate_text(basis, rate) + ".\n\n"
            "Any special customer rates for this product will be removed (they were in the old unit).\n"
            "Bills already made are not changed.",
            yes_no,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        message = product[1] + " is now priced " + pricing.rate_text(basis, rate) + "."
        if self._do(lambda: pricing.set_basis(product[0], basis, rate, security.admin_user_id()), message):
            self.basis_product.clear()
            self.basis_value.clear()
            self.basis_product.setFocus()

    # ------------------------------------------------------------------
    # Stock tab
    # ------------------------------------------------------------------
    def _stock_tab(self):
        tab = QWidget()
        self.stock_table = self._table(["Product", "In stock (bags)"])

        self.stock_product = self._name_field("Product", self.product_model)
        self.stock_qty = QLineEdit()
        self.stock_qty.setPlaceholderText("Bags")
        self.stock_qty.setValidator(QIntValidator(1, 1000000, self))
        self.stock_qty.returnPressed.connect(self.save_arrival)

        grid = QGridLayout()
        grid.addWidget(QLabel("Record stock (Enter = new arrival)"), 0, 0, 1, 3)
        grid.addWidget(self.stock_product, 1, 0)
        grid.addWidget(self.stock_qty, 1, 1)
        grid.addWidget(self._button("New arrival", self.save_arrival), 1, 2)
        grid.addWidget(self._button("Set as opening stock", self.save_opening), 2, 2)

        layout = QVBoxLayout(tab)
        layout.addWidget(self.stock_table, 1)
        layout.addLayout(grid)
        return tab

    def _stock_action(self, function, label):
        product = self._pick_product(self.stock_product.text())
        if product is None:
            return
        text = self.stock_qty.text().strip()
        if not text.isdigit() or int(text) < 1:
            self.say("Type how many bags.", error=True)
            return
        quantity = int(text)
        message = "Recorded " + label + ": " + str(quantity) + " bags of " + product[1] + "."
        if self._do(lambda: function(product[0], quantity), message):
            self.stock_product.clear()
            self.stock_qty.clear()
            self.stock_product.setFocus()

    def save_arrival(self):
        self._stock_action(operations.add_stock_arrival, "new arrival")

    def save_opening(self):
        self._stock_action(operations.record_opening_stock, "opening stock")

    # ------------------------------------------------------------------
    # Products tab
    # ------------------------------------------------------------------
    def _products_tab(self):
        tab = QWidget()
        self.new_product_basis = QComboBox()
        self.new_product_basis.addItem("Rate per bag", pricing.BAG)
        self.new_product_basis.addItem("Rate per 100 kg", pricing.PER_100KG)
        self.new_product_basis.currentIndexChanged.connect(lambda *_: self._new_product_words())
        self.new_product_name = QLineEdit()
        self.new_product_name.setPlaceholderText("New product name")
        self.new_product_rate = self._amount_field("Default rate per bag (₹), optional")
        self.new_product_name.returnPressed.connect(lambda: self.new_product_rate.setFocus())
        self.new_product_rate.returnPressed.connect(self.add_product)

        grid = QGridLayout()
        grid.addWidget(QLabel("Add a new product you sell: first choose how it is priced"), 0, 0, 1, 4)
        grid.addWidget(self.new_product_basis, 1, 0)
        grid.addWidget(self.new_product_name, 1, 1)
        grid.addWidget(self.new_product_rate, 1, 2)
        grid.addWidget(self._button("Add product", self.add_product), 1, 3)

        layout = QVBoxLayout(tab)
        layout.addLayout(grid)
        layout.addStretch(1)
        return tab

    def _new_product_words(self):
        if self.new_product_basis.currentData() == pricing.PER_100KG:
            self.new_product_rate.setPlaceholderText("Default rate per 100 kg (₹), optional")
        else:
            self.new_product_rate.setPlaceholderText("Default rate per bag (₹), optional")

    def add_product(self):
        name = self.new_product_name.text().strip()
        if name == "":
            self.say("Type the product name.", error=True)
            return
        rate = None
        if self.new_product_rate.text().strip() != "":
            rate = parse_rupees(self.new_product_rate.text())
            if not rate:
                self.say("The rate must be above zero, or leave it empty.", error=True)
                return
        basis = self.new_product_basis.currentData()
        message = "Added product " + name + " (" + pricing.BASIS_WORDS[basis] + ")."
        if self._do(lambda: pricing.add_product(name, rate, basis, security.admin_user_id()), message):
            self.new_product_name.clear()
            self.new_product_rate.clear()
            self.new_product_name.setFocus()

    # ------------------------------------------------------------------
    # Cash tab
    # ------------------------------------------------------------------
    def _cash_tab(self):
        tab = QWidget()
        self.cash_day = QLineEdit()
        self.cash_day.setText(date.today().isoformat())
        self.cash_day.setPlaceholderText("Day (year-month-day)")
        self.opening_cash = self._amount_field("Opening cash (₹)")
        self.opening_cash.returnPressed.connect(self.save_opening_cash)
        self.counted_cash = self._amount_field("Counted cash at closing (₹)")
        self.counted_cash.returnPressed.connect(self.save_counted_cash)

        self.expense_category = QComboBox()
        self.expense_category.addItem("Supplier payment", "supplier_payment")
        self.expense_category.addItem("Expense", "expense")
        self.expense_category.addItem("Withdrawal (personal)", "withdrawal")
        self.expense_method = QComboBox()
        self.expense_method.addItem("Cash", "cash")
        self.expense_method.addItem("UPI", "upi")
        self.expense_payee = QLineEdit()
        self.expense_payee.setPlaceholderText("Paid to")
        self.expense_amount = self._amount_field("Amount (₹)")
        self.expense_note = QLineEdit()
        self.expense_note.setPlaceholderText("What for (Enter to save)")
        self.expense_note.returnPressed.connect(self.save_expense)

        grid = QGridLayout()
        grid.addWidget(QLabel("Day"), 0, 0)
        grid.addWidget(self.cash_day, 0, 1)
        grid.addWidget(QLabel("Cash in the drawer"), 1, 0, 1, 3)
        grid.addWidget(self.opening_cash, 2, 0)
        grid.addWidget(self._button("Save opening cash", self.save_opening_cash), 2, 1)
        grid.addWidget(self.counted_cash, 3, 0)
        grid.addWidget(self._button("Save counted cash", self.save_counted_cash), 3, 1)
        grid.addWidget(QLabel("Money going out"), 4, 0, 1, 3)
        grid.addWidget(self.expense_category, 5, 0)
        grid.addWidget(self.expense_method, 5, 1)
        grid.addWidget(self.expense_payee, 6, 0)
        grid.addWidget(self.expense_amount, 6, 1)
        grid.addWidget(self.expense_note, 7, 0, 1, 2)
        grid.addWidget(self._button("Save expense", self.save_expense), 7, 2)

        layout = QVBoxLayout(tab)
        layout.addLayout(grid)
        layout.addStretch(1)
        return tab

    def save_opening_cash(self):
        amount = parse_rupees(self.opening_cash.text())
        if amount is None:
            self.say("Type the opening cash amount (0 is fine).", error=True)
            return
        day = self.cash_day.text().strip()
        if self._do(lambda: cash_ops.set_opening_cash(day, amount), "Opening cash for " + day + " saved."):
            self.opening_cash.clear()

    def save_counted_cash(self):
        amount = parse_rupees(self.counted_cash.text())
        if amount is None:
            self.say("Type the counted cash amount.", error=True)
            return
        day = self.cash_day.text().strip()
        if self._do(lambda: cash_ops.set_counted_cash(day, amount), "Counted cash for " + day + " saved."):
            self.counted_cash.clear()

    def save_expense(self):
        amount = parse_rupees(self.expense_amount.text())
        if not amount:
            self.say("Type an amount above zero.", error=True)
            return
        category = self.expense_category.currentData()
        method = self.expense_method.currentData()
        payee = self.expense_payee.text().strip() or None
        note = self.expense_note.text().strip() or None
        day = self.cash_day.text().strip() or None
        message = "Saved: " + format_rupees(amount) + " (" + self.expense_category.currentText().lower() + ")."
        if self._do(lambda: cash_ops.add_expense(category, payee, method, amount, note, day), message):
            self.expense_payee.clear()
            self.expense_amount.clear()
            self.expense_note.clear()
            self.expense_amount.setFocus()

    # ------------------------------------------------------------------
    # Shop tab: what is printed at the top of every bill, and the admin PIN
    # ------------------------------------------------------------------
    def _shop_tab(self):
        tab = QWidget()
        self.shop_name_box = QLineEdit()
        self.shop_name_box.setPlaceholderText("Shop name")
        self.shop_name_box.setText(settings.get("shop_name"))
        self.shop_address_box = QLineEdit()
        self.shop_address_box.setPlaceholderText("Address")
        self.shop_address_box.setText(settings.get("shop_address"))
        self.shop_phone_box = QLineEdit()
        self.shop_phone_box.setPlaceholderText("Phone number")
        self.shop_phone_box.setText(settings.get("shop_phone"))
        self.shop_name_box.returnPressed.connect(lambda: self.shop_address_box.setFocus())
        self.shop_address_box.returnPressed.connect(lambda: self.shop_phone_box.setFocus())
        self.shop_phone_box.returnPressed.connect(self.save_shop)

        grid = QGridLayout()
        grid.addWidget(QLabel("Printed at the top of every bill"), 0, 0, 1, 2)
        grid.addWidget(QLabel("Shop name"), 1, 0)
        grid.addWidget(self.shop_name_box, 1, 1)
        grid.addWidget(QLabel("Address"), 2, 0)
        grid.addWidget(self.shop_address_box, 2, 1)
        grid.addWidget(QLabel("Phone"), 3, 0)
        grid.addWidget(self.shop_phone_box, 3, 1)
        grid.addWidget(self._button("Save shop details", self.save_shop), 4, 1)
        self.backup_box = QLineEdit()
        self.backup_box.setPlaceholderText("For example  C:\\ShopBackups;E:\\ShopBackups")
        self.backup_box.setText(";".join(backup.configured_folders()))
        self.backup_box.returnPressed.connect(self.save_backup_folders)
        grid.addWidget(QLabel("Backups (made automatically when the program closes)"), 5, 0, 1, 2)
        grid.addWidget(QLabel("Folders"), 6, 0)
        grid.addWidget(self.backup_box, 6, 1)
        grid.addWidget(self._button("Save backup folders", self.save_backup_folders), 7, 1)
        grid.addWidget(self._button("Back up now", self.backup_now), 8, 1)
        grid.addWidget(QLabel("Admin PIN"), 9, 0, 1, 2)
        grid.addWidget(self._button("Change admin PIN", self.change_pin), 10, 1)
        grid.setColumnStretch(1, 1)

        layout = QVBoxLayout(tab)
        layout.addLayout(grid)
        layout.addStretch(1)
        return tab

    def save_shop(self):
        name = self.shop_name_box.text().strip()
        if name == "":
            self.say("Type the shop name.", error=True)
            return
        try:
            settings.set_many({
                "shop_name": name,
                "shop_address": self.shop_address_box.text(),
                "shop_phone": self.shop_phone_box.text(),
            })
        except Exception as error:
            self.say(str(error), error=True)
            return
        self.say("Shop details saved. They will appear on the next bill you print.")

    def change_pin(self):
        if pin_dialog.change_pin(self):
            self.say("Admin PIN changed.")

    def save_backup_folders(self):
        text = ";".join(part.strip() for part in self.backup_box.text().split(";") if part.strip())
        try:
            settings.set_many({"backup_folders": text})
        except Exception as error:
            self.say(str(error), error=True)
            return
        self.say("Backup folders saved. Use Back up now to try them.")

    def backup_now(self):
        """Make a backup straight away and say where it went."""
        try:
            results = backup.backup_database()
        except Exception as error:
            self.say("Backup failed: " + str(error), error=True)
            return
        report = "  |  ".join(folder + ": " + message for folder, _, message in results)
        if any(path for _, path, _ in results):
            self.say(report)
        else:
            self.say("NO backup was saved.  " + report, error=True)


AdminDialog = AdminPage  # the older name still works
