"""Property in India against the same money in Indian shares, world shares or gold.

Every rupee the property took (the price, money paid outside the deed, buying
costs, improvements, yearly running costs) is put into each alternative on the
same day. Everything is sold on the property's sale date, with selling costs
and Indian capital gains tax, so each option ends with the rupees you'd keep.

The cost and fee figures are assumptions you can change. Defaults (see
DEFAULTS and Assumptions) are typical figures, not data: change them to what
you actually paid.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from datetime import date

import pandas as pd

from . import series as S
from . import tax_tables as tt
from .income_tax import Person
from .tax import Lot, TaxResult, explain, lots_tax, property_tax  # noqa: F401  (explain: used by the page)

LAND, HOME = "land", "home"

# Typical costs, as % of the price (assumptions, not data).
DEFAULTS = {
    "stamp_registration": 7.0,  # stamp duty plus registration fee; most states charge 5-8% plus about 1%
    "buy_brokerage": 1.0,  # brokers usually take 1-2% from each side
    "buy_legal": 0.5,  # lawyer, title search, documents
    "sell_brokerage": 1.0,
    "sell_other": 0.0,
}
YEARLY_DEFAULT = {LAND: 0.1, HOME: 0.5}  # % of the property's value each year: tax, upkeep, maintenance


@dataclass
class PropertyCosts:
    """Rupee amounts, except yearly_pct (% of the estimated value, every year you own it)."""
    stamp_registration: float = 0.0
    buy_brokerage: float = 0.0
    buy_legal: float = 0.0
    sell_brokerage: float = 0.0
    sell_other: float = 0.0
    yearly_pct: float = 0.0

    @property
    def buying(self) -> float:
        return self.stamp_registration + self.buy_brokerage + self.buy_legal

    @property
    def selling(self) -> float:
        return self.sell_brokerage + self.sell_other


def estimate_costs(kind: str, price: float, sale_price: float) -> PropertyCosts:
    pct = DEFAULTS
    return PropertyCosts(
        stamp_registration=round(price * pct["stamp_registration"] / 100),
        buy_brokerage=round(price * pct["buy_brokerage"] / 100),
        buy_legal=round(price * pct["buy_legal"] / 100),
        sell_brokerage=round(sale_price * pct["sell_brokerage"] / 100),
        sell_other=round(sale_price * pct["sell_other"] / 100),
        yearly_pct=YEARLY_DEFAULT.get(kind, 0.5),
    )


@dataclass
class Assumptions:
    """Costs of the alternatives (as fractions). All can be changed on the page."""
    india_dividend_yield: float = 0.015  # Nifty 50's yield was about 1.2-1.3% in 2026 (NSE); 1.5% long-run guess
    india_fund_cost: float = 0.005  # yearly: fund expenses, higher in the early years
    india_buy_cost: float = 0.005  # entry load or brokerage, stamp duty, STT
    india_sell_cost: float = 0.001
    world_fx_cost: float = 0.01  # each way: the bank's exchange margin plus transfer fees
    world_broker_cost: float = 0.001  # each trade
    world_fund_cost: float = 0.005  # yearly: fund fee (~0.2%) and tax lost on dividends inside the fund (~0.3%)
    gold_premium: float = 0.02  # dealer's premium over the market price when you buy bars or coins
    gold_sell_discount: float = 0.02  # and the discount when you sell back


def gold_sales_tax(day: date) -> float:
    """GST of 3% on gold since 1 July 2017; before that, VAT of about 1% in most states."""
    return 0.03 if day >= date(2017, 7, 1) else 0.01


@dataclass
class PropertyInput:
    kind: str
    bought: date
    price: float  # in the sale deed
    sold: date
    sale_price: float = 0.0  # 0: not sold or not known
    unrecorded: float = 0.0  # paid outside the deed: money spent, but not a cost for tax
    costs: PropertyCosts = field(default_factory=PropertyCosts)
    improvements: list[tuple[date, float]] = field(default_factory=list)
    stamp_value: float | None = None  # government value on the sale date (section 50C)
    value_2001: float | None = None  # market value on 1 April 2001, if known
    person: Person = field(default_factory=Person)  # your other income, age and tax regime in the year of sale


@dataclass
class Flow:
    day: date
    amount: float  # negative: money put in; positive: money received
    label: str


PHRASES = {"property": "your property", "india": "Indian shares", "world": "world shares", "gold": "gold"}


@dataclass
class Outcome:
    key: str
    name: str
    available: bool = True
    reason: str = ""
    money_in: float = 0.0
    worth: float = 0.0  # value on the sale date after selling costs, before tax
    tax: TaxResult | None = None
    kept: float = 0.0  # after tax
    annual: float | None = None  # yearly return after costs and tax (money-weighted)
    real_annual: float | None = None  # ... after inflation
    break_even: float | None = None  # alternatives: the property sale price that would have matched
    path: pd.Series | None = None  # value before tax at each month (for the chart)
    notes: list[str] = field(default_factory=list)

    @property
    def profit(self) -> float:
        return self.kept - self.money_in

    @property
    def phrase(self) -> str:
        """The name inside a sentence: "world shares", "Indian shares"."""
        return PHRASES.get(self.key, self.name.lower())


@dataclass
class Comparison:
    property: Outcome | None
    alternatives: list[Outcome]
    flows: list[Flow]
    inflation: float | None  # prices rose this many times over the period
    inflation_estimated: bool
    value_2001: float | None  # the 1 April 2001 value used for tax
    value_2001_estimated: bool
    notes: list[str]


class InputError(ValueError):
    """The inputs can't be compared; the message says why."""


