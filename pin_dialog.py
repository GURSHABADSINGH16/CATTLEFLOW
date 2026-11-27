# The PIN prompts. The PIN logic itself lives in security.py.
from PySide6.QtWidgets import QInputDialog, QLineEdit, QMessageBox

import security


def _ask(parent, title, label):
    """Ask for a PIN with the typing hidden. Returns (text, pressed_OK)."""
    return QInputDialog.getText(parent, title, label, QLineEdit.EchoMode.Password)


def _choose_new_pin(parent, title, intro):
    """Ask for a new PIN twice. True if a new PIN was saved."""
    first, ok = _ask(parent, title, intro + "\nChoose a PIN (at least 4 characters):")
    if not ok:
        return False
    second, ok = _ask(parent, title, "Type the same PIN again:")
    if not ok:
        return False
    if first != second:
        QMessageBox.warning(parent, "PIN not saved", "The two PINs were not the same. Try again.")
        return False
    try:
        security.set_pin(first)
    except ValueError as error:
        QMessageBox.warning(parent, "PIN not saved", str(error))
        return False
    return True


def require_admin(parent):
    """True if the admin PIN was entered now, or in the last 10 minutes.

    The very first time, there is no PIN yet, so it asks you to choose one.
    """
    if security.is_unlocked():
        return True
    if not security.has_pin():
        if _choose_new_pin(parent, "Create admin PIN", "No admin PIN is set yet."):
            security.unlock()
            return True
        return False
    for _ in range(3):
        pin, ok = _ask(parent, "Admin PIN", "Enter the admin PIN:")
        if not ok:
            return False
        if security.check_pin(pin):
            security.unlock()
            return True
        QMessageBox.warning(parent, "Wrong PIN", "That PIN is not correct.")
    return False


def change_pin(parent):
    """Change the admin PIN (asks for the current one first). True if changed."""
    if not require_admin(parent):
        return False
    if _choose_new_pin(parent, "Change admin PIN", "Choose a new PIN."):
        QMessageBox.information(parent, "PIN changed", "The admin PIN has been changed.")
        return True
    return False
