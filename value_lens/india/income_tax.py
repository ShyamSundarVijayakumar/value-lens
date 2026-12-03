"""Income tax on a resident individual's whole income for one financial year (2004-05 onwards).

The tax a sale causes is the tax on your income with the gain minus the tax without it.
Working it out on the whole income, rather than as a flat rate on the gain, is what lets
these rules apply as the law does:

* the tax-free limit (basic exemption) for your age and regime. Gains taxed at special
  rates (sections 111A, 112, 112A) are reduced by whatever part of the limit your other
  income leaves unused (the provisos to those sections)
* slab rates for short-term gains, on top of your other income
* the rebate under section 87A (88D in 2004-05), never against tax on section 112A gains;
  in the new regime from 2025-26 only against tax at slab rates
* surcharge by total income, at most 15% on tax on capital gains taxed at special rates
  (111A and 112A from 2019-20, 112 too from 2022-23), at most 25% in the new regime from
  2023-24, with marginal relief just above each threshold
* health and education cess

Where the law leaves an order open (which special-rate gain the unused limit is set
against, and which part of the income is taken off for marginal relief), the order
that costs you least is used. Not modelled: sections 88B and 88C (2004-05 rebates for
people aged 65 or more and for women), deductions (enter income after them), agricultural
income, and losses brought forward from earlier years.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache

from . import tax_tables as tt


@dataclass(frozen=True)
class Person:
    """The seller, as the tax rules see them."""
    other_income: float = 0.0  # taxable income from everything else that year, after deductions
    age: int = 45  # on 31 March at the end of the financial year of the sale
    woman: bool = False  # mattered for the tax-free limit from 2005-06 to 2011-12
    regime: str = tt.NEW  # "new" or "old"; before 2020-21 only the old one existed


@dataclass(frozen=True)
class Special:
    """Income taxed at a special rate rather than the slabs."""
    amount: float  # the gain, all of which counts as income
    rate: float
    section: str  # "111A", "112" or "112A"
    exempt: float = 0.0  # section 112A: the first part of the gain isn't taxed


@dataclass(frozen=True)
class IncomeTax:
    regime: str
    year: int
    limit: float  # tax-free limit (basic exemption)
    total_income: float
    slab_income: float
    slab_tax: float
    special_tax_gross: float  # at the special rates, before the unused limit
    limit_used_on_gains: float  # rupees of gain covered by the unused limit
    special_tax: float  # after it
    rebate: float
    rebate_section: str
    surcharge: float  # before marginal relief
    surcharge_rate_other: float
    surcharge_rate_gains: float  # on tax on capital gains with the 15% cap
    relief: float  # marginal relief on surcharge
    cess: float
    total: float


def _apply_limit(unused: float, specials: tuple[Special, ...]) -> tuple[list[float], float]:
    """Taxable amount of each special income after the unused tax-free limit, and the rupees it covered.

    The limit goes first against the highest-rate gain, and against a section 112A gain only above its
    yearly exemption (below it there's no tax to save).
    """
    taxable = [max(0.0, s.amount - s.exempt) for s in specials]
    used = 0.0
    for i in sorted(range(len(specials)), key=lambda i: -specials[i].rate):
        take = min(unused, taxable[i])
        taxable[i] -= take
        unused -= take
        used += take
    return taxable, used


def _rebate(rule: tt.RebateRule | None, total_income: float, slab_income: float, slab_tax: float,
            tax_112a: float, tax_before: float) -> float:
    if rule is None:
        return 0.0
    if rule.slab_only:  # new regime from 2025-26
        base, eligible = slab_income, slab_tax
    else:
        base, eligible = total_income, tax_before - tax_112a
    eligible = max(eligible, 0.0)
    if base <= rule.limit:
        return min(eligible, rule.cap)
    if rule.marginal:  # tax may not exceed the income above the limit
        return min(eligible, max(0.0, eligible - (base - rule.limit)))
    return 0.0


def _surcharge(year: int, regime: str, total_income: float, specials: tuple[Special, ...],
               tax_other: float, tax_capped: float) -> tuple[float, float, float]:
    """(surcharge, rate on other tax, rate on capped gains' tax)."""
    tiers = tt.surcharge_tiers(year, regime)
    capped = tt.capped_sections(year)
    rate_all = tt.tier_rate(tiers, total_income)
    if not capped:
        return rate_all * (tax_other + tax_capped), rate_all, rate_all
    excluded = total_income - sum(s.amount for s in specials if s.section in capped)
    high = tt.tier_rate(tiers, excluded)
    rate_other = high if high > 0.15 else min(rate_all, 0.15)
    # The rate on the gain's tax: capped only if the gain is of a capped kind that year.
    rate_gains = min(rate_all, 0.15) if any(s.section in capped for s in specials) else rate_other
    return rate_other * tax_other + rate_gains * tax_capped, rate_other, rate_gains


def _reduce_to(income: float, slab_income: float, specials: tuple[Special, ...]
               ) -> tuple[float, tuple[Special, ...]]:
    """The same income cut down to `income`: slab income first, then the highest-rate gain."""
    excess = slab_income + sum(s.amount for s in specials) - income
    cut = min(excess, slab_income)
    slab_income -= cut
    excess -= cut
    out = list(specials)
    for i in sorted(range(len(out)), key=lambda i: -out[i].rate):
        if excess <= 0:
            break
        cut = min(excess, out[i].amount)
        out[i] = replace(out[i], amount=out[i].amount - cut)
        excess -= cut
    return slab_income, tuple(out)


def _compute(year: int, person: Person, slab_income: float, specials: tuple[Special, ...],
             relief: bool = True) -> IncomeTax:
    regime = tt.regime_in_force(year, person.regime)
    limit, bands = tt.slab_bands(year, regime, person.age, person.woman)
    slab_income = max(slab_income, 0.0)
    total = slab_income + sum(s.amount for s in specials)
    s_tax = tt.slab_tax(slab_income, bands)

    unused = max(0.0, limit - slab_income)
    taxable, used = _apply_limit(unused, specials)
    gross = [s.rate * max(0.0, s.amount - s.exempt) for s in specials]
    net = [s.rate * t for s, t in zip(specials, taxable, strict=True)]
    special_tax = sum(net)
    tax_112a = sum(t for s, t in zip(specials, net, strict=True) if s.section == "112A")

    rule = tt.rebate_rule(year, regime)
    tax_before = s_tax + special_tax
    rebate = _rebate(rule, total, slab_income, s_tax, tax_112a, tax_before)
    after = tax_before - rebate

    capped = tt.capped_sections(year)
    tax_capped = sum(t for s, t in zip(specials, net, strict=True) if s.section in capped)
    # The rebate only applies to small incomes, where there's no surcharge, so how it is split doesn't matter.
    tax_other = max(after - tax_capped, 0.0)
    sur, r_other, r_gains = _surcharge(year, regime, total, specials, tax_other, min(tax_capped, after))

    mr = 0.0
    if relief and sur > 0:
        thresholds = [t for t, _ in tt.surcharge_tiers(year, regime) if t < total]
        if thresholds:
            t = max(thresholds)
            s_in, sp_in = _reduce_to(t, slab_income, specials)
            at_t = _compute(year, person, s_in, sp_in, relief=False)
            ceiling = at_t.total / (1 + tt.cess_rate(year)) + (total - t)
            mr = max(0.0, after + sur - ceiling)
    cess = (after + sur - mr) * tt.cess_rate(year)
    return IncomeTax(regime, year, limit, total, slab_income, s_tax, sum(gross), used, special_tax, rebate,
                     rule.section if rule else "", sur, r_other, r_gains, mr, cess, after + sur - mr + cess)


@lru_cache(maxsize=4096)
def income_tax(year: int, person: Person, slab_income: float, specials: tuple[Special, ...] = ()) -> IncomeTax:
    """Tax on a year's income: `slab_income` at the slab rates plus the special-rate gains."""
    return _compute(year, person, slab_income, specials)