# ---------------------------------------------------------------- helpers

def xirr(flows: list[tuple[date, float]]) -> float | None:
    """Yearly rate that makes the flows' present value zero (like Excel's XIRR)."""
    if not flows or not any(a > 0 for _, a in flows) or not any(a < 0 for _, a in flows):
        return None
    t0 = min(d for d, _ in flows)
    pts = [((d - t0).days / 365.25, a) for d, a in flows]

    def npv(r: float) -> float:
        return sum(a / (1 + r) ** t for t, a in pts)

    lo, hi = -0.9999, 10.0
    f_lo, f_hi = npv(lo), npv(hi)
    if f_lo * f_hi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        f_mid = npv(mid)
        if (f_mid > 0) == (f_lo > 0):
            lo, f_lo = mid, f_mid
        else:
            hi = mid
        if hi - lo < 1e-9:
            break
    return (lo + hi) / 2


def add_years(d: date, years: int) -> date:
    return tt.add_months(d, 12 * years)


def years_between(a: date, b: date) -> float:
    return (b - a).days / 365.25


def _month(d: date) -> pd.Period:
    return pd.Period(year=d.year, month=d.month, freq="M")


def month_name(p: pd.Period) -> str:
    return p.strftime("%b %Y")


def value_path(p: PropertyInput, sale_price: float):
    """Estimated market value on any day: a steady rate of growth from the price paid to the sale price."""
    v0 = p.price + p.unrecorded
    v1 = sale_price if sale_price > 0 else v0
    span = max(years_between(p.bought, p.sold), 1e-9)

    def at(d: date) -> float:
        if v0 <= 0:
            return 0.0
        x = min(max(years_between(p.bought, d) / span, 0.0), 1.0)
        return v0 * (v1 / v0) ** x
    return at


def property_flows(p: PropertyInput, sale_price: float) -> list[Flow]:
    """The money the property took, day by day (all negative)."""
    flows = [Flow(p.bought, -(p.price + p.unrecorded + p.costs.buying), "Purchase, with buying costs")]
    for d, a in sorted(p.improvements):
        if a > 0 and p.bought <= d < p.sold:
            flows.append(Flow(d, -a, "Improvement"))
    if p.costs.yearly_pct > 0:
        at = value_path(p, sale_price)
        k = 1
        while (d := add_years(p.bought, k)) < p.sold:
            flows.append(Flow(d, -p.costs.yearly_pct / 100 * at(d), "Yearly costs"))
            k += 1
    return sorted(flows, key=lambda f: f.day)


# ---------------------------------------------------------------- the property

