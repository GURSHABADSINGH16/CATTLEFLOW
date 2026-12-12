# Small database lookups used by the screens (reading), plus adding a customer.
import db


def _query(sql, params=()):
    """Run one SELECT and return all rows."""
    conn = db.connect()
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def list_customers():
    """All active customers as (id, name), sorted by name."""
    rows = _query("SELECT id, name FROM customers WHERE is_active = 1 ORDER BY name")
    return [(row[0], row[1]) for row in rows]


def list_products():
    """All active products as (id, name, default_rate_or_None, rate_basis).

    rate_basis is 'bag' (rate per bag) or '100kg' (rate per 100 kg).
    """
    rows = _query(
        "SELECT id, name, default_rate, rate_basis FROM products WHERE is_active = 1 ORDER BY name"
    )
    return [(row[0], row[1], row[2], row[3]) for row in rows]


def last_bag_grams(product_id):
    """The weight per bag (grams) on the last per-100-kg bill line for this product, or None."""
    rows = _query(
        "SELECT weight_g, quantity FROM sale_items "
        "WHERE product_id = ? AND rate_basis = '100kg' AND weight_g IS NOT NULL ORDER BY id DESC LIMIT 1",
        (product_id,),
    )
    if not rows or not rows[0][1]:
        return None
    return round(rows[0][0] / rows[0][1])


def rate_for(customer_id, product_id):
    """The rate (paise per bag) to offer: this customer's own rate, else the default.

    Returns None if no rate has been set yet.
    """
    special = _query(
        "SELECT rate FROM customer_rates WHERE customer_id = ? AND product_id = ?",
        (customer_id, product_id),
    )
    if special:
        return special[0][0]
    default = _query("SELECT default_rate FROM products WHERE id = ?", (product_id,))
    return default[0][0] if default else None


def stock_for(product_id):
    """Bags currently in stock for one product."""
    rows = _query("SELECT gattas_in_stock FROM v_stock WHERE product_id = ?", (product_id,))
    return rows[0][0] if rows else 0


def add_customer(name, phone=None):
    """Add a new customer and return the new id. Names must be unique (any capitals)."""
    name = (name or "").strip()
    if name == "":
        raise ValueError("Customer name cannot be empty.")
    conn = db.connect()
    try:
        same = conn.execute(
            "SELECT id FROM customers WHERE lower(name) = lower(?)", (name,)
        ).fetchone()
        if same is not None:
            raise ValueError("A customer with this name already exists.")
        cur = conn.execute(
            "INSERT INTO customers (name, phone) VALUES (?, ?)", (name, phone)
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def balance_for(customer_id):
    """What this customer owes in total (paise). 0 if nothing is pending."""
    rows = _query(
        "SELECT outstanding FROM v_customer_balance WHERE customer_id = ?", (customer_id,)
    )
    return rows[0][0] if rows else 0
