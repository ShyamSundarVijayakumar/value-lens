"""Prices from official APIs, for strict-terms mode: Tiingo (US) and Alpha Vantage (Europe).

Each needs your own free key in .env (TIINGO_API_KEY, ALPHAVANTAGE_API_KEY). In
this mode Value Lens never contacts Yahoo Finance.

- Tiingo: daily prices since listing, with dividends and splits, for US stocks
  and ADRs. Free plan: 50 requests an hour, 1,000 a day, 500 tickers a month,
  1 GB a month. Licence: personal, internal use. After the first download only
  new days are fetched, to stay well inside the monthly 1 GB.
- Alpha Vantage: about 20 years of month-end prices with dividends, for
  European exchanges. Free key: 25 requests a day (daily prices beyond the last
  100 days are premium, so European charts use month-end prices). Licence:
  personal, non-commercial use. When the day's requests are used up, the last
  downloaded prices are shown, with a note.

Keys go only to their own service and are never cached or logged.
"""

from __future__ import annotations

import csv
import json
import os
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from fractions import Fraction

import pandas as pd
import requests

from .. import config, health
from ..cache import DiskCache
from .directory import normalize
from .market import MarketData, _series_from_json
from .models import DataError

TIINGO_URL = "https://api.tiingo.com/tiingo/daily/{ticker}/prices"
AV_URL = "https://www.alphavantage.co/query"
AV_DAILY_LIMIT = 25
AV_GAP_S = 12.5  # Alpha Vantage allows 5 requests a minute
AV_PRICES_MAX_AGE = 24 * 3600
AV_SEARCH_MAX_AGE = 90 * 24 * 3600
STALE_OK_S = 60 * 24 * 3600  # how old a saved copy may be when a source can't be asked

# Expected trading currency and Alpha Vantage region names, by the country in the ISIN.
HOME_CURRENCY = {"DK": "DKK", "SE": "SEK", "NO": "NOK", "CH": "CHF", "GB": "GBP", "JE": "GBP", "GG": "GBP",
                 "IM": "GBP", "PL": "PLN", "CZ": "CZK", "HU": "HUF", "IS": "ISK", "RO": "RON"}
REGIONS = {
    "DE": ("XETRA", "FRANKFURT"), "FR": ("PARIS",), "NL": ("AMSTERDAM",), "BE": ("BRUSSELS",), "PT": ("LISBON",),
    "GB": ("UNITED KINGDOM", "LONDON"), "JE": ("UNITED KINGDOM", "LONDON"), "GG": ("UNITED KINGDOM", "LONDON"),
    "IM": ("UNITED KINGDOM", "LONDON"), "IE": ("IRELAND", "DUBLIN"), "DK": ("COPENHAGEN", "DENMARK"),
    "SE": ("STOCKHOLM", "SWEDEN"), "FI": ("HELSINKI", "FINLAND"), "NO": ("OSLO", "NORWAY"),
    "CH": ("SWITZERLAND", "SWISS", "ZURICH"), "IT": ("MILAN", "ITALY"), "ES": ("MADRID", "SPAIN"),
    "AT": ("VIENNA", "AUSTRIA"),
}
LEGAL_FORMS = {"AG", "SE", "SA", "NV", "PLC", "AS", "ASA", "AB", "OYJ", "SPA", "BV", "GMBH", "KGAA", "AKTIENGESELLSCHAFT",
               "AKTIESELSKAB", "AKTIEBOLAG", "PUBL", "HOLDING", "HOLDINGS", "GROUP", "CO", "INC", "LTD", "LIMITED",
               "THE", "DE", "CV", "SCA", "OY", "SAB"}


class QuotaReached(DataError):
    """Alpha Vantage's free requests for today are used up."""


class SymbolNotFound(DataError):
    """Alpha Vantage doesn't list this company on its home exchange, as far as its search shows."""

    def __init__(self, message: str, isin: str):
        super().__init__(message)
        self.isin = isin


def keys() -> tuple[str, str]:
    """(Tiingo key, Alpha Vantage key) from .env; empty when not set."""
    clean = lambda name: os.getenv(name, "").strip().strip('"').strip("'")  # noqa: E731
    return clean("TIINGO_API_KEY"), clean("ALPHAVANTAGE_API_KEY")


# ------------------------------------------------------------------ shared helpers