def _property_outcome(p: PropertyInput, sale_price: float, flows: list[Flow],
                      with_path: bool = False) -> tuple[Outcome, float | None, bool]:
    at = value_path(p, sale_price)
    value_2001, estimated = p.value_2001, False
    if p.bought < tt.BASE_2001 and not value_2001:
        value_2001, estimated = at(tt.BASE_2001), True
    value_1981 = at(tt.BASE_1981) if p.bought < tt.BASE_1981 else None
    improvements = [(d, a) for d, a in p.improvements if a > 0 and p.bought <= d < p.sold]
    tax = property_tax(p.bought, p.sold, cost=p.price + p.costs.buying, sale_price=sale_price,
                       sale_costs=p.costs.selling, improvements=improvements, stamp_value=p.stamp_value or None,
                       value_2001=value_2001 if p.bought < tt.BASE_2001 else None, value_1981=value_1981,
                       person=p.person)
    worth = sale_price - p.costs.selling
    kept = worth - tax.tax
    out = Outcome("property", "Your property", money_in=-sum(f.amount for f in flows), worth=worth, tax=tax,
                  kept=kept)
    out.annual = xirr([(f.day, f.amount) for f in flows] + [(p.sold, kept)])
    if with_path:
        months = pd.period_range(_month(p.bought), _month(p.sold), freq="M")
        out.path = pd.Series([at(date(m.year, m.month, 15)) for m in months], index=months.to_timestamp())
    return out, value_2001, estimated


def property_kept(p: PropertyInput, sale_price: float) -> float:
    return _property_outcome(p, sale_price, property_flows(p, sale_price))[0].kept


# ---------------------------------------------------------------- the alternatives

class Market:
    """Something to buy with rupees on a day and sell on another, month by month."""
    key = name = kind = ""
    phrase = ""  # the name inside a sentence: "world shares", "gold", "Indian shares"

    def __init__(self, prices: pd.Series):
        self.prices = prices.dropna()

    @property
    def first(self) -> pd.Period:
        return self.prices.index.min()

    @property
    def last(self) -> pd.Period:
        return self.prices.index.max()

    def price(self, d: date) -> float | None:
        v = self.prices.get(_month(d))
        return None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)

    def buy(self, d: date, rupees: float) -> float:  # units
        raise NotImplementedError

    def sell(self, d: date, units: float) -> float:  # rupees received after selling costs
        raise NotImplementedError

    def market_value(self, d: date, units: float) -> float | None:  # rupees, before costs
        px = self.price(d)
        return None if px is None else units * px


class IndianFund(Market):
    key, name, kind, phrase = "india", "Indian shares", tt.EQUITY, "Indian shares"

    def __init__(self, nav: pd.Series, a: Assumptions):
        super().__init__(nav)
        self.a = a

    def buy(self, d, rupees):
        return rupees * (1 - self.a.india_buy_cost) / self.price(d)

    def sell(self, d, units):
        return units * self.price(d) * (1 - self.a.india_sell_cost)


class WorldFund(Market):
    key, name, kind, phrase = "world", "World shares", tt.FOREIGN, "world shares"

    def __init__(self, nav_usd: pd.Series, inr_usd: pd.Series, a: Assumptions):
        both = pd.concat({"nav": nav_usd, "fx": inr_usd}, axis=1).dropna()
        super().__init__(both["nav"] * both["fx"])
        self.nav, self.fx, self.a = both["nav"], both["fx"], a

    def buy(self, d, rupees):
        m = _month(d)
        dollars = rupees * (1 - self.a.world_fx_cost) / self.fx[m]
        return dollars * (1 - self.a.world_broker_cost) / self.nav[m]

    def sell(self, d, units):
        m = _month(d)
        dollars = units * self.nav[m] * (1 - self.a.world_broker_cost)
        return dollars * self.fx[m] * (1 - self.a.world_fx_cost)


class Gold(Market):
    key, name, kind, phrase = "gold", "Gold", tt.GOLD, "gold"

    def __init__(self, price_10g: pd.Series, a: Assumptions):
        super().__init__(price_10g)
        self.a = a

    def buy(self, d, rupees):  # units of 10 grams
        return rupees / (self.price(d) * (1 + self.a.gold_premium) * (1 + gold_sales_tax(d)))

    def sell(self, d, units):
        return units * self.price(d) * (1 - self.a.gold_sell_discount)


