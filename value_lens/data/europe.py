"""Fundamentals for European companies, from free public sources.

1. GLEIF (gleif.org): turns an ISIN into the company's LEI, its global legal ID.
2. filings.xbrl.org: annual reports that EU/EEA-listed companies must publish in
   a machine-readable format (ESEF) since about 2020-2021. Each report holds
   the latest year and the one before.
3. Yahoo Finance: the last 4-5 years of statements, for everything else
   (Swiss and UK companies, or years the filings don't cover).

Each source is turned into the same shape as SEC data ("companyfacts"), so the
SEC parser and split adjustment can be reused unchanged.
"""

from __future__ import annotations

import math
import time
from datetime import datetime, timedelta

import pandas as pd
import requests

from .. import health
from ..cache import DiskCache
from .edgar import IFRS_TAGS_USED

GLEIF_URL = "https://api.gleif.org/api/v1/lei-records?filter[isin]={isin}"
XBRL_ORG = "https://filings.xbrl.org"
FILINGS_URL = XBRL_ORG + "/api/filings?filter[entity.identifier]={lei}&sort=-period_end&page[size]={size}"

LEI_MAX_AGE = 90 * 24 * 3600
FILINGS_MAX_AGE = 3 * 24 * 3600
REPORT_MAX_AGE = 3650 * 24 * 3600  # a published report never changes
MAX_REPORTS = 6  # each report also has the year before, so about 7 years

PLAIN_DIMENSIONS = {"concept", "entity", "period", "unit", "language", "noteId"}


class SourceBusy(Exception):
    """A free service asked us to slow down (HTTP 429) and kept refusing."""


class _Polite:
    """At most one request every `gap` seconds per service, with a short back-off on 429."""

    def __init__(self, session: requests.Session, gap: float, source: str = "xbrl"):
        self.session, self.gap, self.last, self.source = session, gap, 0.0, source

    def get(self, url: str, timeout: int = 60) -> requests.Response:
        for attempt in range(3):
            wait = self.gap - (time.monotonic() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.monotonic()
            try:
                resp = self.session.get(url, timeout=timeout)
            except requests.RequestException as exc:
                health.record(self.source, health.OFFLINE, exc.__class__.__name__)
                raise
            if resp.status_code != 404:  # 404 = no data for this company, not a problem with the service
                health.record_http(self.source, resp.status_code)
            if resp.status_code != 429:
                return resp
            time.sleep(8 * (attempt + 1))
        raise SourceBusy(url)


def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"Accept": "application/json, application/vnd.api+json",
                      "User-Agent": "Value Lens (personal, educational use)"})
    return s


# ------------------------------------------------------------------ GLEIF

def lookup_lei(isin: str, cache: DiskCache, getter=None) -> tuple[str, str] | None:
    """(LEI, legal name) for an ISIN, or None if GLEIF has no match."""
    key = f"gleif:{isin}"
    hit = cache.get(key, LEI_MAX_AGE)
    if hit is None:
        get = getter or _session().get
        try:
            resp = get(GLEIF_URL.format(isin=isin), timeout=30)
        except requests.RequestException as exc:
            health.record("gleif", health.OFFLINE, exc.__class__.__name__)
            raise
        health.record_http("gleif", resp.status_code)
        resp.raise_for_status()
        try:
            data = resp.json().get("data") or []
            hit = {"lei": data[0]["id"], "name": data[0]["attributes"]["entity"]["legalName"]["name"]} if data else {}
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            health.record("gleif", health.FORMAT, "LEI record layout changed")
            raise
        cache.set(key, hit)
    return (hit["lei"], hit["name"]) if hit.get("lei") else None


# ------------------------------------------------------------------ filings.xbrl.org

class XbrlOrg:
    def __init__(self, cache: DiskCache, session: requests.Session | None = None, gap: float = 1.5):
        self.cache = cache
        self.http = _Polite(session or _session(), gap)

    def filings(self, lei: str) -> list[dict]:
        key = f"xbrlorg:filings:{lei}"
        hit = self.cache.get(key, FILINGS_MAX_AGE)
        if hit is None:
            resp = self.http.get(FILINGS_URL.format(lei=lei, size=100))
            if resp.status_code == 400:  # in case the server caps the page size
                resp = self.http.get(FILINGS_URL.format(lei=lei, size=20))
            resp.raise_for_status()
            hit = [f.get("attributes", {}) for f in resp.json().get("data") or []]
            self.cache.set(key, hit)
        return hit

    def report_facts(self, json_url: str) -> list[dict]:
        """The plain (no extra dimensions) facts we use from one report, cached for good."""
        url = json_url if json_url.startswith("http") else XBRL_ORG + json_url
        key = f"xbrlorg:report:{url}"
        hit = self.cache.get(key, REPORT_MAX_AGE)
        if hit is None:
            resp = self.http.get(url, timeout=120)
            resp.raise_for_status()
            hit = keep_useful_facts(resp.json().get("facts", {}))
            self.cache.set(key, hit)
        return hit


def keep_useful_facts(facts: dict) -> list[dict]:
    out = []
    for fact in facts.values():
        dims = fact.get("dimensions") or {}
        if set(dims) - PLAIN_DIMENSIONS:
            continue  # a breakdown (by segment, equity component, ...), not the total
        concept = dims.get("concept", "")
        prefix, _, name = concept.partition(":")
        if prefix != "ifrs-full" or (name not in IFRS_TAGS_USED and name != "NumberOfSharesOutstanding"):
            continue
        out.append({"concept": name, "period": dims.get("period"), "unit": dims.get("unit"), "value": fact.get("value")})
    return out