def later_splits(split: pd.Series) -> pd.Series:
    """For each day, the product of the splits after it: divide a raw price by this."""
    split = split.fillna(1.0).astype(float).where(lambda s: s > 0, 1.0)
    return split[::-1].cumprod()[::-1].shift(-1).fillna(1.0)


def _market_from_raw(raw: dict, currency: str | None, name: str | None = None) -> MarketData:
    """Split-adjusted closes and dividends (like Yahoo's), from raw prices and split factors."""
    close, div, split = (_series_from_json(raw.get(k) or {}) for k in ("close", "div", "split"))
    if close.empty:
        return MarketData(close, div, split, name, currency)
    factors = pd.Series(1.0, index=close.index)
    factors.loc[split.index.intersection(factors.index)] = split
    divisor = later_splits(factors)
    prices = close / divisor
    dividends = (div.reindex(close.index).fillna(0.0) / divisor)
    return MarketData(prices=prices, dividends=dividends[dividends > 0], splits=factors[factors != 1.0],
                      name=name, currency=currency)


# ------------------------------------------------------------------ Tiingo (US)

def parse_tiingo(rows) -> dict:
    """Tiingo's daily rows -> raw closes, cash dividends and split factors by date."""
    if isinstance(rows, dict) and rows.get("detail"):
        raise DataError(str(rows["detail"]))
    if not isinstance(rows, list):
        raise ValueError("Tiingo prices aren't a list")
    close, div, split = {}, {}, {}
    for r in rows:
        day = str(r["date"])[:10]
        close[day] = float(r["close"])
        if float(r.get("divCash") or 0):
            div[day] = float(r["divCash"])
        if float(r.get("splitFactor") or 1) != 1:
            split[day] = float(r["splitFactor"])
    return {"close": close, "div": div, "split": split}


def tiingo_market(ticker: str, cache: DiskCache, key: str, getter=None) -> tuple[MarketData, list[str]]:
    """Daily prices for a US ticker. The first call downloads all history, later calls only new days."""
    ticker = ticker.upper()
    ck = f"tiingo:{ticker}"
    raw = cache.get(ck, config.MARKET_MAX_AGE)
    if raw is not None:
        return _market_from_raw(raw, "USD"), []
    saved = cache.get(ck, STALE_OK_S)
    start = max(saved["close"]) if saved and saved.get("close") else "1970-01-01"
    get = getter or requests.get
    url = TIINGO_URL.format(ticker=requests.utils.quote(ticker.lower()))
    try:
        resp = get(url, params={"startDate": start}, timeout=60,
                   headers={"Authorization": f"Token {key}", "Content-Type": "application/json"})
    except requests.RequestException as exc:
        health.record("tiingo", health.OFFLINE, exc.__class__.__name__)
        return _stale_or_raise(saved, "USD", f"Couldn't reach Tiingo ({exc.__class__.__name__}).")
    if resp.status_code == 401:
        raise DataError("Tiingo didn't accept your API key. Check TIINGO_API_KEY in the .env file.")
    if resp.status_code == 404:
        health.record("tiingo", health.OK)
        raise DataError(f"Tiingo has no prices for {ticker}.")
    if resp.status_code != 200:
        health.record_http("tiingo", resp.status_code)
        if resp.status_code == 429:
            return _stale_or_raise(saved, "USD", "Tiingo's free limit of 50 requests an hour is used up. "
                                                 "Try again within the hour.")
        return _stale_or_raise(saved, "USD", f"Tiingo answered with an error (HTTP {resp.status_code}).")
    try:
        fresh = parse_tiingo(resp.json())
    except DataError:
        raise
    except (ValueError, KeyError, TypeError):
        health.record("tiingo", health.FORMAT, "unexpected price layout")
        return _stale_or_raise(saved, "USD", "Tiingo sent prices in an unexpected format.")
    health.record("tiingo", health.OK)
    raw = {k: {**((saved or {}).get(k) or {}), **fresh[k]} for k in ("close", "div", "split")}
    if not raw["close"]:
        raise DataError(f"Tiingo has no prices for {ticker}.")
    cache.set(ck, raw)
    return _market_from_raw(raw, "USD"), []


def _stale_or_raise(saved: dict | None, currency: str, message: str) -> tuple[MarketData, list[str]]:
    if saved and saved.get("close"):
        last = max(saved["close"])
        return _market_from_raw(saved, currency, saved.get("name")), [
            f"{message} Showing the prices saved earlier, up to {pd.Timestamp(last):%d %b %Y}."]
    raise DataError(message)


