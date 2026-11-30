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
