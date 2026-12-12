"""The main window: a menu down the left side, the screens on the right.

Switch screens with the mouse, or with the keyboard:
    Ctrl+1 New Sale   Ctrl+2 Customers   Ctrl+3 Bills
    Ctrl+4 Inventory  Ctrl+5 Reports     Ctrl+6 Admin
    (F9 Customers, F10 Admin and F11 Bills also work)   Ctrl+T light / dark

Reports and Admin need the admin PIN. A backup is made when the program closes.
"""
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import backup
import pin_dialog
import settings
import theme
from admin import AdminPage
from bills_screen import BillsPage
from customers_screen import CustomersPage
from inventory_screen import InventoryPage
from new_sale import NewSaleWindow
from reports_screen import ReportsPage

NAV = [
    ("sale", "New Sale", "Ctrl+1"),
    ("customers", "Customers", "Ctrl+2"),
    ("bills", "Bills", "Ctrl+3"),
    ("inventory", "Inventory", "Ctrl+4"),
    ("reports", "Reports", "Ctrl+5"),
    ("admin", "Admin", "Ctrl+6"),
]
PROTECTED = ("reports", "admin")  # these need the admin PIN


class MainWindow(QWidget):
    def __init__(self, title="CattleFlow", backup_on_close=True, print_to_pdf=False):
        super().__init__()
        self.setWindowTitle(title)
        self.resize(1360, 820)
        self.backup_on_close = backup_on_close
        self.theme = settings.get("theme", "light")
        if self.theme not in theme.PALETTES:
            self.theme = "light"
        self.current = "sale"

        # --- the screens ---
        self.sale = NewSaleWindow(title, backup_on_close=False, print_to_pdf=print_to_pdf)
        self.pages = {
            "sale": self.sale,
            "customers": CustomersPage(),
            "bills": BillsPage(self.sale),  # reprinting goes through the New Sale screen
            "inventory": InventoryPage(),
            "reports": ReportsPage(),
            "admin": AdminPage(),
        }
        self.stack = QStackedWidget()
        for page in self.pages.values():
            self.stack.addWidget(page)

        # --- the side menu ---
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(230)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(12, 18, 12, 16)
        side.setSpacing(4)

        self.brand = QLabel("")
        self.brand.setObjectName("brand")
        self.brand.setWordWrap(True)
        side.addWidget(self.brand)
        side.addSpacing(16)

        self.nav_buttons = {}
        for key, label, keys in NAV:
            button = QPushButton(label)
            button.setObjectName("nav")
            button.setCheckable(True)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # keeps the keyboard in the screen's boxes
            button.setToolTip(keys)
            button.clicked.connect(lambda *_, k=key: self.go(k))
            side.addWidget(button)
            self.nav_buttons[key] = button

        side.addStretch(1)
        if print_to_pdf:
            practice = QLabel("PRACTICE MODE\nmade-up data")
            practice.setObjectName("practice")
            side.addWidget(practice)
            side.addSpacing(8)
        keys_hint = QLabel("Ctrl+1 to Ctrl+6 switch screens")
        keys_hint.setObjectName("hint")
        keys_hint.setWordWrap(True)
        side.addWidget(keys_hint)
        self.theme_button = QPushButton("")
        self.theme_button.setObjectName("navfoot")
        self.theme_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.theme_button.clicked.connect(lambda *_: self.toggle_theme())
        side.addWidget(self.theme_button)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(sidebar)
        layout.addWidget(self.stack, 1)

        # --- keyboard ---
        for key, _, keys in NAV:
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.activated.connect(lambda k=key: self.go(k))
        for keys, action in (("F9", self.go_customers), ("F10", lambda: self.go("admin")),
                             ("F11", lambda: self.go("bills")), ("Ctrl+T", self.toggle_theme)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.activated.connect(action)

        self._update_theme_button()
        self.go("sale")

    # ------------------------------------------------------------------
    def _set_checked(self, key):
        for name, button in self.nav_buttons.items():
            button.setChecked(name == key)

    def refresh_brand(self):
        self.brand.setText(settings.get("shop_name").strip() or "CattleFlow")

    def go(self, key):
        """Show one screen. Reports and Admin ask for the admin PIN first."""
        if key in PROTECTED and not pin_dialog.require_admin(self):
            self._set_checked(self.current)
            return
        page = self.pages[key]
        self.stack.setCurrentWidget(page)
        self.current = key
        self._set_checked(key)
        self.refresh_brand()
        if hasattr(page, "on_show"):
            page.on_show()
        if hasattr(page, "focus_first"):
            page.focus_first()

    def go_customers(self):
        """F9: open Customers, on the customer picked in New Sale if there is one."""
        name = self.sale.known_customer_name()
        self.go("customers")
        if name:
            self.pages["customers"].open_customer(name)

    # ------------------------------------------------------------------
    def _update_theme_button(self):
        self.theme_button.setText("Switch to dark mode" if self.theme == "light" else "Switch to light mode")

    def toggle_theme(self):
        self.theme = "dark" if self.theme == "light" else "light"
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(theme.build_style(self.theme))
        try:
            settings.set_many({"theme": self.theme})
        except Exception:
            pass  # the look still changes for now, it just will not be remembered
        self._update_theme_button()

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


def run(title="CattleFlow", backup_on_close=True, print_to_pdf=False):
    app = QApplication.instance() or QApplication(sys.argv)
    name = settings.get("theme", "light")
    app.setStyleSheet(theme.build_style(name if name in theme.PALETTES else "light"))
    window = MainWindow(title, backup_on_close, print_to_pdf)
    window.showMaximized()
    sys.exit(app.exec())
