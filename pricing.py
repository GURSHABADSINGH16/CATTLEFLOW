"""How products are priced.

Every product is priced either PER BAG or PER 100 KG:
  per bag:     amount = bags x rate
  per 100 kg:  amount = total kg x rate / 100   (the weight is typed on each bill line)

Rates are whole paise. Weights are whole grams (so 49.5 kg is 49500 g).
The amount of a per-100-kg line is rounded to the nearest paisa.
"""
import json
from decimal import Decimal, InvalidOperation

from cash_ops import _run
from money import format_rupees

BAG = "bag"
PER_100KG = "100kg"
BASES = (BAG, PER_100KG)
BASIS_WORDS = {BAG: "per bag", PER_100KG: "per 100 kg"}


def check_basis(basis):
    if basis not in BASES:
        raise ValueError("Pricing must be per bag or per 100 kg.")
    return basis


def line_total(basis, quantity, rate, weight_g=None):
    """The amount (paise) for one bill line."""
    check_basis(basis)
    if basis == BAG:
        return quantity * rate
    if isinstance(weight_g, bool) or not isinstance(weight_g, int) or weight_g <= 0:
        raise ValueError("The weight is needed for a product priced per 100 kg.")
    return (weight_g * rate + 50000) // 100000  # grams x paise per 100 kg / 100,000, rounded


def parse_kg(text):
    """'49.5' -> 49500 grams. None if empty, zero, negative or more than 3 decimals."""
    text = (text or "").strip().replace(",", "")
    if text == "":
        return None
    try:
        kg = Decimal(text)
    except InvalidOperation:
        return None
    if not kg.is_finite() or kg <= 0:
        return None
    grams = kg * 1000
    if grams != grams.to_integral_value():
        return None
    return int(grams)


def kg_text(grams):
    """49500 -> '49.5', 50000 -> '50'."""
    text = format(Decimal(grams) / 1000, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def rate_text(basis, rate):
    """'₹1,000 per bag' or '₹2,000 per 100 kg'."""
    return format_rupees(rate) + " " + BASIS_WORDS.get(basis, "")


def _clean_rate(rate):
    if rate is None:
        return None
    if isinstance(rate, bool) or not isinstance(rate, int) or rate <= 0:
        raise ValueError("The rate must be above zero.")
    return rate


def add_product(name, rate=None, basis=BAG, user_id=None):
    """Add a new product with its pricing basis (and optionally its first rate)."""
    name = (name or "").strip()
    if name == "":
        raise ValueError("Product name cannot be empty.")
    check_basis(basis)
    rate = _clean_rate(rate)

    def work(conn):
        if conn.execute("SELECT id FROM products WHERE lower(name) = lower(?)", (name,)).fetchone():
            raise ValueError("A product with this name already exists.")
        cur = conn.execute(
            "INSERT INTO products (name, default_rate, rate_basis) VALUES (?, ?, ?)", (name, rate, basis)
        )
        if rate is not None:
            conn.execute(
                "INSERT INTO rate_history (product_id, old_rate, new_rate, changed_by) VALUES (?, NULL, ?, ?)",
                (cur.lastrowid, rate, user_id),
            )
        return cur.lastrowid

    return _run(work)


def set_basis(product_id, basis, new_rate, user_id=None):
    """Change how a product is priced (per bag <-> per 100 kg). A new rate is required.

    Customer special rates for this product were in the old unit, so they are removed.
    Bills already made are never changed. Returns how many special rates were removed.
    """
    check_basis(basis)
    new_rate = _clean_rate(new_rate)
    if new_rate is None:
        raise ValueError("Type the new rate so it matches the new pricing.")

    def work(conn):
        row = conn.execute(
            "SELECT default_rate, rate_basis FROM products WHERE id = ?", (product_id,)
        ).fetchone()
        if row is None:
            raise ValueError("Product not found.")
        old_rate, old_basis = row
        conn.execute(
            "UPDATE products SET rate_basis = ?, default_rate = ? WHERE id = ?", (basis, new_rate, product_id)
        )
        removed = conn.execute("DELETE FROM customer_rates WHERE product_id = ?", (product_id,)).rowcount
        conn.execute(
            "INSERT INTO rate_history (product_id, old_rate, new_rate, changed_by) VALUES (?, ?, ?, ?)",
            (product_id, old_rate, new_rate, user_id),
        )
        conn.execute(
            """
            INSERT INTO audit_log (user_id, table_name, row_id, action, old_values, new_values, reason)
            VALUES (?, 'products', ?, 'edit', ?, ?, 'pricing basis changed')
            """,
            (
                user_id, product_id,
                json.dumps({"basis": old_basis, "rate": old_rate}),
                json.dumps({"basis": basis, "rate": new_rate, "special_rates_removed": removed}),
            ),
        )
        return removed

    return _run(work)
