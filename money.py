# Helpers for money. The database stores paise (whole numbers);
# the screen shows and accepts rupees.
from decimal import Decimal, InvalidOperation


def parse_rupees(text):
    """Turn what the operator typed ('3450' or '3450.50') into paise.

    Returns None if it is empty or not a valid amount.
    """
    text = (text or "").strip().replace(",", "")
    if text == "":
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    if not value.is_finite() or value < 0:
        return None
    paise = value * 100
    if paise != paise.to_integral_value():  # more than 2 decimal places
        return None
    return int(paise)


def plain_rupees(paise):
    """Paise to plain text for a typing box: 345000 -> '3450', 345050 -> '3450.50'."""
    if paise % 100 == 0:
        return str(paise // 100)
    return str(paise // 100) + "." + format(paise % 100, "02d")


def _indian_grouping(number):
    """1234567 -> '12,34,567' (lakh and crore style)."""
    digits = str(number)
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts + [tail])


def format_rupees(paise):
    """Paise to display text: 2570000 -> '₹25,700'. Shows paise only if there are any."""
    sign = "-" if paise < 0 else ""
    paise = abs(paise)
    rupees, rest = divmod(paise, 100)
    text = sign + "₹" + _indian_grouping(rupees)
    if rest:
        text += "." + format(rest, "02d")
    return text
