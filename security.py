"""The admin PIN. The PIN itself is never stored, only a salted hash of it.

This keeps ordinary use of the computer away from Admin and from cancelling
bills. It is not protection against someone who knows how to open shop.db
directly, so keep the shop computer itself private too.

If the PIN is ever forgotten: in DB Browser open shop.db, open the "users" table,
clear the pin_hash cell of the Admin row, save, and a new PIN can be chosen.
"""
import hashlib
import hmac
import os
import time

import db

UNLOCK_SECONDS = 600  # after a correct PIN, no need to type it again for 10 minutes
_PREFIX = "pbkdf2$"
_unlocked_until = 0.0


def _admin_row(conn):
    """The admin user's (id, pin_hash). Creates the Admin user the first time."""
    row = conn.execute(
        "SELECT id, pin_hash FROM users WHERE role = 'admin' AND is_active = 1 ORDER BY id LIMIT 1"
    ).fetchone()
    if row is None:
        cur = conn.execute("INSERT INTO users (name, role, pin_hash) VALUES ('Admin', 'admin', '')")
        conn.commit()
        return cur.lastrowid, ""
    return row[0], row[1]


def admin_user_id():
    """The admin user's id (used to record who cancelled a bill)."""
    conn = db.connect()
    try:
        return _admin_row(conn)[0]
    finally:
        conn.close()


def has_pin():
    conn = db.connect()
    try:
        return _admin_row(conn)[1].startswith(_PREFIX)
    finally:
        conn.close()


def _digest(pin, salt):
    return hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, 200000)


def set_pin(pin):
    """Choose (or change) the admin PIN. At least 4 characters."""
    pin = str(pin)
    if len(pin) < 4:
        raise ValueError("The PIN must be at least 4 characters.")
    salt = os.urandom(16)
    stored = _PREFIX + salt.hex() + "$" + _digest(pin, salt).hex()
    conn = db.connect()
    try:
        admin_id = _admin_row(conn)[0]
        conn.execute("UPDATE users SET pin_hash = ? WHERE id = ?", (stored, admin_id))
        conn.commit()
    finally:
        conn.close()


def check_pin(pin):
    """True if this is the right PIN."""
    conn = db.connect()
    try:
        stored = _admin_row(conn)[1]
    finally:
        conn.close()
    if not stored.startswith(_PREFIX):
        return False
    try:
        _, salt_hex, digest_hex = stored.split("$")
        salt = bytes.fromhex(salt_hex)
        wanted = bytes.fromhex(digest_hex)
    except ValueError:
        return False
    return hmac.compare_digest(_digest(str(pin), salt), wanted)


def unlock():
    global _unlocked_until
    _unlocked_until = time.time() + UNLOCK_SECONDS


def lock():
    global _unlocked_until
    _unlocked_until = 0.0


def is_unlocked():
    return time.time() < _unlocked_until
