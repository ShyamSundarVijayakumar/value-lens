"""Monthly market data for the property comparison, from official and academic sources.

Indian shares   OECD share price index for India (all shares), monthly since 1957.
                OECD Data Explorer API; OECD data is licensed CC BY 4.0. It is a price
                index, so dividends are added by assumption (see compare.py).
World shares    Kenneth R. French Data Library: the "Developed" market return (23 developed
                markets, value-weighted, dividends reinvested, US dollars) from July 1990,
                and the US market return before that, when no developed-market series
                exists in the library. Free to download for research and learning.
Gold            World Bank Commodity Price Data (the "Pink Sheet"): monthly average London
                price, US dollars per troy ounce, since 1960; licensed CC BY 4.0. In rupees,
                and scaled for each financial year to the RBI's average Mumbai price (below),
                so it includes India's import duty and the domestic premium of the
                gold-control years.
Rupee / dollar  Bank for International Settlements (BIS), US dollar exchange rates: rupees
                per dollar, monthly average. Free to use with the BIS cited as the source.
Inflation       World Bank, consumer price index for India (FP.CPI.TOTL), yearly, CC BY 4.0.

Downloads are kept in .cache/ on your computer and refreshed every few days. If a
source can't be reached, an older copy (up to four months old) is used.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urljoin

import numpy as np
import pandas as pd
import requests

from .. import health
from ..cache import DiskCache

AGENT = "Value Lens (personal, educational use)"
MAX_AGE = 3 * 24 * 3600
STALE_AGE = 120 * 24 * 3600
GRAMS_PER_TROY_OUNCE = 31.1034768

OECD_URL = ("https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,DSD_STES@DF_FINMARK/"
            "IND.M.SHARE.IX._Z._Z._Z._Z.N?startPeriod=1957-01&dimensionAtObservation=AllDimensions&format=csvfile")
BIS_URL = "https://stats.bis.org/api/v2/data/dataflow/BIS/WS_XRU/1.0/M.IN.INR.A?format=sdmx-csv-1.0.0"
FRENCH_DEVELOPED_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/Developed_3_Factors_CSV.zip"
FRENCH_US_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_CSV.zip"
WORLD_BANK_PAGE = "https://www.worldbank.org/en/research/commodity-markets"
# The page above links the current file; this is the address in use in late 2026.
WORLD_BANK_MONTHLY = ("https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/"
                      "related/CMO-Historical-Data-Monthly.xlsx")
WORLD_BANK_CPI = "https://api.worldbank.org/v2/country/IND/indicator/FP.CPI.TOTL?format=json&per_page=200"

# RBI, Handbook of Statistics on Indian Economy, "Average Price of Gold and Silver in Domestic
# and Foreign Markets": Mumbai gold, rupees per 10 grams, average of each financial year
# (key = first calendar year, 1970 means 1970-71). 1984-85 onwards from the 2024-25 edition
# (Table 38, 29 Aug 2025); earlier years from previous editions. The RBI notes that figures
# before and after 2000-01 come from different sources and may not be strictly comparable.
RBI_MUMBAI_GOLD = {
    1970: 184.96, 1971: 200.16, 1972: 242.57, 1973: 369.33, 1974: 519.19, 1975: 545.21, 1976: 549.82,
    1977: 637.93, 1978: 791.22, 1979: 1158.75, 1980: 1522.44, 1981: 1719.17, 1982: 1722.54, 1983: 1858.47,
    1984: 1983.92, 1985: 2125.47, 1986: 2323.49, 1987: 3082.43, 1988: 3175.22, 1989: 3229.33, 1990: 3451.52,
    1991: 4297.63, 1992: 4103.66, 1993: 4531.87, 1994: 4667.24, 1995: 4957.60, 1996: 5070.71, 1997: 4347.07,
    1998: 4268.17, 1999: 4393.56, 2000: 4473.60, 2001: 4579.12, 2002: 5332.36, 2003: 5718.95, 2004: 6145.38,
    2005: 6900.56, 2006: 9240.32, 2007: 9995.62, 2008: 12889.74, 2009: 15756.09, 2010: 19227.08,
    2011: 25722.42, 2012: 30163.93, 2013: 29190.39, 2014: 27414.55, 2015: 26534.26, 2016: 29665.28,
    2017: 29300.08, 2018: 31193.41, 2019: 37017.91, 2020: 48723.22, 2021: 47999.25, 2022: 52730.77,
    2023: 60623.95, 2024: 75841.87,
}
RBI_GOLD_URL = "https://rbi.org.in/Scripts/PublicationsView.aspx?id=23212"
# For years after the RBI table: India's customs duty on gold since 24 July 2024 (Union Budget 2024).
LATEST_GOLD_PREMIUM = 0.06


class SeriesError(Exception):
    """A data source couldn't be read. The message is written for the person using the app."""


