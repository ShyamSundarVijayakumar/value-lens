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
  87A, 88D, 111A, 112, 112A, 115BAC) and the First Schedule of each year's Finance
  Act (slabs, surcharge, cess), and the Income-tax Act, 2025 from tax year 2026-27
  (the same rates under new section numbers).

A new CII is notified every year, usually in June or July. The weekly terms
watch (tools/terms_watch.py) opens a GitHub issue when the official CII page
changes, so the table below can be updated.
"""

from __future__ import annotations

from datetime import date
from typing import NamedTuple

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


# ---------------------------------------------------------------- income tax on your whole income
# Sources: the First Schedule of each year's Finance Act; section 115BAC (new regime); section 87A
# (rebate); sections 88B-88D for 2004-05; the Income Tax Department's "tax rates for the last 10 years".

OLD, NEW = "old", "new"
NEW_REGIME_FROM = 2020  # section 115BAC: optional from 2020-21, the default from 2023-24
NEW_REGIME_DEFAULT_FROM = 2023
INF = float("inf")

# Old regime (the only one before 2020-21): first year the rule applies ->
# (tax-free limit for: anyone else, women, senior citizens, super senior citizens), then the bands above it
# as (upper end, rate). None: that group had no limit of its own that year.
_OLD_RULES: dict[int, tuple[tuple[float, float | None, float | None, float | None], list[tuple[float, float]]]] = {
    2004: ((50_000, None, None, None), [(60_000, 0.10), (150_000, 0.20), (INF, 0.30)]),
    2005: ((100_000, 135_000, 185_000, None), [(150_000, 0.10), (250_000, 0.20), (INF, 0.30)]),
    2007: ((110_000, 145_000, 195_000, None), [(150_000, 0.10), (250_000, 0.20), (INF, 0.30)]),
    2008: ((150_000, 180_000, 225_000, None), [(300_000, 0.10), (500_000, 0.20), (INF, 0.30)]),
    2009: ((160_000, 190_000, 240_000, None), [(300_000, 0.10), (500_000, 0.20), (INF, 0.30)]),
    2010: ((160_000, 190_000, 240_000, None), [(500_000, 0.10), (800_000, 0.20), (INF, 0.30)]),
    2011: ((180_000, 190_000, 250_000, 500_000), [(500_000, 0.10), (800_000, 0.20), (INF, 0.30)]),
    2012: ((200_000, None, 250_000, 500_000), [(500_000, 0.10), (1_000_000, 0.20), (INF, 0.30)]),
    2014: ((250_000, None, 300_000, 500_000), [(500_000, 0.10), (1_000_000, 0.20), (INF, 0.30)]),
    2017: ((250_000, None, 300_000, 500_000), [(500_000, 0.05), (1_000_000, 0.20), (INF, 0.30)]),
}
# New regime (section 115BAC): the same for every age.
_NEW_RULES: dict[int, tuple[float, list[tuple[float, float]]]] = {
    2020: (250_000, [(500_000, 0.05), (750_000, 0.10), (1_000_000, 0.15), (1_250_000, 0.20), (1_500_000, 0.25),
                     (INF, 0.30)]),
    2023: (300_000, [(600_000, 0.05), (900_000, 0.10), (1_200_000, 0.15), (1_500_000, 0.20), (INF, 0.30)]),
    2024: (300_000, [(700_000, 0.05), (1_000_000, 0.10), (1_200_000, 0.15), (1_500_000, 0.20), (INF, 0.30)]),
    2025: (400_000, [(800_000, 0.05), (1_200_000, 0.10), (1_600_000, 0.15), (2_000_000, 0.20), (2_400_000, 0.25),
                     (INF, 0.30)]),
}


def _rule(table: dict, year: int):
    return table[max(y for y in table if y <= max(year, min(table)))]


def regime_in_force(year: int, chosen: str) -> str:
    """Before 2020-21 there was only the old regime."""
    return chosen if year >= NEW_REGIME_FROM else OLD


def senior_ages(year: int) -> tuple[int, int | None]:
    """(senior citizen age, super senior age): 65 and none until 2010-11, then 60 and 80."""
    return (60, 80) if year >= 2011 else (65, None)


def age_group(year: int, age: int, woman: bool = False) -> str:
    """"super", "senior", "woman" or "other", as the rates of that year group people."""
    senior, super_senior = senior_ages(year)
    if super_senior is not None and age >= super_senior:
        return "super"
    if age >= senior:
        return "senior"
    return "woman" if woman else "other"


def slab_bands(year: int, regime: str, age: int = 45,
               woman: bool = False) -> tuple[float, list[tuple[float, float, float]]]:
    """(tax-free limit, bands as (from, to, rate)) for income taxed at slab rates."""
    if regime_in_force(year, regime) == NEW:
        limit, above = _rule(_NEW_RULES, year)
    else:
        limits, above = _rule(_OLD_RULES, year)
        group = age_group(year, age, woman)
        pick = {"other": limits[0], "woman": limits[1], "senior": limits[2], "super": limits[3]}[group]
        if pick is None and group == "super":
            pick = limits[2]
        limit = pick if pick is not None else limits[0]
    bands, lower = [], limit
    for upper, rate in above:
        if upper > lower:
            bands.append((lower, upper, rate))
            lower = upper
    return limit, bands


def slab_tax(income: float, bands: list[tuple[float, float, float]]) -> float:
    return sum(rate * max(0.0, min(income, hi) - lo) for lo, hi, rate in bands)


def top_slab_rate(income: float, bands: list[tuple[float, float, float]]) -> float:
    rate = 0.0
    for lo, _, r in bands:
        if income > lo:
            rate = r
    return rate


class RebateRule(NamedTuple):
    limit: float  # total income up to which the rebate applies
    cap: float  # the most it can be (INF: all the tax)
    marginal: bool  # marginal relief just above the limit (new regime from 2023-24)
    slab_only: bool  # only tax at slab rates counts, and income at special rates is left out of the limit test
    section: str


def rebate_rule(year: int, regime: str) -> RebateRule | None:
    """Section 87A (from 2013-14), or section 88D in 2004-05. Never against tax on section 112A gains."""
    regime = regime_in_force(year, regime)
    if year == 2004:
        return RebateRule(100_000, INF, False, False, "88D")
    if 2005 <= year <= 2012:
        return None
    if regime == NEW and year >= 2025:
        return RebateRule(1_200_000, 60_000, True, True, "87A")
    if regime == NEW and year >= 2023:
        return RebateRule(700_000, 25_000, True, False, "87A")
    if year >= 2019:
        return RebateRule(500_000, 12_500, False, False, "87A")
    if year >= 2017:
        return RebateRule(350_000, 2_500, False, False, "87A")
    if year == 2016:
        return RebateRule(500_000, 5_000, False, False, "87A")
    return RebateRule(500_000, 2_000, False, False, "87A")


def surcharge_tiers(year: int, regime: str) -> list[tuple[float, float]]:
    """(total income above, rate) for individuals; the new regime stops at 25% from 2023-24."""
    tiers = _surcharge_tiers(year)
    if regime_in_force(year, regime) == NEW and year >= 2023:
        tiers = [(t, min(r, 0.25)) for t, r in tiers]
    return tiers


def tier_rate(tiers: list[tuple[float, float]], income: float) -> float:
    rate = 0.0
    for threshold, r in tiers:
        if income > threshold:
            rate = r
    return rate


def capped_sections(year: int) -> set[str]:
    """Gains whose surcharge is capped at 15% and which don't count towards the 25% and 37% tiers."""
    if year >= 2022:
        return {"111A", "112", "112A"}
    if year >= 2019:
        return {"111A", "112A"}
    return set()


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