# ------------------------------------------------------------------ Alpha Vantage (Europe)

def detect_splits(dates: pd.DatetimeIndex, close: pd.Series, adjusted: pd.Series) -> dict[str, float]:
    """Splits, from jumps in the gap between raw and adjusted month-end prices.

    Dividends move the gap by a few percent a month at most; a split moves it by
    the split ratio (2-for-1 doubles it). Monthly data dates each split to the
    month it happened in.
    """
    ratio = (close / adjusted).replace([float("inf")], float("nan"))
    out = {}
    for i in range(1, len(ratio)):
        a, b = ratio.iloc[i - 1], ratio.iloc[i]
        if not (a > 0 and b > 0):
            continue
        step = a / b
        if step > 1.3 or step < 1 / 1.3:
            nice = float(Fraction(step).limit_denominator(10))
            out[dates[i].strftime("%Y-%m-%d")] = nice if abs(nice - step) / step < 0.1 else round(step, 4)
    return out


def parse_av_monthly(payload: dict) -> dict:
    series = payload.get("Monthly Adjusted Time Series") or payload.get("Monthly Time Series")
    if not isinstance(series, dict) or not series:
        raise ValueError("no monthly series in the Alpha Vantage answer")
    days = sorted(series)
    close = pd.Series([float(series[d]["4. close"]) for d in days], index=pd.to_datetime(days))
    adjusted = pd.Series([float(series[d].get("5. adjusted close") or series[d]["4. close"]) for d in days],
                         index=close.index)
    div = {d: float(series[d].get("7. dividend amount") or 0) for d in days}
    return {
        "close": {d: float(close.iloc[i]) for i, d in enumerate(days)},
        "div": {d: v for d, v in div.items() if v},
        "split": detect_splits(close.index, close, adjusted),
        "adjusted": "Monthly Adjusted Time Series" in payload,
    }


def parse_av_search(payload: dict) -> list[dict]:
    matches = payload["bestMatches"]
    if not isinstance(matches, list):
        raise ValueError("bestMatches isn't a list")
    out = []
    for m in matches:
        out.append({"symbol": str(m.get("1. symbol", "")), "name": str(m.get("2. name", "")),
                    "type": str(m.get("3. type", "")), "region": str(m.get("4. region", "")),
                    "currency": str(m.get("8. currency", "")), "score": float(m.get("9. matchScore") or 0)})
    return [m for m in out if m["symbol"]]


def search_words(name: str) -> str:
    """'NOVO NORDISK A/S' -> 'NOVO NORDISK': the words Alpha Vantage's search matches best."""
    words = [w for w in normalize(name).split() if w not in LEGAL_FORMS and len(w) > 1]
    return " ".join(words[:3])


def pick_listing(matches: list[dict], isin: str, currency: str | None = None) -> dict | None:
    """The company's home listing: shares in the expected currency, on the home exchange if possible."""
    country = isin[:2].upper()
    wanted = (currency or HOME_CURRENCY.get(country, "EUR")).upper()
    accepted = {wanted, "GBX", "GBP"} if wanted in ("GBP", "GBX") else {wanted}
    regions = REGIONS.get(country, ())

    def region_rank(m):
        region = m["region"].upper()
        return next((i for i, r in enumerate(regions) if r in region), len(regions))

    shares = [m for m in matches if m["type"].lower() == "equity" and m["currency"].upper() in accepted]
    if not shares:
        return None
    return sorted(shares, key=lambda m: (region_rank(m), -m["score"], len(m["symbol"])))[0]


def overrides_file():
    return config.DATA_DIR / "alphavantage_symbols.csv"


def read_symbol_overrides() -> dict[str, str]:
    try:
        with open(overrides_file(), newline="", encoding="utf-8-sig") as fh:
            return {r["ISIN"].strip().upper(): r["Symbol"].strip() for r in csv.DictReader(fh)
                    if r.get("ISIN") and r.get("Symbol")}
    except (FileNotFoundError, KeyError):
        return {}


def set_symbol_override(isin: str, symbol: str) -> None:
    rows = read_symbol_overrides()
    if symbol.strip():
        rows[isin.strip().upper()] = symbol.strip().upper()
    else:
        rows.pop(isin.strip().upper(), None)
    p = overrides_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["ISIN", "Symbol"])
        writer.writerows(sorted(rows.items()))


