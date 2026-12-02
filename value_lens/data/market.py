"""Prices, dividends and splits from Yahoo Finance via the yfinance library.

yfinance is an unofficial client. Yahoo's data is for personal use only, so
this app downloads it on each user's own machine and never ships it in the repo.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .. import config, health
from ..cache import DiskCache
from .models import DataError


@dataclass
class MarketData:
    prices: pd.Series
    dividends: pd.Series
    splits: pd.Series
    name: str | None
    currency: str | None
    financial_currency: str | None = None  # currency of the company's accounts
    statements: dict | None = None  # Yahoo annual statements, for non-US companies


def record_yahoo_error(exc: Exception) -> None:
    """Note a failed Yahoo request in the data-source health log."""
    name, text = exc.__class__.__name__, str(exc)
    if "RateLimit" in name or "Too Many Requests" in text or "429" in text:
        health.record("yahoo", health.THROTTLED, "HTTP 429")
    elif any(s in text for s in ("401", "403", "Unauthorized", "Forbidden", "Invalid Crumb")):
        health.record("yahoo", health.REFUSED, "HTTP 401/403")
    elif any(s in name for s in ("Connection", "Timeout", "Resolve")):
        health.record("yahoo", health.OFFLINE, name)


def _series_to_json(s: pd.Series) -> dict[str, float]:
    return {d.strftime("%Y-%m-%d"): float(v) for d, v in s.items()}


def _series_from_json(d: dict[str, float]) -> pd.Series:
    if not d:
        return pd.Series(dtype="float64")
    s = pd.Series(d, dtype="float64")
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


def fetch_market(ticker: str, cache: DiskCache, statements: bool = False) -> MarketData:
    key = f"yahoo:{ticker}" + (":with-statements" if statements else "")
    cached = cache.get(key, config.MARKET_MAX_AGE)
    if cached is None:
        cached = _download(ticker, statements)
        cache.set(key, cached)
    return MarketData(
        prices=_series_from_json(cached["prices"]),
        dividends=_series_from_json(cached["dividends"]),
        splits=_series_from_json(cached["splits"]),
        name=cached.get("name"),
        currency=cached.get("currency"),
        financial_currency=cached.get("financial_currency"),
        statements=cached.get("statements"),
    )


def _statements_to_json(t) -> dict:
    out = {}
    for name in ("income_stmt", "balance_sheet", "cashflow"):
        try:
            df = getattr(t, name)
        except Exception as exc:  # rate limits and layout changes: note them, carry on with the rest
            record_yahoo_error(exc)
            continue
        if df is None or df.empty:
            continue
        out[name] = {
            pd.Timestamp(col).strftime("%Y-%m-%d"): {
                str(row): (None if pd.isna(v) else float(v)) for row, v in df[col].items()
            }
            for col in df.columns
        }
    return out


def _download(ticker: str, statements: bool = False) -> dict:
    try:
        import yfinance as yf
    except ImportError as exc:  # pragma: no cover
        raise DataError("yfinance isn't installed. Run: pip install -r requirements.txt") from exc

    t = yf.Ticker(ticker)
    try:
        hist = t.history(period="max", auto_adjust=False, actions=True)
    except Exception as exc:  # yfinance raises many different errors
        record_yahoo_error(exc)
        raise DataError(f"Couldn't download prices from Yahoo Finance ({exc.__class__.__name__}).") from exc
    if hist is None or hist.empty:
        raise DataError(f"Yahoo Finance returned no price history for {ticker}.")
    health.record("yahoo", health.OK)

    idx = hist.index
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    hist.index = idx.normalize()

    # "Close" is adjusted for splits but not for dividends: the price you'd
    # compare with split-adjusted EPS.
    prices = hist["Close"].dropna()
    dividends = hist["Dividends"] if "Dividends" in hist else pd.Series(dtype="float64")
    splits = hist["Stock Splits"] if "Stock Splits" in hist else pd.Series(dtype="float64")

    name = currency = financial_currency = None
    try:
        info = t.get_info()
        name = info.get("longName") or info.get("shortName")
        currency = info.get("currency")
        financial_currency = info.get("financialCurrency")
    except Exception:
        pass  # name and currency are nice-to-have

    return {
        "prices": _series_to_json(prices),
        "dividends": _series_to_json(dividends[dividends > 0]),
        "splits": _series_to_json(splits[splits > 0]),
        "name": name,
        "currency": currency,
        "financial_currency": financial_currency,
        "statements": _statements_to_json(t) if statements else None,
    }