def monthly(values: dict[str, float]) -> pd.Series:
    """{"1990-01": 1.0, ...} -> a Series indexed by monthly periods, oldest first."""
    if not values:
        return pd.Series(dtype=float)
    return pd.Series({pd.Period(k, "M"): float(v) for k, v in values.items()}).sort_index()


# ---------------------------------------------------------------- parsers

def parse_sdmx_csv(text: str) -> dict[str, float]:
    """Monthly observations from an SDMX-CSV file (OECD, BIS): {"1990-01": value}."""
    out: dict[str, float] = {}
    for row in csv.DictReader(io.StringIO(text.lstrip("﻿"))):
        period = (row.get("TIME_PERIOD") or "").strip()
        m = re.fullmatch(r"(\d{4})-M?(\d{2})", period)
        try:
            value = float((row.get("OBS_VALUE") or "").strip())
        except ValueError:
            continue
        if m and value > 0 and not math.isnan(value):
            out[f"{m.group(1)}-{m.group(2)}"] = value
    if not out:
        raise ValueError("no monthly observations in the CSV")
    return out


def parse_french_csv(text: str) -> dict[str, float]:
    """Monthly market return (Mkt-RF + RF, as a decimal) from a Fama/French factors file."""
    out: dict[str, float] = {}
    header: list[str] | None = None
    for line in text.splitlines():
        cells = [c.strip() for c in line.split(",")]
        if header is None:
            if len(cells) > 2 and cells[0] == "" and "Mkt-RF" in cells and "RF" in cells:
                header = cells
            continue
        if not re.fullmatch(r"\d{6}", cells[0]):
            if out:
                break  # the monthly table has ended (a blank line, then the yearly table)
            continue
        mkt, rf = float(cells[header.index("Mkt-RF")]), float(cells[header.index("RF")])
        if mkt > -99 and rf > -99:  # -99.99 marks missing data
            out[f"{cells[0][:4]}-{cells[0][4:]}"] = (mkt + rf) / 100
    if not out:
        raise ValueError("no monthly returns in the file")
    return out


def parse_french_zip(content: bytes) -> dict[str, float]:
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        return parse_french_csv(z.read(name).decode("latin-1"))


def parse_world_bank_gold(content: bytes) -> dict[str, float]:
    """Gold, US$ per troy ounce, from the World Bank's monthly prices workbook."""
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    try:
        name = next((n for n in wb.sheetnames if n.strip().lower() == "monthly prices"), None)
        if name is None:
            raise ValueError("no 'Monthly Prices' sheet")
        col, out = None, {}
        for row in wb[name].iter_rows(values_only=True):
            if col is None:
                col = next((j for j, c in enumerate(row) if isinstance(c, str) and c.strip().lower() == "gold"), None)
                continue
            m = re.fullmatch(r"(\d{4})M(\d{2})", str(row[0]).strip()) if row and row[0] is not None else None
            value = row[col] if m and col < len(row) else None
            if isinstance(value, (int, float)) and value > 0:
                out[f"{m.group(1)}-{m.group(2)}"] = float(value)
    finally:
        wb.close()
    if not out:
        raise ValueError("no gold prices in the workbook")
    return out


def parse_world_bank_cpi(text: str) -> dict[str, float]:
    """{"1990": 13.4, ...} from the World Bank API's JSON."""
    data = json.loads(text)
    rows = data[1] if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list) else []
    out = {str(r["date"]): float(r["value"]) for r in rows
           if isinstance(r, dict) and r.get("value") is not None and str(r.get("date", "")).isdigit()}
    if not out:
        raise ValueError("no CPI values in the response")
    return out


def find_world_bank_link(markup: str, base: str = WORLD_BANK_PAGE) -> str | None:
    m = re.search(r'href="([^"]*CMO-Historical-Data-Monthly\.xlsx)"', markup, re.IGNORECASE)
    return urljoin(base, m.group(1)) if m else None


# ---------------------------------------------------------------- downloads

