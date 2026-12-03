"""Capital gains tax for a resident individual in India, on a sale from April 2004 onwards.

Four kinds of asset:
  property  land or a building (sections 48, 50C, 55, 112; Budget 2024 option for older property)
  gold      physical gold; also any other asset taxed like it
  foreign   units of a foreign fund such as a world ETF, held abroad (shares not listed in India)
  equity    an Indian equity index fund (listed equity, securities transaction tax paid)

The tax on a sale is the tax on your whole income with the gain minus the tax
without it (income_tax.py), so your tax-free limit, slab rates, rebate and surcharge
all count.

Not covered: exemptions for reinvesting (sections 54, 54EC, 54F), set-off of losses
from other years, and wealth tax (abolished 2015).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from ..currency import inr, inr_short
from . import tax_tables as tt
from .income_tax import IncomeTax, Person, Special, _apply_limit, income_tax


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
    tax: float  # what the sale adds to your tax: income tax + surcharge + cess
    base_tax: float  # at the rates on the gain, before the tax-free limit, rebate, surcharge and cess
    surcharge: float  # surcharge the sale adds, after marginal relief
    cess: float  # cess the sale adds
    gain: float  # the gain the tax was charged on (after any exemption)
    term: str  # "long-term", "short-term", "both" or "none"
    method: str  # in words, e.g. "20% of the gain after indexation"
    lines: list[tuple[str, float | str]] = field(default_factory=list)  # the working, step by step
    notes: list[str] = field(default_factory=list)
    limit_saving: float = 0.0  # tax saved because part of the tax-free limit was left for the gain
    rebate: float = 0.0  # rebate the sale adds (negative: rebate lost)
    slab_gain: float = 0.0  # gain taxed at slab rates
    with_sale: IncomeTax | None = None
    without_sale: IncomeTax | None = None
    person: Person | None = None


@dataclass
class _Option:
    """One way the law lets the gain be taxed; the cheapest one is used."""
    slab_gain: float  # short-term gain taxed at slab rates
    specials: tuple[Special, ...]  # gains taxed at special rates
    method: str
    gain: float  # the taxed gain, to show
    name: str = ""  # short name, e.g. "20% after indexation"
    label: str = "Tax at those rates"  # the line for its tax before the tax-free limit

    @property
    def gross(self) -> float:
        return sum(s.rate * max(0.0, s.amount - s.exempt) for s in self.specials)


def _pct(r: float) -> str:
    return f"{r * 100:g}%"


def _surcharge_words(w: IncomeTax, base: IncomeTax, relief: float) -> str:
    gains = w.special_tax > 0
    if gains and w.slab_tax > base.slab_tax and w.surcharge_rate_gains != w.surcharge_rate_other:
        words = f"{_pct(w.surcharge_rate_gains)} on the gain, {_pct(w.surcharge_rate_other)} at slab rates"
    elif gains:
        words = _pct(w.surcharge_rate_gains)
        if w.surcharge_rate_gains == 0.15 and w.surcharge_rate_other > 0.15:
            words += ", the cap for capital gains"
    else:
        words = _pct(w.surcharge_rate_other)
    if base.surcharge == 0 and base.slab_tax - base.rebate > 0:
        words += ", also on the tax on your other income"
    if relief > 0:
        words += ", after marginal relief"
    return words


def _finish(year: int, person: Person, options: list[_Option], term: str, lines: list, notes: list[str],
            choice: str | None = None) -> TaxResult:
    """Tax with the sale minus tax without it, using the cheapest option."""
    base = income_tax(year, person, person.other_income)
    w, o = min(((income_tax(year, person, person.other_income + o.slab_gain, o.specials), o) for o in options),
               key=lambda pair: pair[0].total)
    slab_extra = w.slab_tax - base.slab_tax
    saving = w.special_tax_gross - w.special_tax
    limited = saving > 0.005
    if len(options) > 1 and any(x.gross for x in options):
        for x in options:
            lines.append((x.label, x.gross))
        lowest = o.gross <= min(x.gross for x in options) + 0.005
        pick = choice or "You pay the lower of the two"
        if not lowest:  # higher before the tax-free limit, lower after it
            lines.append((f"You pay {o.name}: it's lower once the tax-free limit is taken off", "" if limited
                          else o.gross))
        else:
            lines.append((f"{pick}: {o.name}" if limited else pick, "" if limited else o.gross))
    elif o.specials and not limited:
        lines.append((o.label, o.gross))
    if limited:
        left, _ = _apply_limit(max(0.0, w.limit - w.slab_income), o.specials)
        rates = {sp.rate for sp, t in zip(o.specials, left, strict=True) if t > 0} or {o.specials[0].rate}
        lines.append(("Less: tax-free limit left after your other income and the short-term gain" if o.slab_gain > 0
                      else "Less: tax-free limit your other income leaves unused", -w.limit_used_on_gains))
        lines.append(("Taxable long-term gain" if o.slab_gain > 0 else "Taxable gain", sum(left)))
        lines.append((f"Tax at {_pct(rates.pop())}" if len(rates) == 1 else "Tax at those rates", w.special_tax))
    d_rebate = w.rebate - base.rebate
    d_relief = w.relief - base.relief
    d_sur = (w.surcharge - w.relief) - (base.surcharge - base.relief)
    d_cess = w.cess - base.cess
    tax = max(w.total - base.total, 0.0)
    if o.slab_gain > 0 and slab_extra > 0.005:
        lines.append(("Extra tax at your slab rates (the short-term gain on top of your other income)", slab_extra))
    if d_rebate > 0.005:
        lines.append((f"Less: rebate (section {w.rebate_section})", -d_rebate))
    elif d_rebate < -0.005:
        lines.append((f"Rebate (section {base.rebate_section}) your other income loses", -d_rebate))
    if abs(d_sur) > 0.005:
        lines.append((f"Surcharge ({_surcharge_words(w, base, d_relief)})", d_sur))
    if abs(d_cess) > 0.005:
        lines.append((f"Cess ({tt.cess_rate(year) * 100:.0f}% of tax and surcharge)", d_cess))
    lines.append(("Tax because of this sale", tax))
    if (w.regime == tt.NEW and year in (2023, 2024) and w.rebate > 0
            and any(s.section in ("111A", "112") for s in o.specials)):
        notes.append("The rebate here covers capital gains taxed at special rates. For 2023-24 and 2024-25 the "
                     "tax department's software refused that in the new regime; appeals tribunals have since "
                     "allowed it, and from 2025-26 the law rules it out.")
    if year == 2004 and (person.age >= 65 or person.woman):
        notes.append("2004-05: the extra rebates for people aged 65 or more and for women (sections 88B and 88C) "
                     "aren't included, so the tax shown may be a little high.")
    if year >= 2026:
        notes.append("From 2026-27 the Income-tax Act, 2025 applies. Its rates are the same; only the section "
                     "numbers used here (from the 1961 Act) have changed.")
    return TaxResult(tax, o.gross + slab_extra,
                     d_sur, d_cess, o.gain, term, o.method, lines, notes, saving, d_rebate, o.slab_gain, w, base,
                     person)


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
                 person: Person | None = None) -> TaxResult:
    """Tax on selling land or a building.

    cost: price in the sale deed plus stamp duty, registration, brokerage and legal fees
    you paid to buy (money paid outside the deed can't be counted). sale_costs: brokerage
    and other costs of selling. stamp_value: government (guideline) value on the sale
    date, for section 50C. value_2001 / value_1981: market value on 1 April 2001 / 1981,
    used if the property was bought before then. person: your income, age and regime.
    """
    person = person or Person()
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
        return _finish(year, person, [_Option(gain, (), f"short-term: held {tt.holding_months(tt.PROPERTY, sold)} "
                                              "months or less, taxed at your slab rates", gain)],
                       "short-term", lines, notes)

    lines.append((f"Cost after indexation (CII {tt.cii(acq_year, old)[0]} to {sale_cii})", indexed_cost))
    indexed = _Option(0.0, (Special(max(indexed_gain, 0.0), 0.20, "112"),), "20% of the gain after indexation",
                      max(indexed_gain, 0.0), "20% after indexation", "Tax at 20%")
    if sold < tt.BUDGET_2024:
        lines.append(("Long-term gain after indexation", indexed_gain))
        return _finish(year, person, [indexed], "long-term", lines, notes)

    plain = _Option(0.0, (Special(max(plain_gain, 0.0), 0.125, "112"),), "12.5% of the gain without indexation",
                    max(plain_gain, 0.0), "12.5% without indexation", "Tax at 12.5% without indexation")
    lines.append(("Long-term gain without indexation", plain_gain))
    if bought >= tt.BUDGET_2024:
        return _finish(year, person, [plain], "long-term", lines, notes)
    indexed.label = "Tax at 20% after indexation"
    lines.append(("Long-term gain after indexation", indexed_gain))
    plain.method = ("12.5% without indexation, lower than 20% after indexation (Budget 2024 option for property "
                    "bought before 23 Jul 2024)")
    indexed.method = ("20% after indexation, lower than 12.5% without (Budget 2024 option for property bought "
                      "before 23 Jul 2024)")
    return _finish(year, person, [plain, indexed], "long-term", lines, notes,
                   choice="You pay the lower of the two (Budget 2024 option)")


def lots_tax(kind: str, lots: list[Lot], sold: date, person: Person | None = None) -> TaxResult:
    """Tax on selling everything bought in `lots` (gold, a foreign fund or an Indian equity fund) on one day."""
    person = person or Person()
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

    if kind == tt.EQUITY:
        if sold < tt.STT_EXEMPT_FROM:
            _cii_note(year, exact, notes)
            lt_plain, lt_indexed = max(long_plain, 0.0), max(long_indexed, 0.0)
            method = "long-term: the lower of 10% without and 20% with indexation; short-term at your slab rates"
            options = [_Option(short, (Special(lt_plain, 0.10, "112"),), method, lt_plain + short,
                               "10% without indexation", "Tax at 10% without indexation"),
                       _Option(short, (Special(lt_indexed, 0.20, "112"),), method, lt_indexed + short,
                               "20% after indexation", "Tax at 20% after indexation")]
            if n_long:
                lines.append(("Long-term gain", long_plain))
            if short:
                lines.append(("Short-term gain (taxed at your slab rates)", short))
            return _finish(year, person, options, term, lines, notes, choice="You pay the lower of the two")
        if sold < tt.EQUITY_LTCG_FROM:
            st_rate = 0.10 if sold < tt.EQUITY_STCG_15_FROM else 0.15
            option = _Option(0.0, (Special(short, st_rate, "111A"),) if short else (),
                             f"long-term gains exempt (section 10(38)); short-term at {st_rate * 100:.0f}%", short)
            if n_long:
                lines.append(("Long-term gain (exempt)", long_plain))
        else:
            exemption = tt.equity_ltcg_exemption(sold)
            lt_rate = 0.125 if sold >= tt.BUDGET_2024 else 0.10
            st_rate = 0.20 if sold >= tt.BUDGET_2024 else 0.15
            lt = max(long_grand, 0.0)
            specials = tuple(x for x in (Special(lt, lt_rate, "112A", exemption) if lt else None,
                                         Special(short, st_rate, "111A") if short else None) if x)
            if n_long:
                grand = any(lot.bought <= tt.GRANDFATHER_DAY and tt.is_long_term(kind, lot.bought, sold)
                            for lot in lots)
                lines.append(("Long-term gain (cost of units bought before Feb 2018: the higher of what you paid "
                              "and their value on 31 Jan 2018)" if grand else "Long-term gain", long_grand))
                lines.append((f"Less yearly exemption ({inr(exemption)})", -min(exemption, lt)))
            option = _Option(0.0, specials, f"long-term at {lt_rate * 100:g}% above {inr(exemption)}; short-term at "
                             f"{st_rate * 100:.0f}%", max(lt - exemption, 0.0) + short)
        if short:
            lines.append(("Short-term gain", short))
        return _finish(year, person, [option], term, lines, notes)

    # Gold and foreign funds: taxed like any other capital asset.
    if sold < tt.BUDGET_2024:
        _cii_note(year, exact, notes)
        if n_long:
            lines.append(("Long-term gain after indexation", long_indexed))
        lt, rate, method = max(long_indexed, 0.0), 0.20, "long-term at 20% after indexation"
    else:
        if n_long:
            lines.append(("Long-term gain (no indexation since 23 Jul 2024)", long_plain))
        lt, rate, method = max(long_plain, 0.0), 0.125, "long-term at 12.5% without indexation"
    if any(lot.bought < base_day for lot in lots if tt.is_long_term(kind, lot.bought, sold)):
        method += f"; cost of anything bought before {_day(base_day)} is its value on that day if higher"
    if short:
        lines.append(("Short-term gain (taxed at your slab rates)", short))
        method += "; short-term at your slab rates"
    option = _Option(short, (Special(lt, rate, "112"),) if lt else (), method, lt + short,
                     label=f"Tax at {rate * 100:g}%")
    return _finish(year, person, [option], term, lines, notes)


def explain(r: TaxResult) -> list[tuple[str, str]]:
    """What decided the tax on this sale, as (topic, sentence): how each tax detail you entered counts."""
    w, b, p = r.with_sale, r.without_sale, r.person
    if w is None or b is None or p is None:
        return []
    out: list[tuple[str, str]] = []
    year, other = w.year, p.other_income
    group = tt.age_group(year, p.age, p.woman)
    who = {"super": " for a super senior citizen", "senior": " for a senior citizen",
           "woman": " for a woman"}.get(group, "") if w.regime == tt.OLD else ""
    where = f" in the {w.regime} regime" if year >= tt.NEW_REGIME_FROM else ""
    limit = f"{inr_short(w.limit)}{who}{where}"
    if other >= w.limit:
        text = f"{limit}. Your other income uses all of it, so none is left for the gain."
    elif r.slab_gain > 0:
        text = (f"{limit}. Your other income leaves {inr_short(w.limit - other)} unused; the short-term gain fills "
                "it first.")
    elif w.limit_used_on_gains >= w.limit - other - 0.5:
        text = (f"{limit}. Your other income leaves {inr_short(w.limit - other)} unused, so that much of the gain "
                "is tax-free.")
    elif w.limit_used_on_gains > 0:
        text = (f"{limit}. Your other income leaves {inr_short(w.limit - other)} unused, which covers the whole "
                "taxable gain.")
    else:
        text = f"{limit}. There's no taxable gain for it to cover."
    if w.regime == tt.NEW and p.age >= 60:
        text += " In the new regime the limit is the same at every age."
    out.append(("Tax-free limit", text))

    if r.slab_gain > 0:
        bands = tt.slab_bands(year, w.regime, p.age, p.woman)[1]
        lo = tt.top_slab_rate(other + 1, bands)
        hi = tt.top_slab_rate(other + r.slab_gain, bands)
        rates = _pct(hi) if lo == hi else f"{_pct(lo)} to {_pct(hi)}"
        out.append(("Slab rates", f"The short-term gain is added to your other income and taxed at {rates}."))
    elif r.term != "none":
        out.append(("Slab rates", "Not used: a long-term gain has its own flat rate, whatever your income."))

    tiers = tt.surcharge_tiers(year, w.regime)
    total = inr_short(w.total_income)
    if not tiers:
        out.append(("Surcharge", f"None for individuals in {tt.fy_label(year)}."))
    elif w.surcharge - w.relief <= 0.005:
        out.append(("Surcharge", f"None: total income with the gain is {total}, not above "
                                 f"{inr_short(tiers[0][0])}."))
    else:
        gains = w.special_tax > 0
        rate = w.surcharge_rate_gains if gains else w.surcharge_rate_other
        above = max((t for t, _ in tiers if t < w.total_income), default=tiers[0][0])
        text = f"{_pct(rate)}: total income with the gain is {total}, above {inr_short(above)}."
        if gains and rate == 0.15 and tt.capped_sections(year) and tt.tier_rate(tiers, w.total_income) >= 0.15:
            text = (f"15% on the tax on the gain, the most capital gains can be charged, so more income won't "
                    f"change it (total income {total}).")
        if b.surcharge == 0 and b.slab_tax - b.rebate > 0:
            text += " The sale also brings surcharge onto the tax on your other income."
        if w.relief > 0:
            text += " Marginal relief stops it costing more than your income above the threshold."
        out.append(("Surcharge", text))

    rule = tt.rebate_rule(year, w.regime)
    if rule is not None:
        limit_words = inr_short(rule.limit)
        if r.rebate > 0.005:
            out.append(("Rebate", f"{inr(r.rebate)} off (section {rule.section}): total income is "
                                  f"{limit_words} or less."))
        elif r.rebate < -0.005:
            out.append(("Rebate", f"Your other income alone would get {inr(b.rebate)} off (section {rule.section}), "
                                  f"but the gain takes total income over {limit_words}."))
        elif rule.slab_only and w.special_tax > 0 and w.total_income <= rule.limit:
            out.append(("Rebate", "None on this gain: in the new regime from 2025-26 the section 87A rebate covers "
                                  "only tax at slab rates, not capital gains taxed at special rates."))
        elif w.total_income <= rule.limit and w.special_tax > 0 and w.rebate == 0:
            out.append(("Rebate", "None on this gain: the rebate never covers tax on equity gains under section "
                                  "112A."))
    return out
