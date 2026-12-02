"""Indian income-tax rules for capital gains, as plain tables.

Covers a resident individual selling from 1 April 2004 onwards. Every figure
comes from an official source:

* Cost Inflation Index (CII), base 2001-02 = 100: Income Tax Department,
  https://www.incometaxindia.gov.in/w/cost-inflation-index (latest: Notification
  85/2026 of 15 July 2026, 384 for 2026-27, under section 72(8)(a) of the
  Income-tax Act, 2025).
* CII, old series with base 1981-82 = 100, used for sales before 1 April 2017:
  CBDT notifications from S.O. 595(E) of 1992 onwards; the last value, 1125 for
  2016-17, was the final one of that series.
* Rates and dates: Income-tax Act, 1961 (sections 2(42A), 10(38), 48, 50C, 55,
  111A, 112, 112A) as amended by the Finance Acts, and the Income-tax Act, 2025
  from tax year 2026-27 (section 197 keeps the same rates).

A new CII is notified every year, usually in June or July. The weekly terms
watch (tools/terms_watch.py) opens a GitHub issue when the official CII page
changes, so the table below can be updated.
"""

from __future__ import annotations

from datetime import date

# Keys are the first calendar year of the financial year: 2001 means 2001-02.
CII_2001 = {
    2001: 100, 2002: 105, 2003: 109, 2004: 113, 2005: 117, 2006: 122, 2007: 129, 2008: 137, 2009: 148,
    2010: 167, 2011: 184, 2012: 200, 2013: 220, 2014: 240, 2015: 254, 2016: 264, 2017: 272, 2018: 280,
    2019: 289, 2020: 301, 2021: 317, 2022: 331, 2023: 348, 2024: 363, 2025: 376, 2026: 384,
}
CII_1981 = {
    1981: 100, 1982: 109, 1983: 116, 1984: 125, 1985: 133, 1986: 140, 1987: 150, 1988: 161, 1989: 172,
    1990: 182, 1991: 199, 1992: 223, 1993: 244, 1994: 259, 1995: 281, 1996: 305, 1997: 331, 1998: 351,
    1999: 389, 2000: 406, 2001: 426, 2002: 447, 2003: 463, 2004: 480, 2005: 497, 2006: 519, 2007: 551,
    2008: 582, 2009: 632, 2010: 711, 2011: 785, 2012: 852, 2013: 939, 2014: 1024, 2015: 1081, 2016: 1125,
}
CII_URL = "https://www.incometaxindia.gov.in/w/cost-inflation-index"

# Official pages the weekly terms watch also follows, because a change means new figures:
# (key, name, address, what to do when it changes).
WATCH_PAGES = [
    ("cii", "Cost Inflation Index (Income Tax Department)", CII_URL,
     "A new index is notified each year, usually in June or July: add it to CII_2001 in "
     "value_lens/india/tax_tables.py (or ask Claude to)."),
]

# Key dates.
EARLIEST_SALE = date(2004, 4, 1)  # this calculator covers sales from FY 2004-05
NEW_CII_FROM = date(2017, 4, 1)  # sales from here use base 2001; earlier ones base 1981
BASE_2001 = date(2001, 4, 1)  # assets held on this date may use their value on it as cost
BASE_1981 = date(1981, 4, 1)  # the same, for sales before 1 April 2017
BUDGET_2024 = date(2024, 7, 23)  # Finance (No. 2) Act 2024: 12.5% without indexation, 24 months
STT_EXEMPT_FROM = date(2004, 10, 1)  # listed equity: long-term gains exempt (section 10(38)) ...
EQUITY_LTCG_FROM = date(2018, 4, 1)  # ... until 31 March 2018; then 10% above Rs 1 lakh (112A)
GRANDFATHER_DAY = date(2018, 1, 31)  # equity bought before 1 Feb 2018: cost can be its value on this day
EQUITY_STCG_15_FROM = date(2008, 4, 1)  # short-term equity gains: 10%, then 15%, then 20% from Budget 2024
PROPERTY_24M_FROM = date(2017, 4, 1)  # land and buildings: long-term after 24 months, before that 36
UNLISTED_24M_FROM = date(2016, 4, 1)  # shares not listed in India (e.g. a foreign ETF): 24 months, before 36