def _download(url: str, source: str, name: str, getter=None, binary: bool = False):
    get = getter or requests.get
    try:
        resp = get(url, timeout=90, headers={"User-Agent": AGENT})
    except requests.RequestException as exc:
        health.record(source, health.OFFLINE, exc.__class__.__name__)
        raise SeriesError(f"Couldn't reach {name}. Check your internet connection.") from exc
    if resp.status_code != 200:
        health.record_http(source, resp.status_code)
        raise SeriesError(f"{name[:1].upper()}{name[1:]} answered HTTP {resp.status_code}.")
    return resp.content if binary else resp.text


def _cached(cache: DiskCache, key: str, source: str, name: str, run):
    hit = cache.get(key, MAX_AGE)
    if hit is not None:
        return hit
    try:
        data = run()
    except SeriesError:
        stale = cache.get(key, STALE_AGE)
        if stale is not None:
            return stale
        raise
    except Exception as exc:  # the download worked but the content isn't what we expect
        health.record(source, health.FORMAT, "unexpected data layout")
        stale = cache.get(key, STALE_AGE)
        if stale is not None:
            return stale
        raise SeriesError(f"{name[:1].upper()}{name[1:]} sent data in a shape Value Lens doesn't recognise.") from exc
    health.record(source, health.OK)
    cache.set(key, data)
    return data


def india_shares(cache: DiskCache, getter=None) -> pd.Series:
    run = lambda: parse_sdmx_csv(_download(OECD_URL, "oecd", "the OECD", getter))  # noqa: E731
    return monthly(_cached(cache, "india:oecd-shares", "oecd", "the OECD", run))


def rupees_per_dollar(cache: DiskCache, getter=None) -> pd.Series:
    run = lambda: parse_sdmx_csv(_download(BIS_URL, "bis", "the BIS", getter))  # noqa: E731
    return monthly(_cached(cache, "india:bis-inr", "bis", "the BIS", run))


def world_returns(cache: DiskCache, getter=None) -> tuple[pd.Series, pd.Series]:
    """(developed markets from July 1990, US market) monthly returns in US dollars."""
    name = "Kenneth R. French's data library"
    dev = _cached(cache, "india:french-developed", "kenfrench", name,
                  lambda: parse_french_zip(_download(FRENCH_DEVELOPED_URL, "kenfrench", name, getter, binary=True)))
    us = _cached(cache, "india:french-us", "kenfrench", name,
                 lambda: parse_french_zip(_download(FRENCH_US_URL, "kenfrench", name, getter, binary=True)))
    return monthly(dev), monthly(us)


def gold_dollars(cache: DiskCache, getter=None) -> pd.Series:
    name = "the World Bank"

    def run():
        url = cache.get("india:wb-link", 60 * 24 * 3600) or WORLD_BANK_MONTHLY
        try:
            content = _download(url, "worldbank", name, getter, binary=True)
        except SeriesError:
            page = _download(WORLD_BANK_PAGE, "worldbank", name, getter)
            found = find_world_bank_link(page)
            if not found or found == url:
                raise
            url = found
            content = _download(url, "worldbank", name, getter, binary=True)
        values = parse_world_bank_gold(content)
        cache.set("india:wb-link", url)
        return values

    return monthly(_cached(cache, "india:wb-gold", "worldbank", name, run))


def india_cpi(cache: DiskCache, getter=None) -> pd.Series:
    """Consumer prices in India, yearly averages (2010 = 100), indexed by year."""
    run = lambda: parse_world_bank_cpi(_download(WORLD_BANK_CPI, "worldbank", "the World Bank", getter))  # noqa: E731
    values = _cached(cache, "india:wb-cpi", "worldbank", "the World Bank", run)
    return pd.Series({int(k): float(v) for k, v in values.items()}).sort_index()


@dataclass
class MarketData:
    india: pd.Series | None = None  # OECD share price index
    developed: pd.Series | None = None  # monthly returns
    us: pd.Series | None = None
    gold_usd: pd.Series | None = None
    inr_usd: pd.Series | None = None
    cpi: pd.Series | None = None
    errors: dict[str, str] = field(default_factory=dict)