@dataclass
class Usage:
    used: int
    limit: int = AV_DAILY_LIMIT

    @property
    def left(self) -> int:
        return max(self.limit - self.used, 0)


_av_lock = threading.Lock()
_av_last_call = [0.0]


def _usage_path():
    return config.CACHE_DIR / "alphavantage_usage.json"


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def usage_today() -> Usage:
    """Requests counted today (UTC). Alpha Vantage keeps its own count, so this is a close estimate."""
    try:
        data = json.loads(_usage_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Usage(0)
    return Usage(int(data.get("used", 0)) if data.get("day") == _today() else 0)


def _set_usage(used: int) -> None:
    p = _usage_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"day": _today(), "used": used}), encoding="utf-8")


class AlphaVantage:
    def __init__(self, key: str, cache: DiskCache, getter=None, sleep=time.sleep):
        self.key, self.cache = key, cache
        self.get = getter or requests.get
        self.sleep = sleep

    def _query(self, params: dict) -> dict:
        with _av_lock:
            used = usage_today().used
            if used >= AV_DAILY_LIMIT:
                raise QuotaReached("Alpha Vantage's 25 free requests for today are used up.")
            wait = AV_GAP_S - (time.time() - _av_last_call[0])
            if wait > 0:
                self.sleep(wait)
            _av_last_call[0] = time.time()
            _set_usage(used + 1)
        try:
            resp = self.get(AV_URL, params={**params, "apikey": self.key}, timeout=60)
        except requests.RequestException as exc:
            with _av_lock:  # it never reached Alpha Vantage, so it doesn't count
                _set_usage(max(usage_today().used - 1, 0))
            health.record("alphavantage", health.OFFLINE, exc.__class__.__name__)
            raise DataError(f"Couldn't reach Alpha Vantage ({exc.__class__.__name__}).") from exc
        if resp.status_code != 200:
            health.record_http("alphavantage", resp.status_code)
            raise DataError(f"Alpha Vantage answered with an error (HTTP {resp.status_code}).")
        try:
            data = resp.json()
        except ValueError as exc:
            health.record("alphavantage", health.FORMAT, "answer wasn't JSON")
            raise DataError("Alpha Vantage sent something other than data.") from exc
        note = str(data.get("Information") or data.get("Note") or "") if isinstance(data, dict) else ""
        if note:
            low = note.lower()
            if "per day" in low or "daily" in low:
                _set_usage(AV_DAILY_LIMIT)  # their count says we're done for today
                raise QuotaReached("Alpha Vantage's 25 free requests for today are used up.")
            if "minute" in low or "frequency" in low:
                raise DataError("Alpha Vantage asked Value Lens to slow down. Try again in a minute.")
            if "premium" in low:
                raise DataError("This Alpha Vantage data needs a premium plan.")
            raise DataError(f"Alpha Vantage couldn't answer: {note[:160]}")
        if isinstance(data, dict) and data.get("Error Message"):
            text = str(data["Error Message"])
            if "apikey" in text.lower():
                raise DataError("Alpha Vantage didn't accept your API key. Check ALPHAVANTAGE_API_KEY in .env.")
            raise DataError(f"Alpha Vantage couldn't answer: {text[:160]}")
        health.record("alphavantage", health.OK)
        return data

    def search(self, words: str) -> list[dict]:
        ck = f"av:search:{words.upper()}"
        hit = self.cache.get(ck, AV_SEARCH_MAX_AGE)
        if hit is None:
            try:
                hit = parse_av_search(self._query({"function": "SYMBOL_SEARCH", "keywords": words}))
            except (ValueError, KeyError, TypeError) as exc:
                health.record("alphavantage", health.FORMAT, "unexpected search layout")
                raise DataError("Alpha Vantage's search answered in an unexpected format.") from exc
            self.cache.set(ck, hit)
        return hit

    def symbol_for(self, isin: str, name: str, currency: str | None = None) -> str:
        """Your own choice first, then a remembered one, then Alpha Vantage's search."""
        isin = isin.upper()
        own = read_symbol_overrides().get(isin)
        if own:
            return own
        ck = f"av:symbol:{isin}"
        hit = self.cache.get(ck, AV_SEARCH_MAX_AGE)
        if hit:
            return hit["symbol"]
        words = search_words(name)
        best = pick_listing(self.search(words), isin, currency) if words else None
        if not best:
            raise SymbolNotFound(
                f"Alpha Vantage's search didn't find {name or isin} on its home exchange. If you know its "
                "Alpha Vantage symbol (for example SAP.DEX), enter it below.", isin)
        self.cache.set(ck, {"symbol": best["symbol"], "name": best["name"], "currency": best["currency"]})
        return best["symbol"]

    def market(self, symbol: str, currency: str | None) -> tuple[MarketData, list[str]]:
        """About 20 years of month-end prices and dividends. A saved copy is used when today's requests run out."""
        symbol = symbol.upper()
        ck = f"av:monthly:{symbol}"
        raw = self.cache.get(ck, AV_PRICES_MAX_AGE)
        notes: list[str] = []
        if raw is None:
            saved = self.cache.get(ck, STALE_OK_S)
            try:
                raw = parse_av_monthly(self._query({"function": "TIME_SERIES_MONTHLY_ADJUSTED", "symbol": symbol}))
            except QuotaReached as exc:
                if not saved:
                    raise QuotaReached(f"{exc} {symbol} hasn't been downloaded yet, so it will load tomorrow.") from exc
                raw = saved
                notes.append(f"{exc} Showing month-end prices saved earlier, up to "
                             f"{pd.Timestamp(max(saved['close'])):%d %b %Y}.")
            except (ValueError, KeyError, TypeError) as exc:
                health.record("alphavantage", health.FORMAT, "unexpected monthly layout")
                if not saved:
                    raise DataError("Alpha Vantage sent prices in an unexpected format.") from exc
                raw = saved
            else:
                self.cache.set(ck, raw)
        if not raw.get("adjusted"):
            notes.append("Alpha Vantage gave prices without dividend details, so dividend tests may be incomplete.")
        return _market_from_raw(raw, currency), notes


