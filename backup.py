"""Backs up shop.db. Run it by hand with:   py backup.py

It uses SQLite's own backup method, which is safe even while the app has the
database open. Each backup is a dated copy, checked for damage after it is made.
Old backups are removed so only the newest ones are kept.

Folders are set in Admin > Shop (the list below is only used until you do that).
Keep at least one backup on a different drive (a USB stick or external disk)
and never inside OneDrive.
"""
import os
import sqlite3
from datetime import datetime

import db
import settings

# Where backups go. A folder that does not exist is created. A drive that is
# not plugged in is skipped with a warning, and the other folders still work.
BACKUP_FOLDERS = [
    r"C:\ShopBackups",
    # r"E:\ShopBackups",   # <- remove the # and set this to your USB drive letter
]

KEEP_NEWEST = 60  # how many backups to keep in each folder


def configured_folders():
    """Backup folders chosen in Admin > Shop (separated by ;), else the list above."""
    text = settings.get("backup_folders").strip()
    folders = [part.strip() for part in text.split(";") if part.strip()]
    return folders or list(BACKUP_FOLDERS)

PREFIX = "shop_"


def backup_database(folders=None, keep=KEEP_NEWEST):
    """Make one dated backup in every folder. Returns a list of results.

    Each result is (folder, path or None, message).
    """
    folders = configured_folders() if folders is None else folders
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    results = []

    for folder in folders:
        try:
            os.makedirs(folder, exist_ok=True)
        except (OSError, ValueError) as error:
            results.append((folder, None, "Could not use this folder: " + str(error)))
            continue

        path = os.path.join(folder, PREFIX + stamp + ".db")
        source = db.connect()
        target = sqlite3.connect(path)
        try:
            source.backup(target)  # safe copy, even while the app is running
            ok = target.execute("PRAGMA integrity_check").fetchone()[0]
        except sqlite3.Error as error:
            target.close()
            source.close()
            _remove(path)
            results.append((folder, None, "Backup failed: " + str(error)))
            continue
        target.close()
        source.close()

        if ok != "ok":
            _remove(path)
            results.append((folder, None, "Backup was damaged, so it was deleted."))
            continue

        removed = _prune(folder, keep)
        note = "Backup saved."
        if removed:
            note += " Removed " + str(removed) + " old backup(s)."
        results.append((folder, path, note))

    return results


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _prune(folder, keep):
    """Delete the oldest backups so only the newest 'keep' remain."""
    names = sorted(
        n for n in os.listdir(folder)
        if n.startswith(PREFIX) and n.endswith(".db")
    )
    extra = names[:-keep] if keep > 0 else []
    for name in extra:
        _remove(os.path.join(folder, name))
    return len(extra)


if __name__ == "__main__":
    outcomes = backup_database()
    for folder, path, message in outcomes:
        print(folder, "->", message)
    if not any(path for _, path, _ in outcomes):
        print("WARNING: no backup was saved!")
