"""Exchange rates from the European Central Bank (ECB).

The ECB publishes euro reference rates for about 30 currencies every working
day around 16:00 CET. Anyone may reuse them free of charge if the source is
quoted ("Source: ECB statistics"). Cross rates, such as DKK to USD, are worked
out through the euro. Yahoo Finance is asked only when the ECB can't be reached
or doesn't publish a currency.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

import pandas as pd
import requests

from .. import health
from ..cache import DiskCache

ECB_URL = ("https://data-api.ecb.europa.eu/service/data/EXR/D..EUR.SP00.A"
           "?lastNObservations=1&detail=dataonly&format=csvdata")
CACHE_KEY = "ecb:reference-rates"
MAX_AGE = 12 * 3600
# Rates older than this (relative to the newest one) belong to currencies the
# ECB no longer publishes, e.g. the rouble since 2022. They're ignored.
STALE_DAYS = 10
PENCE = {"GBp", "GBX"}


@dataclass(frozen=True)
class FxRate:
    rate: float  # units of `quote` that one unit of `base` buys
    source: str  # "ECB" or "Yahoo Finance"
    as_of: str | None = None  # date of the rate, e.g. "2026-11-30"

    def describe(self) -> str:
        if self.source == "ECB":
            day = pd.Timestamp(self.as_of).strftime("%d %b %Y") if self.as_of else "the latest day"
            return f"the ECB reference rate of {day} (Source: ECB statistics)"
        return "Yahoo Finance's latest rate"


def parse_ecb_csv(text: str) -> dict:
    """{"date": newest date, "rates": {"USD": 1.05, ...}} as units per one euro."""
    latest: dict[str, tuple[str, float]] = {}
    for row in csv.DictReader(io.StringIO(text)):
        cur = (row.get("CURRENCY") or "").strip()
        if not cur and row.get("KEY"):  # e.g. EXR.D.USD.EUR.SP00.A
            parts = row["KEY"].split(".")
            cur = parts[2] if len(parts) > 2 else ""
        day = (row.get("TIME_PERIOD") or "").strip()
        try:
            value = float(row.get("OBS_VALUE") or "nan")
        except ValueError:
            continue
        if not cur or not day or not value == value or value <= 0:  # value == value is False for NaN
            continue
        if cur not in latest or day > latest[cur][0]:
            latest[cur] = (day, value)
    if not latest:
        raise ValueError("no exchange rates in the ECB response")
    newest = max(day for day, _ in latest.values())
    cutoff = (pd.Timestamp(newest) - pd.Timedelta(days=STALE_DAYS)).strftime("%Y-%m-%d")
    return {"date": newest, "rates": {c: v for c, (day, v) in latest.items() if day >= cutoff}}


def ecb_table(cache: DiskCache, getter=None) -> dict | None:
    """Today's ECB table, from the cache when fresh; an older copy if the ECB can't be reached."""
    hit = cache.get(CACHE_KEY, MAX_AGE)
    if hit is not None:
        return hit
    get = getter or requests.get
    try:
        resp = get(ECB_URL, timeout=30, headers={"Accept": "text/csv",
                                                "User-Agent": "Value Lens (personal, educational use)"})
    except requests.RequestException as exc:
        health.record("ecb", health.OFFLINE, exc.__class__.__name__)
        return cache.get(CACHE_KEY, 30 * 24 * 3600)
    if resp.status_code != 200:
        health.record_http("ecb", resp.status_code)
        return cache.get(CACHE_KEY, 30 * 24 * 3600)
    try:
        table = parse_ecb_csv(resp.text)
    except Exception:
        health.record("ecb", health.FORMAT, "unexpected CSV layout")
        return cache.get(CACHE_KEY, 30 * 24 * 3600)
    health.record("ecb", health.OK)
    cache.set(CACHE_KEY, table)
    return table


def _cross(table: dict, base: str, quote: str) -> float | None:
    per_eur = {**table.get("rates", {}), "EUR": 1.0}
    if base not in per_eur or quote not in per_eur:
        return None
    return per_eur[quote] / per_eur[base]


def _yahoo_rate(base: str, quote: str, cache: DiskCache) -> float | None:
    key = f"fx:{base}{quote}"
    hit = cache.get(key, 24 * 3600)
    if hit is None:
        try:
            import yfinance as yf

            h = yf.Ticker(f"{base}{quote}=X").history(period="10d")
            closes = h["Close"].dropna() if h is not None and not h.empty else []
            hit = {"rate": float(closes.iloc[-1]) if len(closes) else None}
        except Exception:
            return None  # not cached: try again next time
        cache.set(key, hit)
    return hit.get("rate")


def get_rate(base: str, quote: str, cache: DiskCache, getter=None, allow_yahoo: bool = True) -> FxRate | None:
    """How many units of `quote` one unit of `base` buys, or None if no source has it.

    allow_yahoo=False (strict-terms mode) uses the ECB only.
    """
    if not base or not quote:
        return None
    scale = (0.01 if base in PENCE else 1.0) * (100.0 if quote in PENCE else 1.0)
    b = "GBP" if base in PENCE else base.upper()
    q = "GBP" if quote in PENCE else quote.upper()
    if b == q:
        return FxRate(scale, "same currency")
    table = ecb_table(cache, getter)
    if table:
        rate = _cross(table, b, q)
        if rate:
            return FxRate(rate * scale, "ECB", table.get("date"))
    if not allow_yahoo:
        return None
    rate = _yahoo_rate(b, q, cache)
    return FxRate(rate * scale, "Yahoo Finance") if rate else None
