"""CattleFlow: the program's starting point (used by CattleFlow.exe and by run_shop.py).

Your shop data lives in its own folder, separate from the program:

    C:\\ShopData\\shop.db        <- the real database
    C:\\ShopData\\error_log.txt  <- written only if something goes wrong

So rebuilding or replacing the program never touches your data.
(To keep the data somewhere else, set the environment variable CATTLEFLOW_DATA.)
"""
import faulthandler
import os
import sqlite3
import sys
import traceback

import migrate

FROZEN = getattr(sys, "frozen", False)  # True inside CattleFlow.exe
DATA_DIR = os.environ.get("CATTLEFLOW_DATA") or r"C:\ShopData"
DB_PATH = os.path.join(DATA_DIR, "shop.db")
PROGRAM_DIR = os.path.dirname(os.path.abspath(__file__))


def resource_path(name):
    """Where a file bundled with the program (like schema.sql) can be found."""
    base = getattr(sys, "_MEIPASS", PROGRAM_DIR)
    return os.path.join(base, name)


def connect():
    """Open the real database with the same safety settings the program always uses."""
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def prepare_database():
    """Make sure C:\\ShopData\\shop.db exists. Returns how it was obtained.

    - already there: nothing is changed.
    - an older shop.db next to the program files (before this packaged version):
      it is copied over, so nothing you already entered is lost.
    - otherwise: a fresh empty database is built from schema.sql.
    """
    os.makedirs(DATA_DIR, exist_ok=True)
    if os.path.exists(DB_PATH):
        return "existing"

    building = DB_PATH + ".building"
    if os.path.exists(building):
        os.remove(building)

    legacy = os.path.join(PROGRAM_DIR, "shop.db")
    how = "new"
    target = sqlite3.connect(building)
    try:
        if not FROZEN and os.path.exists(legacy):
            source = sqlite3.connect(legacy)
            try:
                source.backup(target)  # a safe copy
            finally:
                source.close()
            how = "copied"
        else:
            with open(resource_path("schema.sql"), encoding="utf-8") as schema:
                target.executescript(schema.read())
        target.commit()
    finally:
        target.close()
    os.replace(building, DB_PATH)
    return how


def _migrate():
    """Bring an older database up to date (adds new columns only, never changes your data)."""
    conn = sqlite3.connect(DB_PATH)
    try:
        migrate.ensure_schema(conn)
    finally:
        conn.close()


def _start_log():
    """Send error messages to a file (the program has no black console window)."""
    log = open(os.path.join(DATA_DIR, "error_log.txt"), "a", encoding="utf-8", buffering=1)
    sys.stderr = log
    sys.stdout = log
    faulthandler.enable(file=log)

    def hook(kind, value, trace):
        traceback.print_exception(kind, value, trace, file=log)

    sys.excepthook = hook
    return log


def _tell_user(text):
    """Show a plain message box, even if the main screen could not start."""
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, text, "CattleFlow", 0x10)
    except Exception:
        print(text)


def main():
    try:
        prepare_database()
        _migrate()
        _start_log()
        import db

        db.connect = connect  # every part of the program now uses C:\ShopData\shop.db
        import main_window

        main_window.run("CattleFlow")
    except SystemExit:
        raise
    except Exception:
        text = traceback.format_exc()
        try:
            with open(os.path.join(DATA_DIR, "error_log.txt"), "a", encoding="utf-8") as log:
                log.write(text)
        except Exception:
            pass
        _tell_user("CattleFlow could not start.\n\nDetails were saved in " + DATA_DIR + "\\error_log.txt\n\n" + text[-600:])
        sys.exit(1)


if __name__ == "__main__":
    main()