# What each kind of asset is, for tax.
PROPERTY, GOLD, FOREIGN, EQUITY = "property", "gold", "foreign", "equity"


def fy(d: date) -> int:
    """Financial year (April to March) of a date, as its first calendar year: 15 Jan 2021 -> 2020."""
    return d.year if d.month >= 4 else d.year - 1


def fy_label(year: int) -> str:
    return f"{year}-{(year + 1) % 100:02d}"


def latest_cii_year() -> int:
    return max(CII_2001)


def cii(year: int, old_series: bool = False) -> tuple[int, bool]:
    """(index, exact) for a financial year. Years past the table use its last value (exact=False)."""
    table = CII_1981 if old_series else CII_2001
    first, last = min(table), max(table)
    if year > last:
        return table[last], False
    return table[max(year, first)], True


def cess_rate(year: int) -> float:
    """Education cess on income tax and surcharge: 2% from 2004-05, 3% from 2007-08, 4% from 2018-19."""
    if year >= 2018:
        return 0.04
    if year >= 2007:
        return 0.03
    if year >= 2004:
        return 0.02
    return 0.0


def _surcharge_tiers(year: int) -> list[tuple[float, float]]:
    """(total income above, rate) for individuals, by financial year."""
    if year >= 2019:
        return [(5e6, 0.10), (1e7, 0.15), (2e7, 0.25), (5e7, 0.37)]
    if year >= 2017:
        return [(5e6, 0.10), (1e7, 0.15)]
    if year == 2016:
        return [(1e7, 0.15)]
    if year == 2015:
        return [(1e7, 0.12)]
    if year >= 2013:
        return [(1e7, 0.10)]
    if year >= 2009:
        return []
    if year >= 2005:
        return [(1e6, 0.10)]
    if year == 2004:
        return [(8.5e5, 0.10)]
    return []


def surcharge_rate(year: int, total_income: float, special_rate_gain: bool, equity: bool = False) -> float:
    """Surcharge on income tax for a resident individual (marginal relief ignored).

    special_rate_gain: the tax is on a capital gain taxed at a special rate (sections
    111A, 112, 112A). From 2019-20 surcharge on equity gains (111A, 112A) is capped at
    15%, and from 2022-23 on all such capital gains. Short-term gains taxed at your
    slab rate are ordinary income and have no cap.
    """
    rate = 0.0
    for threshold, r in _surcharge_tiers(year):
        if total_income > threshold:
            rate = r
    if special_rate_gain and ((equity and year >= 2019) or year >= 2022):
        rate = min(rate, 0.15)
    return rate


def holding_months(kind: str, sold: date) -> int:
    """Months an asset must be held, more than which a gain is long-term."""
    if kind == EQUITY:
        return 12
    if kind == PROPERTY:
        return 36 if sold < PROPERTY_24M_FROM else 24
    if kind == FOREIGN:
        return 36 if sold < UNLISTED_24M_FROM else 24
    return 36 if sold < BUDGET_2024 else 24  # gold and other assets


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    raise ValueError(d)


def is_long_term(kind: str, bought: date, sold: date) -> bool:
    return sold > add_months(bought, holding_months(kind, sold))


def section_50c_tolerance(year: int) -> float:
    """How far the stamp duty value may exceed the sale price before it replaces it (section 50C)."""
    if year >= 2020:
        return 0.10
    if year >= 2018:
        return 0.05
    return 0.0


def equity_ltcg_exemption(sold: date) -> float:
    """Yearly exemption for long-term gains on listed equity (section 112A)."""
    return 125_000.0 if sold >= BUDGET_2024 else 100_000.0