# Alpha Vantage symbol endings and the currency prices are quoted in (London in pence).
SUFFIX_CURRENCY = {".LON": "GBX", ".DEX": "EUR", ".FRK": "EUR", ".PAR": "EUR", ".AMS": "EUR", ".BRU": "EUR",
                   ".LIS": "EUR", ".MIL": "EUR", ".MAD": "EUR", ".VIE": "EUR", ".HEL": "EUR", ".STO": "SEK",
                   ".CPH": "DKK", ".OSL": "NOK", ".SWX": "CHF", ".SW": "CHF", ".WAR": "PLN"}


def listing_currency(symbol: str, isin: str, remembered: dict | None = None) -> str:
    """Currency of an Alpha Vantage listing: what its search said, else its symbol ending, else the home one."""
    if remembered and remembered.get("symbol", "").upper() == symbol.upper() and remembered.get("currency"):
        return remembered["currency"].upper()
    suffix = "." + symbol.upper().rsplit(".", 1)[1] if "." in symbol else ""
    return SUFFIX_CURRENCY.get(suffix) or HOME_CURRENCY.get(isin[:2].upper(), "EUR")


def europe_market(isin: str, name: str, currency: str | None, cache: DiskCache, key: str,
                  getter=None, sleep=time.sleep) -> tuple[MarketData, str, list[str]]:
    """(month-end prices, Alpha Vantage symbol, notes) for a European share. GBX means pence."""
    if not key:
        raise DataError("Add your free Alpha Vantage key (ALPHAVANTAGE_API_KEY) to .env to price European "
                        "shares without Yahoo Finance.")
    av = AlphaVantage(key, cache, getter, sleep)
    symbol = av.symbol_for(isin, name, currency)
    remembered = cache.get(f"av:symbol:{isin.upper()}", STALE_OK_S) or {}
    mkt, notes = av.market(symbol, listing_currency(symbol, isin, remembered))
    if mkt.prices.empty:
        raise DataError(f"Alpha Vantage has no prices for {symbol}.")
    if remembered.get("symbol", "").upper() == symbol.upper():
        mkt.name = remembered.get("name") or None
    notes.insert(0, "Prices are month-end closes from Alpha Vantage (strict-terms mode), so the price chart "
                    "shows one point a month.")
    return mkt, symbol, notes


_SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,19}$")


def valid_symbol(text: str) -> bool:
    return bool(_SYMBOL_RE.match(text.strip().upper()))
