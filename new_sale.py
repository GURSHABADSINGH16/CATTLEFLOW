"""The New Sale screen. It is built to be used from the keyboard.

This file only collects what the operator types and shows results.
All the real work (saving the bill, stock, payments) is done by billing.py.

Keys:  Enter = next field.  Enter on an EMPTY Product box = go to payment.
       F2 full cash   F3 full UPI   F4 udhaar (nothing paid now)
       F6 change rate   F7 weight per bag / total   F8 remove last line   F9 customers   F10 admin   F11 bills   Ctrl+S save   Esc new bill
"""
import os
import sys

from PySide6.QtCore import QEvent, QRegularExpression, QStringListModel, Qt
from PySide6.QtGui import (
    QIntValidator,
    QKeySequence,
    QRegularExpressionValidator,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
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
    QVBoxLayout,
    QWidget,
)

import backup
import billing
import lookups
import operations
import pricing
import receipts
import settings
from money import format_rupees, parse_rupees, plain_rupees

WALK_IN = "Walk-in"

STYLE = """
QWidget { font-family: "Segoe UI"; font-size: 15px; color: #1f2933; background: #f6f7f9; }
QLabel { background: transparent; }
QLineEdit { background: white; border: 1px solid #cbd2d9; border-radius: 6px; padding: 8px 10px; }
QLineEdit:focus { border: 2px solid #2f6fed; }
QTableWidget { background: white; border: 1px solid #cbd2d9; border-radius: 6px; gridline-color: #e4e7eb; }
QHeaderView::section { background: #eef0f3; border: none; padding: 8px; font-weight: 600; }
QPushButton { background: #2f6fed; color: white; border: none; border-radius: 6px; padding: 10px 18px; font-weight: 600; }
QPushButton:hover { background: #2559c4; }
QPushButton#secondary { background: #e4e7eb; color: #1f2933; }
QLabel#title { font-size: 24px; font-weight: 700; }
QLabel#hint { color: #6b7280; font-size: 13px; }
QLabel#total { font-size: 36px; font-weight: 700; }
"""


def find_names(text, names):
    """Which names does the typed text mean? Tries exact, then starts-with, then contains.

    Returns a list: one name = clear match, several = unclear, none = no match.
    """
    typed = text.strip().lower()
    if not typed:
        return []
    rules = (
        lambda name: name == typed,
        lambda name: name.startswith(typed),
        lambda name: typed in name,
    )
    for rule in rules:
        hits = [name for name in names if rule(name.lower())]
        if hits:
            return hits
    return []