def load_all(cache: DiskCache, getter=None) -> MarketData:
    """Everything the comparison needs. A source that fails leaves its field None and a message in errors."""
    md = MarketData()
    jobs = {
        "india": lambda: india_shares(cache, getter),
        "world": lambda: world_returns(cache, getter),
        "gold_usd": lambda: gold_dollars(cache, getter),
        "inr_usd": lambda: rupees_per_dollar(cache, getter),
        "cpi": lambda: india_cpi(cache, getter),
    }
    for key, job in jobs.items():
        try:
            value = job()
        except SeriesError as exc:
            md.errors[key] = str(exc)
            continue
        if key == "world":
            md.developed, md.us = value
        else:
            setattr(md, key, value)
    return md


# ---------------------------------------------------------------- derived series

def _full_months(s: pd.Series) -> pd.Series:
    """The same series with any missing month filled in by interpolation."""
    s = s.dropna().sort_index()
    if s.empty:
        return s
    full = pd.period_range(s.index.min(), s.index.max(), freq="M")
    return s.reindex(full).interpolate()


def india_fund_nav(shares: pd.Series, dividend_yield: float, yearly_cost: float) -> pd.Series:
    """Unit value of an Indian index fund: share prices, plus dividends reinvested, less fund costs."""
    s = _full_months(shares)
    growth = (1 + (dividend_yield - yearly_cost) / 12) ** np.arange(len(s))
    return s * growth


def world_fund_nav(developed: pd.Series, us: pd.Series | None,
                   yearly_cost: float) -> tuple[pd.Series, pd.Period | None]:
    """Unit value (US$) of a world fund in the middle of each month, and the last month that uses US data.

    Built from monthly returns: developed markets from July 1990, the US market before that.
    """
    dev = developed.dropna().sort_index()
    parts = [dev]
    proxy_end = None
    if us is not None and not us.empty and not dev.empty:
        early = us[us.index < dev.index.min()].dropna()
        if not early.empty:
            parts.insert(0, early)
            proxy_end = early.index.max()
    r = pd.concat(parts).sort_index()
    r = r[~r.index.duplicated(keep="last")]
    full = pd.period_range(r.index.min(), r.index.max(), freq="M")
    r = r.reindex(full).fillna(0.0)
    step = (1 + r) * (1 - yearly_cost / 12)
    end = step.cumprod()
    start = end.shift(1, fill_value=1.0)
    return start * np.sqrt(step), proxy_end


def _fy_of(p: pd.Period) -> int:
    return p.year if p.month >= 4 else p.year - 1


def gold_rupees(gold_usd: pd.Series, inr_usd: pd.Series) -> pd.Series:
    """Gold in India, rupees per 10 grams: London price in rupees, scaled each year to the RBI's Mumbai average."""
    intl = (gold_usd * inr_usd * 10 / GRAMS_PER_TROY_OUNCE).dropna()
    if intl.empty:
        return intl
    years = pd.Series([_fy_of(p) for p in intl.index], index=intl.index)
    means = intl.groupby(years).mean()
    factors = {y: RBI_MUMBAI_GOLD[y] / means[y] for y in means.index if y in RBI_MUMBAI_GOLD}
    last_rbi = max(RBI_MUMBAI_GOLD)
    first = min(factors) if factors else last_rbi + 1

    def factor(y: int) -> float:
        if y in factors:
            return factors[y]
        return 1 + LATEST_GOLD_PREMIUM if y > last_rbi else float("nan")

    out = (intl * years.map(factor)).dropna()
    return out[out.index >= pd.Period(f"{first}-04", "M")]


def cpi_ratio(cpi: pd.Series | None, start: date, end: date) -> tuple[float | None, bool]:
    """How many times prices rose between two dates, and whether it was estimated past the data.

    Yearly averages are placed mid-year and joined smoothly. Up to 18 months past the last
    year, the last year's inflation is carried forward (estimated=True).
    """
    if cpi is None or cpi.empty:
        return None, False
    years = np.array(cpi.index, dtype=float) + 0.5
    logs = np.log(cpi.values.astype(float))
    last_growth = logs[-1] - logs[-2] if len(logs) > 1 else 0.0
    estimated = False

    def at(d: date) -> float | None:
        nonlocal estimated
        x = d.year + (d.month - 0.5) / 12
        if x < years[0]:
            return None
        if x <= years[-1]:
            return float(np.interp(x, years, logs))
        if x - years[-1] > 1.5:
            return None
        estimated = True
        return float(logs[-1] + last_growth * (x - years[-1]))

    a, b = at(start), at(end)
    if a is None or b is None:
        return None, False
    return math.exp(b - a), estimated