def markets(md: S.MarketData, a: Assumptions) -> tuple[list[Market], dict[str, str], dict]:
    """The alternatives that have data, the ones that don't (with the reason), and facts for notes."""
    found: list[Market] = []
    missing: dict[str, str] = {}
    facts: dict = {}
    if md.india is not None and not md.india.empty:
        found.append(IndianFund(S.india_fund_nav(md.india, a.india_dividend_yield, a.india_fund_cost), a))
    else:
        missing["india"] = md.errors.get("india", "No data.")
    if md.developed is not None and not md.developed.empty and md.inr_usd is not None:
        nav, facts["us_until"] = S.world_fund_nav(md.developed, md.us, a.world_fund_cost)
        found.append(WorldFund(nav, md.inr_usd, a))
    else:
        missing["world"] = md.errors.get("world") or md.errors.get("inr_usd") or "No data."
    if md.gold_usd is not None and md.inr_usd is not None:
        found.append(Gold(S.gold_rupees(md.gold_usd, md.inr_usd), a))
    else:
        missing["gold"] = md.errors.get("gold_usd") or md.errors.get("inr_usd") or "No data."
    for m in [m for m in found if m.prices.empty]:  # e.g. the two sources share no months
        found.remove(m)
        missing[m.key] = "Its data couldn't be combined."
    return found, missing, facts


def simulate(m: Market, flows: list[Flow], sold: date, person: Person, with_path: bool = False) -> Outcome:
    out = Outcome(m.key, m.name, money_in=-sum(f.amount for f in flows))
    days = [f.day for f in flows] + [sold]
    gap = next((d for d in days if m.price(d) is None), None)
    if gap is not None:
        out.available = False
        if _month(gap) < m.first:
            out.reason = f"Its data starts in {month_name(m.first)}."
        elif _month(gap) > m.last:
            out.reason = f"Its data ends in {month_name(m.last)}. Pick an earlier sale date to include it."
        else:
            out.reason = f"No data for {gap:%b %Y}."
        return out
    lots: list[Lot] = []
    units_by_day: list[tuple[date, float]] = []
    for f in flows:
        units = m.buy(f.day, -f.amount)
        units_by_day.append((f.day, units))
        lot = Lot(f.day, -f.amount, m.sell(sold, units))
        if f.day < tt.BASE_2001:
            lot.fmv_2001 = m.market_value(tt.BASE_2001, units)
        if f.day < tt.BASE_1981:
            lot.fmv_1981 = m.market_value(tt.BASE_1981, units)
        if m.kind == tt.EQUITY and f.day <= tt.GRANDFATHER_DAY:
            lot.fmv_jan2018 = m.market_value(tt.GRANDFATHER_DAY, units)
        lots.append(lot)
    out.tax = lots_tax(m.kind, lots, sold, person)
    out.worth = sum(lot.proceeds for lot in lots)
    out.kept = out.worth - out.tax.tax
    out.annual = xirr([(f.day, f.amount) for f in flows] + [(sold, out.kept)])
    if with_path:
        months = pd.period_range(_month(flows[0].day), _month(sold), freq="M")
        values, held, i = [], 0.0, 0
        for mo in months:
            while i < len(units_by_day) and _month(units_by_day[i][0]) <= mo:
                held += units_by_day[i][1]
                i += 1
            values.append(m.sell(date(mo.year, mo.month, 15), held))
        out.path = pd.Series(values, index=months.to_timestamp())
    return out


def break_even(p: PropertyInput, m: Market) -> tuple[float | None, Outcome | None]:
    """The sale price at which the property would have left you as much as `m`, and m's outcome at that price."""
    def gap(s: float) -> tuple[float, Outcome]:
        flows = property_flows(p, s)
        alt = simulate(m, flows, p.sold, p.person)
        if not alt.available:
            raise LookupError
        return _property_outcome(p, s, flows)[0].kept - alt.kept, alt

    try:
        lo, hi = 0.0, max(p.price + p.unrecorded, 1.0) * 2
        g, alt = gap(hi)
        for _ in range(80):
            if g >= 0:
                break
            lo, hi = hi, hi * 2
            g, alt = gap(hi)
        else:
            return None, None
        for _ in range(100):
            mid = (lo + hi) / 2
            g, alt = gap(mid)
            if g >= 0:
                hi = mid
            else:
                lo = mid
            if hi - lo < max(1.0, hi * 1e-7):
                break
        return hi, gap(hi)[1]
    except LookupError:
        return None, None