def annual_filings(filings: list[dict], year_end_mmdd: str | None) -> list[dict]:
    """One annual report per year, newest first. Quarterly reports are skipped
    by matching the company's fiscal year-end (month-day)."""
    by_period: dict[str, dict] = {}
    for f in filings:
        end, url = f.get("period_end"), f.get("json_url")
        if not end or not url:
            continue
        if year_end_mmdd and end[5:10] != year_end_mmdd:
            continue
        current = by_period.get(end)
        if current is None or (f.get("processed") or "") > (current.get("processed") or ""):
            by_period[end] = f
    return [by_period[k] for k in sorted(by_period, reverse=True)]


def _xbrl_day(text: str) -> datetime:
    """xBRL-JSON writes the end of 31 Dec as 1 Jan 00:00; step back a day for midnight values."""
    dt = datetime.fromisoformat(text)
    if (dt.hour, dt.minute, dt.second) == (0, 0, 0):
        dt -= timedelta(days=1)
    return dt


def _unit(xbrl_unit: str | None) -> str | None:
    if not xbrl_unit:
        return None
    parts = [p.split(":")[-1] for p in xbrl_unit.split("/")]
    return "/".join(parts)  # iso4217:EUR/xbrli:shares -> EUR/shares


def _number(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else x


def esef_to_companyfacts(reports: list[tuple[dict, list[dict]]]) -> dict:
    """Turn (filing attributes, facts) pairs into SEC-style companyfacts JSON."""
    out: dict = {"facts": {"ifrs-full": {}}}
    for attrs, facts in reports:
        published = (attrs.get("published") or "")[:10]
        if not published:  # assume the report came out about 4 months after year-end
            published = (pd.Timestamp(attrs["period_end"]) + pd.Timedelta(days=120)).strftime("%Y-%m-%d")
        for f in facts:
            val, unit = _number(f.get("value")), _unit(f.get("unit"))
            period = f.get("period") or ""
            if val is None or not unit or not period:
                continue
            row = {"val": val, "filed": published, "form": "ESEF"}
            if "/" in period:
                start, end = period.split("/")
                row["start"] = datetime.fromisoformat(start).strftime("%Y-%m-%d")
                row["end"] = _xbrl_day(end).strftime("%Y-%m-%d")
            else:
                row["end"] = _xbrl_day(period).strftime("%Y-%m-%d")
            node = out["facts"]["ifrs-full"].setdefault(f["concept"], {"units": {}})
            node["units"].setdefault(unit, []).append(row)
    return out


def latest_esef_shares(companyfacts: dict) -> tuple[float, str] | None:
    rows = companyfacts.get("facts", {}).get("ifrs-full", {}).get("NumberOfSharesOutstanding", {}) \
        .get("units", {}).get("shares", [])
    rows = [r for r in rows if "start" not in r]
    if not rows:
        return None
    r = max(rows, key=lambda r: (r["end"], r["filed"]))
    return r["val"], r["filed"]


# ------------------------------------------------------------------ Yahoo statements

YAHOO_ROWS: dict[str, list[str]] = {
    "revenue": ["Total Revenue", "Operating Revenue"],
    "net_income": ["Net Income Common Stockholders", "Net Income"],
    "eps": ["Diluted EPS", "Basic EPS"],
    # Average shares from the income statement; failing that, the year-end count from the balance sheet
    # (Yahoo's 2026 switch to a new Morningstar dataset left some companies without the averages).
    "shares": ["Diluted Average Shares", "Basic Average Shares", "Ordinary Shares Number"],
    "op_cash_flow": ["Operating Cash Flow"],
    "capex": ["Capital Expenditure"],
    "dividends_paid": ["Cash Dividends Paid", "Common Stock Dividend Paid"],
    "buybacks": ["Repurchase Of Capital Stock"],
    "current_assets": ["Current Assets"],
    "current_liabilities": ["Current Liabilities"],
    "total_assets": ["Total Assets"],
    "total_liabilities": ["Total Liabilities Net Minority Interest"],
    "lt_debt": ["Long Term Debt", "Long Term Debt And Capital Lease Obligation"],
    "equity": ["Stockholders Equity", "Common Stock Equity"],
    "goodwill": ["Goodwill"],
    "intangibles": ["Other Intangible Assets"],
}
YAHOO_FLOWS = {"revenue", "net_income", "eps", "shares", "op_cash_flow", "capex", "dividends_paid", "buybacks"}
YAHOO_OUTFLOWS = {"capex", "dividends_paid", "buybacks"}  # Yahoo shows these as negative numbers


def yahoo_to_frame(statements: dict[str, dict[str, dict[str, float]]]) -> pd.DataFrame:
    """Yahoo's annual statements ({statement: {date: {row: value}}}) as one row per
    fiscal year-end. Yahoo already adjusts per-share figures for splits."""
    merged: dict[pd.Timestamp, dict[str, float]] = {}
    for table in statements.values():
        for date, rows in (table or {}).items():
            merged.setdefault(pd.Timestamp(date[:10]), {}).update({k: v for k, v in rows.items() if v is not None})
    records = {}
    for end, rows in merged.items():
        rec = {}
        for col, names in YAHOO_ROWS.items():
            for name in names:
                v = _number(rows.get(name))
                if v is not None:
                    rec[col] = abs(v) if col in YAHOO_OUTFLOWS else v
                    break
        if rec:
            records[end] = rec
    return pd.DataFrame.from_dict(records, orient="index").sort_index() if records else pd.DataFrame()
