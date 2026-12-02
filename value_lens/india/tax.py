"""Capital gains tax for a resident individual in India, on a sale from April 2004 onwards.

Four kinds of asset:
  property  land or a building (sections 48, 50C, 55, 112; Budget 2024 option for older property)
  gold      physical gold; also any other asset taxed like it
  foreign   units of a foreign fund such as a world ETF, held abroad (shares not listed in India)
  equity    an Indian equity index fund (listed equity, securities transaction tax paid)

Not covered: exemptions for reinvesting (sections 54, 54EC, 54F), the basic
exemption limit (assumed used up by your other income), marginal relief on
surcharge, set-off of losses from other years, and wealth tax (abolished 2015).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from ..currency import inr
from . import tax_tables as tt


@dataclass
class Lot:
    """One purchase. cost and proceeds are in rupees; the fmv_* fields are its market value on those days."""
    bought: date
    cost: float
    proceeds: float
    fmv_2001: float | None = None  # value on 1 April 2001 (assets bought before it, sales from April 2017)
    fmv_1981: float | None = None  # value on 1 April 1981 (assets bought before it, sales before April 2017)
    fmv_jan2018: float | None = None  # equity: value on 31 January 2018


@dataclass
class TaxResult:
    tax: float  # total: income tax + surcharge + cess
    base_tax: float
    surcharge: float
    cess: float
    gain: float  # the gain the tax was charged on (after any exemption)
    term: str  # "long-term", "short-term", "both" or "none"
    method: str  # in words, e.g. "20% of the gain after indexation"
    lines: list[tuple[str, float | str]] = field(default_factory=list)  # the working, step by step
    notes: list[str] = field(default_factory=list)


def _finish(year: int, special_tax: float, slab_tax: float, total_income: float, equity: bool,
            gain: float, term: str, method: str, lines, notes) -> TaxResult:
    s_special = special_tax * tt.surcharge_rate(year, total_income, special_rate_gain=True, equity=equity)
    s_slab = slab_tax * tt.surcharge_rate(year, total_income, special_rate_gain=False)
    base = special_tax + slab_tax
    surcharge = s_special + s_slab
    cess = (base + surcharge) * tt.cess_rate(year)
    if surcharge:
        lines.append(("Surcharge (your total income is over the threshold)", surcharge))
    if cess:
        lines.append((f"Cess ({tt.cess_rate(year) * 100:.0f}% of tax and surcharge)", cess))
    lines.append(("Total tax", base + surcharge + cess))
    return TaxResult(base + surcharge + cess, base, surcharge, cess, gain, term, method, lines, notes)


def _day(d: date) -> str:
    return f"{d.day} {d:%b %Y}"  # strftime's %-d doesn't work on Windows


def _cii_note(year: int, exact: bool, notes: list[str]) -> None:
    if not exact:
        notes.append(f"The Cost Inflation Index for {tt.fy_label(year)} isn't in Value Lens yet, so the latest one "
                     f"({tt.fy_label(tt.latest_cii_year())}) is used. Check {tt.CII_URL}.")


def _base(sold: date) -> tuple[date, int, bool]:
    """The base date, its financial year, and whether the old (1981) CII series applies."""
    if sold >= tt.NEW_CII_FROM:
        return tt.BASE_2001, 2001, False
    return tt.BASE_1981, 1981, True


def property_tax(bought: date, sold: date, cost: float, sale_price: float, sale_costs: float = 0.0,
                 improvements: list[tuple[date, float]] | None = None, stamp_value: float | None = None,
                 value_2001: float | None = None, value_1981: float | None = None,
                 other_income: float = 0.0, slab_rate: float = 0.30) -> TaxResult:
    """Tax on selling land or a building.

    cost: price in the sale deed plus stamp duty, registration, brokerage and legal fees
    you paid to buy (money paid outside the deed can't be counted). sale_costs: brokerage
    and other costs of selling. stamp_value: government (guideline) value on the sale
    date, for section 50C. value_2001 / value_1981: market value on 1 April 2001 / 1981,
    used if the property was bought before then.
    """
    improvements = improvements or []
    year = tt.fy(sold)
    lines: list[tuple[str, float | str]] = []
    notes: list[str] = []

    consideration = sale_price
    tol = tt.section_50c_tolerance(year)
    if stamp_value and stamp_value > sale_price * (1 + tol):
        consideration = stamp_value
        notes.append("The government's stamp duty value is more than "
                     f"{'the sale price' if not tol else f'{tol * 100:.0f}% above the sale price'}, so section 50C "
                     "taxes you as if you had sold at that value.")
    lines.append(("Sale price" if consideration == sale_price else "Sale value under section 50C", consideration))
    if sale_costs:
        lines.append(("Less costs of selling (brokerage, legal)", -sale_costs))
    net = consideration - sale_costs

    base_day, base_year, old = _base(sold)
    fmv = value_1981 if old else value_2001
    if bought < base_day:
        acq_cost = max(cost, fmv or 0.0)
        acq_year = base_year
        if fmv and fmv > cost:
            lines.append((f"Cost: market value on {_day(base_day)}, higher than what you paid", acq_cost))
        else:
            lines.append(("Cost: what you paid, with buying costs", acq_cost))
    else:
        acq_cost, acq_year = cost, tt.fy(bought)
        lines.append(("Cost: what you paid, with buying costs", acq_cost))
    # Improvements made before the base date are part of the market value on that date.
    counted = [(d, a) for d, a in improvements if a and (bought >= base_day or d >= base_day)]
    improve_total = sum(a for _, a in counted)
    if improve_total:
        lines.append(("Cost of improvements", improve_total))
    if any(a and d < base_day <= sold and bought < base_day for d, a in improvements):
        notes.append(f"Improvements made before {_day(base_day)} aren't counted separately: the market "
                     "value on that day already includes them.")

    sale_cii, exact = tt.cii(year, old)
    _cii_note(year, exact, notes)
    plain_gain = net - acq_cost - improve_total
    indexed_cost = acq_cost * sale_cii / tt.cii(acq_year, old)[0] + sum(
        a * sale_cii / tt.cii(max(tt.fy(d), base_year), old)[0] for d, a in counted)
    indexed_gain = net - indexed_cost

    if not tt.is_long_term(tt.PROPERTY, bought, sold):
        gain = max(plain_gain, 0.0)
        lines.append(("Short-term gain", plain_gain))
        lines.append((f"Tax at your slab rate ({slab_rate * 100:.0f}%)", gain * slab_rate))
        return _finish(year, 0.0, gain * slab_rate, other_income + gain, False, gain, "short-term",
                       f"short-term: held {tt.holding_months(tt.PROPERTY, sold)} months or less, taxed at your "
                       "slab rate", lines, notes)

    lines.append((f"Cost after indexation (CII {tt.cii(acq_year, old)[0]} to {sale_cii})", indexed_cost))
    t20 = 0.20 * max(indexed_gain, 0.0)
    if sold < tt.BUDGET_2024:
        lines.append(("Long-term gain after indexation", indexed_gain))
        lines.append(("Tax at 20%", t20))
        gain = max(indexed_gain, 0.0)
        return _finish(year, t20, 0.0, other_income + gain, False, gain, "long-term",
                       "20% of the gain after indexation", lines, notes)

    t125 = 0.125 * max(plain_gain, 0.0)
    lines.append(("Long-term gain without indexation", plain_gain))
    lines.append(("Tax at 12.5% without indexation", t125))
    gain = max(plain_gain, 0.0)
    if bought < tt.BUDGET_2024:
        lines.append(("Tax at 20% after indexation", t20))
        if t20 < t125:
            lines.append(("You pay the lower of the two (Budget 2024 option)", t20))
            return _finish(year, t20, 0.0, other_income + gain, False, gain, "long-term",
                           "20% after indexation, lower than 12.5% without (Budget 2024 option for property "
                           "bought before 23 Jul 2024)", lines, notes)
        method = ("12.5% without indexation, lower than 20% after indexation (Budget 2024 option for property "
                  "bought before 23 Jul 2024)")
    else:
        method = "12.5% of the gain without indexation"
    return _finish(year, t125, 0.0, other_income + gain, False, gain, "long-term", method, lines, notes)


def lots_tax(kind: str, lots: list[Lot], sold: date, other_income: float = 0.0, slab_rate: float = 0.30) -> TaxResult:
    """Tax on selling everything bought in `lots` (gold, a foreign fund or an Indian equity fund) on one day."""
    year = tt.fy(sold)
    lines: list[tuple[str, float | str]] = []
    notes: list[str] = []
    base_day, base_year, old = _base(sold)
    sale_cii, exact = tt.cii(year, old)

    short = 0.0  # net short-term gain
    long_plain = 0.0  # net long-term gain without indexation
    long_indexed = 0.0  # ... and with indexation
    long_grand = 0.0  # equity: long-term gain with the 31 Jan 2018 value as cost where higher
    n_long = n_short = 0
    for lot in lots:
        if tt.is_long_term(kind, lot.bought, sold):
            n_long += 1
            fmv = lot.fmv_1981 if old else lot.fmv_2001
            cost, start = lot.cost, tt.fy(lot.bought)
            if lot.bought < base_day:
                cost, start = max(lot.cost, fmv or 0.0), base_year
            long_plain += lot.proceeds - cost
            long_indexed += lot.proceeds - cost * sale_cii / tt.cii(start, old)[0]
            g_cost = lot.cost
            if lot.bought <= tt.GRANDFATHER_DAY and lot.fmv_jan2018 is not None:
                g_cost = max(lot.cost, min(lot.fmv_jan2018, lot.proceeds))
            long_grand += lot.proceeds - g_cost
        else:
            n_short += 1
            short += lot.proceeds - lot.cost
    term = "both" if n_long and n_short else ("long-term" if n_long else ("short-term" if n_short else "none"))
    # A short-term loss can be set off against long-term gains; a long-term loss only against long-term gains.
    if short < 0:
        long_plain, long_indexed, long_grand, short = long_plain + short, long_indexed + short, long_grand + short, 0.0

    special = 0.0
    slab = 0.0
    if kind == tt.EQUITY:
        if sold < tt.STT_EXEMPT_FROM:
            _cii_note(year, exact, notes)
            special = min(0.10 * max(long_plain, 0.0), 0.20 * max(long_indexed, 0.0))
            slab = slab_rate * short
            method = "long-term: the lower of 10% without and 20% with indexation; short-term at your slab rate"
            lt_income = max(long_plain, 0.0)
            taxed_gain = lt_income + short
            if n_long:
                lines.append(("Long-term gain", long_plain))
        elif sold < tt.EQUITY_LTCG_FROM:
            st_rate = 0.10 if sold < tt.EQUITY_STCG_15_FROM else 0.15
            special = st_rate * short
            method = f"long-term gains exempt (section 10(38)); short-term at {st_rate * 100:.0f}%"
            lt_income = 0.0
            taxed_gain = short
            if n_long:
                lines.append(("Long-term gain (exempt)", long_plain))
        else:
            exemption = tt.equity_ltcg_exemption(sold)
            lt_rate = 0.125 if sold >= tt.BUDGET_2024 else 0.10
            st_rate = 0.20 if sold >= tt.BUDGET_2024 else 0.15
            lt_taxable = max(long_grand - exemption, 0.0)
            if n_long:
                grand = any(lot.bought <= tt.GRANDFATHER_DAY and tt.is_long_term(kind, lot.bought, sold)
                            for lot in lots)
                lines.append(("Long-term gain (cost of units bought before Feb 2018: the higher of what you paid "
                              "and their value on 31 Jan 2018)" if grand else "Long-term gain", long_grand))
                lines.append((f"Less yearly exemption ({inr(exemption)})", -min(exemption, max(long_grand, 0.0))))
            special = lt_rate * lt_taxable + st_rate * short
            method = f"long-term at {lt_rate * 100:g}% above {inr(exemption)}; short-term at {st_rate * 100:.0f}%"
            lt_income = max(long_grand, 0.0)
            taxed_gain = lt_taxable + short
        if short:
            lines.append(("Short-term gain", short))
        lines.append(("Tax before surcharge and cess", special + slab))
        return _finish(year, special, slab, other_income + lt_income + short, True, taxed_gain, term, method,
                       lines, notes)

    # Gold and foreign funds: taxed like any other capital asset.
    if sold < tt.BUDGET_2024:
        _cii_note(year, exact, notes)
        if n_long:
            lines.append(("Long-term gain after indexation", long_indexed))
        special = 0.20 * max(long_indexed, 0.0)
        method = "long-term at 20% after indexation"
        lt_income = max(long_indexed, 0.0)
    else:
        if n_long:
            lines.append(("Long-term gain (no indexation since 23 Jul 2024)", long_plain))
        special = 0.125 * max(long_plain, 0.0)
        method = "long-term at 12.5% without indexation"
        lt_income = max(long_plain, 0.0)
    if any(lot.bought < base_day for lot in lots if tt.is_long_term(kind, lot.bought, sold)):
        method += f"; cost of anything bought before {_day(base_day)} is its value on that day if higher"
    if short:
        lines.append(("Short-term gain (taxed at your slab rate)", short))
        slab = slab_rate * short
        method += "; short-term at your slab rate"
    lines.append(("Tax before surcharge and cess", special + slab))
    return _finish(year, special, slab, other_income + lt_income + short, False, lt_income + short, term, method,
                   lines, notes)