# ---------------------------------------------------------------- everything together

def validate(p: PropertyInput) -> None:
    if p.price <= 0:
        raise InputError("Enter the price in the sale deed.")
    if p.sold <= p.bought:
        raise InputError("The sale date must come after the purchase date.")
    if p.sold < tt.EARLIEST_SALE:
        raise InputError("Sales before 1 April 2004 aren't covered: the tax rules before then were different.")
    if p.sold > date.today():
        raise InputError("The sale date can't be in the future. For a property you still own, use today's date "
                         "and an expected price.")


def compare(p: PropertyInput, md: S.MarketData, a: Assumptions | None = None) -> Comparison:
    validate(p)
    a = a or Assumptions()
    known = p.sale_price > 0
    flows = property_flows(p, p.sale_price)
    prop = None
    value_2001, estimated = None, False
    if known:
        prop, value_2001, estimated = _property_outcome(p, p.sale_price, flows, with_path=True)

    if not known:
        # Without a sale price the yearly costs can't be worked out (they follow the property's value), so the
        # alternatives get the price, buying costs and improvements. Break-even prices still include them.
        flows = property_flows(replace(p, costs=replace(p.costs, yearly_pct=0.0)), 0.0)
    found, missing, facts = markets(md, a)
    alts: list[Outcome] = []
    for m in found:
        out = simulate(m, flows, p.sold, p.person, with_path=True)
        out.break_even = break_even(p, m)[0] if out.available else None
        alts.append(out)
    names = {"india": IndianFund.name, "world": WorldFund.name, "gold": Gold.name}
    for key, why in missing.items():
        alts.append(Outcome(key, names[key], available=False, reason=f"Couldn't load its data. {why}"))
    order = {"india": 0, "world": 1, "gold": 2}
    alts.sort(key=lambda o: order[o.key])

    inflation, infl_est = S.cpi_ratio(md.cpi, p.bought, p.sold)
    years = years_between(p.bought, p.sold)
    if inflation and years > 0:
        yearly_inflation = inflation ** (1 / years) - 1
        for o in [prop, *alts]:
            if o is not None and o.available and o.annual is not None:
                o.real_annual = (1 + o.annual) / (1 + yearly_inflation) - 1

    notes = _notes(p, found, facts)
    return Comparison(prop, alts, flows, inflation, infl_est, value_2001, estimated, notes)


def _notes(p: PropertyInput, found: list[Market], facts: dict) -> list[str]:
    notes = []
    if any(a > 0 and not (p.bought <= d < p.sold) for d, a in p.improvements):
        notes.append("An improvement dated before the purchase or after the sale was left out.")
    keys = {m.key for m in found}
    us_until = facts.get("us_until")
    if "world" in keys and us_until is not None and _month(p.bought) <= us_until:
        notes.append(f"World shares: the data's developed-markets series starts in July 1990, so until "
                     f"{month_name(us_until)} US shares stand in for the world.")
    if "world" in keys and p.bought < date(2004, 2, 1):
        notes.append("World shares: Indian residents could invest abroad freely only from February 2004 "
                     "(Liberalised Remittance Scheme), so earlier dates are a what-if.")
    if "india" in keys and p.bought < date(2002, 1, 1):
        notes.append("Indian shares: index funds and ETFs became common in India only in the 2000s; before that, "
                     "read this as a broad basket of Indian shares.")
    if "gold" in keys and p.bought < date(1992, 4, 1):
        notes.append("Gold: until the early 1990s gold in India cost 40-60% more than abroad because imports "
                     "were restricted. The RBI's Mumbai prices used here include that premium, which later "
                     "mostly disappeared.")
    return notes


def with_costs(p: PropertyInput, costs: PropertyCosts) -> PropertyInput:
    return replace(p, costs=costs)


def property_tax_in(p: PropertyInput, regime: str) -> TaxResult | None:
    """The property's tax with the other regime, the rest unchanged (None without a sale price)."""
    if p.sale_price <= 0:
        return None
    q = replace(p, person=replace(p.person, regime=regime))
    return _property_outcome(q, p.sale_price, property_flows(q, p.sale_price))[0].tax
