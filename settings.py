# Small settings kept inside shop.db (so backups include them),
# for things like the shop name and phone number printed on receipts.
import db


def _ready(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.commit()


def get(key, default=""):
    """Read one setting. Returns default if it was never saved."""
    conn = db.connect()
    try:
        _ready(conn)
        row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default
    finally:
        conn.close()


def set_many(values):
    """Save several settings at once, e.g. {'shop_name': 'ABC Feeds'}."""
    conn = db.connect()
    try:
        _ready(conn)
        for key, value in values.items():
            conn.execute(
                "INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?)",
                (key, str(value).strip()),
            )
        conn.commit()
    finally:
        conn.close()
