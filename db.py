# Opens shop.db for the billing app.
import sqlite3
from pathlib import Path

# Always use the database file that sits next to this script.
DB_PATH = Path(__file__).parent / "shop.db"


def connect():
    """Connect to shop.db and return the connection."""
    conn = sqlite3.connect(DB_PATH)

    # SQLite turns foreign keys off unless we ask for them on this connection.
    conn.execute("PRAGMA foreign_keys = ON")

    # WAL lets a read happen while a write is still finishing.
    conn.execute("PRAGMA journal_mode = WAL")

    return conn
