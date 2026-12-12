"""Keeps an older database up to date with the current program.

Safe to run any number of times: it only adds what is missing and never
changes or removes any data you have already entered.
"""

# (table, new column, definition). Existing rows get the default value.
WANTED = [
    ("products", "rate_basis", "TEXT NOT NULL DEFAULT 'bag'"),      # 'bag' or '100kg'
    ("sale_items", "rate_basis", "TEXT NOT NULL DEFAULT 'bag'"),    # how this line was priced
    ("sale_items", "weight_g", "INTEGER"),                          # total grams, for per-100-kg lines
]


def _columns(conn, table):
    return {row[1] for row in conn.execute("PRAGMA table_info(" + table + ")")}


def ensure_schema(conn):
    """Add any missing columns. Returns a list of what was added."""
    added = []
    for table, column, definition in WANTED:
        existing = _columns(conn, table)
        if existing and column not in existing:  # (an empty set means the table does not exist)
            conn.execute("ALTER TABLE " + table + " ADD COLUMN " + column + " " + definition)
            added.append(table + "." + column)
    conn.commit()
    return added
