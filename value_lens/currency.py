"""Showing amounts in the company's own currency: $, €, £, or the code (DKK 12.30)."""

from __future__ import annotations

import math

SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥"}


def symbol(cur: str | None) -> str:
    cur = cur or "USD"
    return SYMBOLS.get(cur, f"{cur} ")


def money(x: float | None, cur: str | None = "USD") -> str:
    """Large amounts: $1.23 B, €450 M, DKK 309.06 B."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    sign, x, s = ("-" if x < 0 else ""), abs(x), symbol(cur)
    if x >= 1e12:
        return f"{sign}{s}{x / 1e12:.2f} T"
    if x >= 1e9:
        return f"{sign}{s}{x / 1e9:.2f} B"
    if x >= 1e6:
        return f"{sign}{s}{x / 1e6:.0f} M"
    return f"{sign}{s}{x:,.2f}"


def amount(x: float | None, cur: str | None = "USD") -> str:
    """A price or per-share figure: $57.80, €4.10, DKK 400.00."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    sign = "-" if x < 0 else ""
    return f"{sign}{symbol(cur)}{abs(x):,.2f}"


def _indian_groups(n: int) -> str:
    """1234567 -> '12,34,567' (Indian digit grouping: thousands, then lakhs and crores in pairs)."""
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    return ",".join(([head] if head else []) + parts + [tail])


def inr(x: float | None) -> str:
    """Rupees in full, Indian style: ₹12,34,567."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    return f"{'-' if x < 0 else ''}₹{_indian_groups(round(abs(x)))}"


def inr_short(x: float | None) -> str:
    """Rupees in lakh or crore: ₹12.3 lakh, ₹1.24 crore, ₹950."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    sign, a = ("-" if x < 0 else ""), abs(x)
    for size, word in ((1e7, "crore"), (1e5, "lakh")):
        if a >= size:
            v = a / size
            digits = 0 if v >= 100 else (1 if v >= 10 else 2)
            text = f"{v:,.{digits}f}".rstrip("0").rstrip(".") if digits else f"{v:,.0f}"
            return f"{sign}₹{text} {word}"
    return f"{sign}₹{_indian_groups(round(a))}"