class NewSaleWindow(QWidget):
    def __init__(self, title="New Sale", backup_on_close=True, print_to_pdf=False):
        super().__init__()
        self.backup_on_close = backup_on_close  # off in practice mode
        self.print_to_pdf = print_to_pdf  # practice mode saves PDFs instead of printing
        self.custom_rate = False  # True while a hand-typed rate is in the Rate box
        self.warned_for = None  # customer already warned about on this bill
        mode = settings.get("weight_mode", "bag")
        self.weight_mode = mode if mode in ("bag", "total") else "bag"  # how 'Weight observed' is typed
        self.setWindowTitle(title)
        self.resize(1080, 740)
        self.lines = []      # the products on the bill being made
        self.busy = False    # stops one bill being saved twice
        self.customers = []
        self.products = []
        self.customer_ids = {}
        self._build_screen()
        self._add_shortcuts()
        self.reload_lookups()
        self.new_bill()

    # ------------------------------------------------------------------
    # Building the screen
    # ------------------------------------------------------------------
    def _build_screen(self):
        title = QLabel("New Sale")
        title.setObjectName("title")
        hint = QLabel(
            "Enter = next field   |   Enter on an empty Product box = go to payment   |   "
            "F2 Full cash   F3 Full UPI   F4 Udhaar   |   F6 Change rate   F7 Weight per bag / total   F8 Remove last line   F9 Customers   F10 Admin   F11 Bills   |   "
            "Ctrl+S Save   |   Esc New bill"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)

        amount_rule = QRegularExpressionValidator(QRegularExpression(r"\d{0,9}(\.\d{0,2})?"), self)

        # --- the entry row: customer, product, bags, rate ---
        self.customer = QLineEdit()
        self.customer.setPlaceholderText("Customer name")
        self.customer_model = QStringListModel(self)
        customer_completer = QCompleter(self.customer_model, self)
        customer_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        customer_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.customer.setCompleter(customer_completer)
        customer_completer.activated.connect(lambda *_: self.customer_done())

        self.product = QLineEdit()
        self.product.setPlaceholderText("Product (type a few letters)")
        self.product_model = QStringListModel(self)
        product_completer = QCompleter(self.product_model, self)
        product_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        product_completer.setCompletionMode(QCompleter.CompletionMode.InlineCompletion)
        self.product.setCompleter(product_completer)

        self.qty = QLineEdit()
        self.qty.setPlaceholderText("Bags")
        self.qty.setValidator(QIntValidator(1, 100000, self))

        # Weight observed: shown only for a product priced per 100 kg.
        weight_rule = QRegularExpressionValidator(QRegularExpression(r"\d{0,7}(\.\d{0,3})?"), self)
        self.weight_label = QLabel("Weight observed (kg per bag)")
        self.weight = QLineEdit()
        self.weight.setPlaceholderText("kg")
        self.weight.setValidator(weight_rule)
        self.weight_hint = QLabel("")
        self.weight_hint.setObjectName("hint")
        self.rate_label = QLabel("Rate (₹ per bag)")
        for widget in (self.weight_label, self.weight, self.weight_hint):
            widget.setVisible(False)

        self.rate = QLineEdit()
        self.rate.setPlaceholderText("Rate")
        self.rate.setValidator(amount_rule)

        self.stock_label = QLabel("")
        self.stock_label.setObjectName("hint")

        form = QGridLayout()
        form.addWidget(QLabel("Customer"), 0, 0)
        form.addWidget(QLabel("Product"), 0, 1)
        form.addWidget(QLabel("Bags"), 0, 2)
        form.addWidget(self.weight_label, 0, 3)
        form.addWidget(self.rate_label, 0, 4)
        form.addWidget(self.customer, 1, 0)
        form.addWidget(self.product, 1, 1)
        form.addWidget(self.qty, 1, 2)
        form.addWidget(self.weight, 1, 3)
        form.addWidget(self.rate, 1, 4)
        form.addWidget(self.stock_label, 2, 1)
        form.addWidget(self.weight_hint, 2, 3)
        form.setColumnStretch(0, 3)
        form.setColumnStretch(1, 3)
        form.setColumnStretch(2, 1)
        form.setColumnStretch(3, 2)
        form.setColumnStretch(4, 2)

        # --- the bill lines ---
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Product", "Bags", "Weight (kg)", "Rate", "Amount"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)

        # --- payment boxes ---
        self.cash = QLineEdit()
        self.cash.setPlaceholderText("0")
        self.cash.setValidator(amount_rule)
        self.upi = QLineEdit()
        self.upi.setPlaceholderText("0")
        self.upi.setValidator(amount_rule)

        payment = QGridLayout()
        payment.addWidget(QLabel("Cash received (₹)"), 0, 0)
        payment.addWidget(QLabel("UPI received (₹)"), 0, 1)
        payment.addWidget(self.cash, 1, 0)
        payment.addWidget(self.upi, 1, 1)

        # --- totals ---
        total_caption = QLabel("Bill total")
        total_caption.setObjectName("hint")
        self.total_label = QLabel("₹0")
        self.total_label.setObjectName("total")
        self.paid_label = QLabel("Paid: ₹0")
        self.balance_label = QLabel("")

        totals = QVBoxLayout()
        totals.addWidget(total_caption)
        totals.addWidget(self.total_label)
        totals.addWidget(self.paid_label)
        totals.addWidget(self.balance_label)

        self.save_button = QPushButton("Save bill  (Ctrl+S)")
        self.new_button = QPushButton("New bill  (Esc)")
        self.new_button.setObjectName("secondary")
        buttons = QHBoxLayout()
        buttons.addWidget(self.new_button)
        buttons.addStretch(1)
        buttons.addWidget(self.save_button)

        bottom = QHBoxLayout()
        bottom.addLayout(payment, 3)
        bottom.addSpacing(30)
        bottom.addLayout(totals, 2)

        self.status = QLabel("")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(12)
        layout.addWidget(title)
        layout.addWidget(hint)
        layout.addLayout(form)
        layout.addWidget(self.table, 1)
        layout.addLayout(bottom)
        layout.addLayout(buttons)
        layout.addWidget(self.status)

        # --- what each key press does ---
        self.customer.returnPressed.connect(self.customer_done)
        self.product.returnPressed.connect(self.product_done)
        self.qty.returnPressed.connect(self.qty_done)
        self.weight.returnPressed.connect(self.weight_done)
        self.rate.returnPressed.connect(self.rate_done)
        self.rate.textEdited.connect(lambda *_: self._mark_custom_rate())
        self.cash.returnPressed.connect(self.cash_done)
        self.upi.returnPressed.connect(self.save)
        self.cash.textChanged.connect(lambda *_: self.refresh_totals())
        self.upi.textChanged.connect(lambda *_: self.refresh_totals())
        self.save_button.clicked.connect(self.save)
        self.new_button.clicked.connect(self.escape_pressed)

        # Tab goes through the boxes in this order.
        QWidget.setTabOrder(self.customer, self.product)
        QWidget.setTabOrder(self.product, self.qty)
        QWidget.setTabOrder(self.qty, self.weight)
        QWidget.setTabOrder(self.weight, self.rate)
        QWidget.setTabOrder(self.rate, self.cash)
        QWidget.setTabOrder(self.cash, self.upi)
        QWidget.setTabOrder(self.upi, self.save_button)
        QWidget.setTabOrder(self.save_button, self.new_button)

    def _add_shortcuts(self):
        keys = (
            ("F2", self.full_cash),
            ("F3", self.full_upi),
            ("F4", self.udhaar),
            ("F6", self.edit_rate),
            ("F7", self.toggle_weight_mode),
            ("F8", self.remove_last),
            ("Ctrl+S", self.save),
            ("Esc", self.escape_pressed),
        )
        for key, action in keys:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(action)

    # ------------------------------------------------------------------
    # Small helpers
    # ------------------------------------------------------------------
    def reload_lookups(self):
        """Read customers and products from the database again."""
        self.customers = lookups.list_customers()
        self.products = lookups.list_products()
        self.customer_ids = {name.lower(): cid for cid, name in self.customers}
        self.customer_model.setStringList([name for _, name in self.customers])
        self.product_model.setStringList([p[1] for p in self.products])

    def say(self, text="", error=False):
        """Show a short message at the bottom (red for problems)."""
        self.status.setStyleSheet("color: #c0392b;" if error else "color: #2f855a;")
        self.status.setText(text)

    def current_product(self):
        """The product typed in the Product box, as (id, name, default_rate), or None."""
        typed = self.product.text().strip().lower()
        for product in self.products:
            if product[1].lower() == typed:
                return product
        return None

    def available(self, product_id):
        """Bags in stock minus what is already on this bill."""
        on_bill = sum(l["quantity"] for l in self.lines if l["product_id"] == product_id)
        return lookups.stock_for(product_id) - on_bill

    def bill_total(self):
        return sum(l["amount"] for l in self.lines)

    def refresh_rate(self):
        """Fill the Rate box: this customer's own rate if they have one, else the default."""
        product = self.current_product()
        if product is None or self.custom_rate:
            return
        customer_id = self.customer_ids.get(self.customer.text().strip().lower())
        if customer_id is None:
            rate = product[2]
        else:
            rate = lookups.rate_for(customer_id, product[0])
        self.rate.setText(plain_rupees(rate) if rate is not None else "")

    def show_stock(self):
        product = self.current_product()
        if product is None:
            self.stock_label.setText("")
        else:
            self.stock_label.setText("In stock: " + str(self.available(product[0])) + " bags")

    def uses_weight(self, product=None):
        """True if this product is priced per 100 kg (so the weight is needed)."""
        product = product or self.current_product()
        return product is not None and product[3] == pricing.PER_100KG

    def show_entry_fields(self):
        """Show the weight box only for a product priced per 100 kg, and name the rate to match."""
        weighed = self.uses_weight()
        for widget in (self.weight_label, self.weight, self.weight_hint):
            widget.setVisible(weighed)
        self.rate_label.setText("Rate (₹ per 100 kg)" if weighed else "Rate (₹ per bag)")
        if weighed:
            self.update_weight_words()

    def update_weight_words(self):
        if self.weight_mode == "bag":
            self.weight_label.setText("Weight observed (kg per bag)")
            self.weight_hint.setText("F7: type the total weight instead")
        else:
            self.weight_label.setText("Weight observed (kg, total)")
            self.weight_hint.setText("F7: type the weight per bag instead")

    def toggle_weight_mode(self):
        """F7: type the weight observed per bag, or as the total for the whole line."""
        self.weight_mode = "total" if self.weight_mode == "bag" else "bag"
        try:
            settings.set_many({"weight_mode": self.weight_mode})
        except Exception:
            pass  # still switches for now, it just will not be remembered
        self.weight.clear()
        self.prefill_weight()
        self.update_weight_words()
        self.say("Weight is now typed " + ("per bag." if self.weight_mode == "bag" else "as the total for the line."))
        if self.uses_weight():
            self.weight.setFocus()

    def prefill_weight(self):
        """Per-bag mode: fill in the weight last used for this product, so Enter accepts it."""
        product = self.current_product()
        if product is None or not self.uses_weight(product) or self.weight_mode != "bag":
            return
        grams = None
        for line in reversed(self.lines):  # first choice: the same product earlier on this bill
            if line["product_id"] == product[0] and line["weight_g"]:
                grams = round(line["weight_g"] / line["quantity"])
                break
        if grams is None:  # otherwise: the last saved bill with this product
            grams = lookups.last_bag_grams(product[0])
        if grams:
            self.weight.setText(pricing.kg_text(grams))

    # ------------------------------------------------------------------
    # Entering a bill, field by field
    # ------------------------------------------------------------------
    def customer_done(self):
        if self.customer.text().strip() == "":
            self.customer.setText(WALK_IN)
        text = self.customer.text().strip()
        hits = find_names(text, [name for _, name in self.customers])
        if len(hits) == 1:
            self.customer.setText(hits[0])
            self.say("")
            if not self.confirm_pending(hits[0]):
                self.customer.setFocus()
                self.customer.selectAll()
                return
        elif len(hits) > 1:
            self.say("Several customers match. Keep typing to narrow it down.", error=True)
            return
        else:
            self.say('"' + text + '" is a new customer. They will be added when you save.')
        self.refresh_rate()
        self.product.setFocus()

    def confirm_pending(self, name):
        """If this customer already owes money, ask once whether to go on. True = go on."""
        customer_id = self.customer_ids.get(name.lower())
        if customer_id is None or customer_id == self.warned_for:
            return True
        owed = lookups.balance_for(customer_id)
        if owed <= 0:
            return True
        yes_no = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        answer = QMessageBox.question(
            self,
            "Pending amount",
            name + " already has a pending amount of " + format_rupees(owed)
            + ".\n\nDo you still wish to continue?",
            yes_no,
            QMessageBox.StandardButton.Yes,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        self.warned_for = customer_id
        return True

    def product_done(self):
        text = self.product.text().strip()
        if text == "":
            if self.lines:
                self.cash.setFocus()
                self.cash.selectAll()
            else:
                self.say("Add a product first.", error=True)
            return
        hits = find_names(text, [p[1] for p in self.products])
        if len(hits) == 0:
            self.say("No product matches that.", error=True)
            return
        if len(hits) > 1:
            self.say("More than one product matches. Keep typing.", error=True)
            return
        self.product.setText(hits[0])
        self.custom_rate = False
        self.refresh_rate()
        self.show_stock()
        self.show_entry_fields()
        self.weight.clear()
        self.prefill_weight()
        self.say("")
        self.qty.setFocus()

    def qty_done(self):
        """Enter on Bags: a product priced per 100 kg goes on to the weight box; any other
        product is added using the rate already filled in (or asks for the rate if there is none)."""
        if self.qty.text().strip() == "":
            self.say("Type how many bags.", error=True)
            return
        if self.uses_weight():
            self.weight.setFocus()
            self.weight.selectAll()
        else:
            self.rate_or_add()

    def rate_or_add(self):
        if parse_rupees(self.rate.text()):
            self.rate_done()
        else:
            self.say("No rate set for this product yet. Type the rate and press Enter.")
            self.rate.setFocus()
            self.rate.selectAll()

    def weight_done(self):
        """Enter on the weight box."""
        if pricing.parse_kg(self.weight.text()) is None:
            self.say("Type the weight observed in kg (for example 49.5).", error=True)
            return
        self.rate_or_add()

    def edit_rate(self):
        """F6: jump to the Rate box to use a different rate on this bill only."""
        if self.current_product() is None:
            self.say("Pick a product first.", error=True)
            return
        self.custom_rate = True
        self.say("Type the new rate for this line and press Enter.")
        self.rate.setFocus()
        self.rate.selectAll()

    def rate_done(self):
        """Enter in the Rate box adds the line to the bill."""
        product = self.current_product()
        if product is None:
            self.say("Pick a product first.", error=True)
            self.product.setFocus()
            return
        quantity_text = self.qty.text().strip()
        if not quantity_text.isdigit() or int(quantity_text) < 1:
            self.say("Type how many bags.", error=True)
            self.qty.setFocus()
            return
        quantity = int(quantity_text)
        rate = parse_rupees(self.rate.text())
        if rate is None or rate == 0:
            self.say("Type the rate for this product.", error=True)
            self.rate.setFocus()
            return
        left = self.available(product[0])
        if quantity > left:
            self.say("Only " + str(left) + " bags of " + product[1] + " available.", error=True)
            self.qty.setFocus()
            self.qty.selectAll()
            return
        weight_g = None
        if product[3] == pricing.PER_100KG:
            entered = pricing.parse_kg(self.weight.text())
            if entered is None:
                self.say("Type the weight observed in kg.", error=True)
                self.weight.setFocus()
                return
            weight_g = entered * quantity if self.weight_mode == "bag" else entered
        if product[2] is None:
            self.offer_default_rate(product, rate)
        self.lines.append({
            "product_id": product[0], "name": product[1], "quantity": quantity, "rate": rate,
            "basis": product[3], "weight_g": weight_g,
            "amount": pricing.line_total(product[3], quantity, rate, weight_g),
        })
        self.refresh_lines()
        self.custom_rate = False
        self.product.clear()
        self.qty.clear()
        self.weight.clear()
        self.rate.clear()
        self.stock_label.setText("")
        self.show_entry_fields()
        self.say("Added " + str(quantity) + " x " + product[1] + ".")
        self.product.setFocus()

    def offer_default_rate(self, product, rate):
        """First time a product is sold with no rate: offer to save it as the default."""
        yes_no = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        answer = QMessageBox.question(
            self,
            "Save this rate?",
            "Save " + pricing.rate_text(product[3], rate) + " as the default rate for " + product[1]
            + "?\n\nNext time it will fill in automatically.",
            yes_no,
            QMessageBox.StandardButton.Yes,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            operations.set_product_rate(product[0], rate)
        except Exception as error:
            QMessageBox.warning(self, "Rate not saved", str(error))
            return
        self.reload_lookups()

    def cash_done(self):
        self.upi.setFocus()
        self.upi.selectAll()

    # ------------------------------------------------------------------
    # The bill lines and totals
    # ------------------------------------------------------------------
    def refresh_lines(self):
        self.table.setRowCount(0)
        for line in self.lines:
            row = self.table.rowCount()
            self.table.insertRow(row)
            weighed = line["basis"] == pricing.PER_100KG
            values = [
                line["name"],
                str(line["quantity"]),
                pricing.kg_text(line["weight_g"]) if weighed else "-",
                format_rupees(line["rate"]) + (" /100 kg" if weighed else " /bag"),
                format_rupees(line["amount"]),
            ]
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                if column > 0:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                self.table.setItem(row, column, item)
        self.refresh_totals()

    def paid_so_far(self):
        cash = parse_rupees(self.cash.text()) or 0
        upi = parse_rupees(self.upi.text()) or 0
        return cash, upi

    def refresh_totals(self):
        total = self.bill_total()
        cash, upi = self.paid_so_far()
        paid = cash + upi
        self.total_label.setText(format_rupees(total))
        self.paid_label.setText("Paid: " + format_rupees(paid))
        if not self.lines:
            self.balance_label.setText("")
        elif paid > total:
            self.balance_label.setStyleSheet("color: #c0392b; font-weight: 600;")
            self.balance_label.setText("Paid is more than the bill")
        elif paid < total:
            self.balance_label.setStyleSheet("color: #b7791f; font-weight: 600;")
            self.balance_label.setText("Udhaar: " + format_rupees(total - paid))
        else:
            self.balance_label.setStyleSheet("color: #2f855a; font-weight: 600;")
            self.balance_label.setText("Fully paid")

    def remove_last(self):
        if self.lines:
            gone = self.lines.pop()
            self.refresh_lines()
            self.show_stock()
            self.say("Removed " + gone["name"] + ".")

    # ------------------------------------------------------------------
    # Payment shortcuts
    # ------------------------------------------------------------------
    def _set_payment(self, cash, upi):
        if not self.lines:
            self.say("Add a product first.", error=True)
            return
        self.cash.setText(plain_rupees(cash) if cash else "")
        self.upi.setText(plain_rupees(upi) if upi else "")
        self.upi.setFocus()  # Enter here saves the bill

    def full_cash(self):
        self._set_payment(self.bill_total(), 0)

    def full_upi(self):
        self._set_payment(0, self.bill_total())

    def udhaar(self):
        self._set_payment(0, 0)

    # ------------------------------------------------------------------
    # Saving
    # ------------------------------------------------------------------
    def save(self):
        if self.busy:
            return
        if not self.lines:
            self.say("Add at least one product first.", error=True)
            self.product.setFocus()
            return

        name = self.customer.text().strip() or WALK_IN
        cash, upi = self.paid_so_far()
        paid = cash + upi
        total = self.bill_total()
        if paid > total:
            self.say("The amount paid is more than the bill total.", error=True)
            self.cash.setFocus()
            return
        if name.lower() == WALK_IN.lower() and paid != total:
            self.say("Walk-in customers must pay in full. Pick a customer for udhaar.", error=True)
            self.customer.setFocus()
            self.customer.selectAll()
            return

        customer_id = self.customer_ids.get(name.lower())
        if customer_id is None:
            yes_no = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            answer = QMessageBox.question(
                self,
                "New customer",
                '"' + name + '" is not in the customer list.\n\nAdd them as a new customer?',
                yes_no,
                QMessageBox.StandardButton.Yes,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self.customer.setFocus()
                return
            try:
                customer_id = lookups.add_customer(name)
            except ValueError as error:
                QMessageBox.warning(self, "Could not add customer", str(error))
                return
            self.reload_lookups()

        items = [
            {"product_id": l["product_id"], "quantity": l["quantity"], "rate": l["rate"],
             "rate_basis": l["basis"], "weight_g": l["weight_g"]}
            for l in self.lines
        ]
        payments = []
        if cash:
            payments.append({"method": "cash", "amount": cash})
        if upi:
            payments.append({"method": "upi", "amount": upi})

        self.busy = True
        try:
            result = billing.save_bill(customer_id, items, payments)
        except Exception as error:  # show any problem instead of crashing
            QMessageBox.critical(
                self,
                "Bill NOT saved",
                str(error) + "\n\nNothing was saved. Fix the problem and try again.",
            )
            return
        finally:
            self.busy = False

        yes_no = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        answer = QMessageBox.question(
            self,
            "Bill saved",
            "Bill No. " + str(result["bill_no"]) + " saved.\nTotal: "
            + format_rupees(result["total"])
            + "\n\nPrint 2 copies (customer and shop)?",
            yes_no,
            QMessageBox.StandardButton.Yes,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.print_bill(result)
        self.new_bill()
        self.say("Saved bill No. " + str(result["bill_no"]) + ".")

    def print_bill(self, result):
        """Print both copies. The bill is already saved, so a printing problem loses nothing."""
        folder = None
        if self.print_to_pdf:
            folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "receipts_practice")
        try:
            pdf_path = receipts.print_receipt(result["sale_id"], folder)
        except Exception as error:
            QMessageBox.warning(
                self,
                "Could not print",
                "The bill is saved safely, but it could not be printed:\n" + str(error),
            )
            return
        if pdf_path:
            QMessageBox.information(self, "Practice receipt", "Receipt saved as:\n" + pdf_path)

    # ------------------------------------------------------------------
    # Admin, refreshing, closing
    # ------------------------------------------------------------------
    def _mark_custom_rate(self):
        self.custom_rate = True

    def refresh_from_database(self):
        """Re-read customers, products, rates and stock (e.g. after changes in Admin)."""
        self.reload_lookups()
        self.refresh_rate()
        self.show_stock()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self.refresh_from_database()

    def on_show(self):
        """Called when this screen is shown: read rates, stock and customers again."""
        self.say("")
        self.refresh_from_database()

    def focus_first(self):
        self.customer.setFocus()
        self.customer.selectAll()

    def known_customer_name(self):
        """The customer typed in the box, if they are a real customer (not Walk-in)."""
        name = self.customer.text().strip()
        if name.lower() in self.customer_ids and name.lower() != WALK_IN.lower():
            return name
        return None

    def closeEvent(self, event):
        """Make a backup when the program is closed."""
        if self.backup_on_close:
            try:
                results = backup.backup_database()
                if not any(path for _, path, _ in results):
                    problems = "\n".join(folder + ": " + message for folder, _, message in results)
                    QMessageBox.warning(self, "Backup failed", "No backup could be saved.\n\n" + problems)
            except Exception as error:
                QMessageBox.warning(self, "Backup failed", str(error))
        event.accept()

    # ------------------------------------------------------------------
    # Starting over
    # ------------------------------------------------------------------
    def new_bill(self):
        self.lines = []
        self.custom_rate = False
        self.warned_for = None
        self.refresh_lines()
        self.product.clear()
        self.qty.clear()
        self.weight.clear()
        self.rate.clear()
        self.cash.clear()
        self.upi.clear()
        self.stock_label.setText("")
        self.show_entry_fields()
        self.customer.setText(WALK_IN)
        self.say("")
        self.customer.setFocus()
        self.customer.selectAll()

    def escape_pressed(self):
        if self.lines:
            yes_no = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            answer = QMessageBox.question(
                self,
                "Start a new bill?",
                "The bill you are making has not been saved. Throw it away?",
                yes_no,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.new_bill()


def run(title="New Sale", backup_on_close=True, print_to_pdf=False):
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyleSheet(STYLE)
    window = NewSaleWindow(title, backup_on_close, print_to_pdf)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    run()
