"""The comparison engine, on made-up markets with simple, known growth."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from value_lens.india import compare as C
from value_lens.india import series as S
from value_lens.india import tax_tables as tt
from value_lens.india.tax import property_tax


def steady(start: str, end: str, first: float, monthly_growth: float) -> pd.Series:
    idx = pd.period_range(start, end, freq="M")
    return pd.Series(first * (1 + monthly_growth) ** np.arange(len(idx)), index=idx)


def market_data(**drop) -> S.MarketData:
    md = S.MarketData(
        india=steady("1970-01", "2026-06", 1.0, 0.01),
        developed=pd.Series(0.008, index=pd.period_range("1990-07", "2026-06", freq="M")),
        us=pd.Series(0.009, index=pd.period_range("1926-07", "2026-09", freq="M")),
        gold_usd=steady("1960-01", "2026-10", 35.0, 0.006),
        inr_usd=steady("1973-01", "2026-11", 8.0, 0.004),
        cpi=pd.Series({y: 100 * 1.07 ** (y - 2000) for y in range(1960, 2026)}),
    )
    for key in drop:
        setattr(md, key, None)
        md.errors[key] = "Couldn't reach it."
    return md


def land(**kw) -> C.PropertyInput:
    base = dict(kind=C.LAND, bought=date(1990, 3, 15), price=100_000, sold=date(2020, 6, 15), sale_price=2_500_000)
    base.update(kw)
    p = C.PropertyInput(**base)
    if "costs" not in kw:
        p.costs = C.estimate_costs(p.kind, p.price, p.sale_price)
    return p


def test_xirr_matches_a_simple_compound_rate():
    r = C.xirr([(date(2000, 1, 1), -100.0), (date(2010, 1, 1), 200.0)])
    assert r == pytest.approx(2 ** (1 / C.years_between(date(2000, 1, 1), date(2010, 1, 1))) - 1, abs=1e-6)
    assert C.xirr([(date(2000, 1, 1), -100.0)]) is None


def test_estimated_costs_and_property_flows():
    p = land()
    assert p.costs.stamp_registration == 7_000 and p.costs.buy_brokerage == 1_000 and p.costs.buy_legal == 500
    assert p.costs.sell_brokerage == 25_000 and p.costs.yearly_pct == 0.1
    flows = C.property_flows(p, p.sale_price)
    assert flows[0].amount == -108_500 and flows[0].label.startswith("Purchase")
    yearly = [f for f in flows if f.label == "Yearly costs"]
    assert len(yearly) == 30 and yearly[0].day == date(1991, 3, 15)
    # Yearly costs grow with the estimated value: 0.1% of the value path from 1 lakh to 25 lakh.
    assert -yearly[-1].amount == pytest.approx(0.001 * C.value_path(p, p.sale_price)(date(2020, 3, 15)))


def test_the_property_outcome_uses_the_tax_engine():
    p = land(costs=C.PropertyCosts(stamp_registration=7_000, sell_brokerage=25_000), unrecorded=20_000)
    md = market_data()
    cmp = C.compare(p, md)
    prop = cmp.property
    assert cmp.value_2001_estimated and cmp.value_2001 == pytest.approx(
        C.value_path(p, p.sale_price)(tt.BASE_2001))
    expected = property_tax(p.bought, p.sold, cost=107_000, sale_price=2_500_000, sale_costs=25_000,
                            value_2001=cmp.value_2001)
    assert prop.tax.tax == pytest.approx(expected.tax)
    assert prop.money_in == 127_000  # money outside the deed counts as money spent ...
    assert prop.kept == pytest.approx(2_475_000 - expected.tax)  # ... but not as a cost for tax
    assert prop.annual == pytest.approx(C.xirr([(p.bought, -127_000), (p.sold, prop.kept)]))
    assert prop.path.iloc[0] == pytest.approx(120_000, rel=0.01)
    assert prop.path.iloc[-1] == pytest.approx(2_500_000, rel=0.01)


def test_alternatives_get_the_same_money_on_the_same_days():
    p = land()
    cmp = C.compare(p, market_data())
    india, world, gold = cmp.alternatives
    assert [o.key for o in cmp.alternatives] == ["india", "world", "gold"]
    assert all(o.available for o in cmp.alternatives)
    assert india.money_in == world.money_in == gold.money_in == pytest.approx(cmp.property.money_in)
    # Indian shares sold in 2020: 10% above Rs 1 lakh on gains since 31 Jan 2018.
    assert india.tax.method.startswith("long-term at 10%")
    assert world.tax.method.startswith("long-term at 20% after indexation")
    assert gold.tax.method.startswith("long-term at 20% after indexation")
    # World shares in rupees grow by the fund's return and the rupee's fall.
    assert world.annual > india.annual * 0  # positive
    assert india.path is not None and len(india.path) == len(cmp.property.path)
    assert any("US shares stand in" in n for n in cmp.notes) and any("February 2004" in n for n in cmp.notes)
    assert any("40-60% more than abroad" in n for n in cmp.notes)
    assert cmp.inflation == pytest.approx(1.07 ** C.years_between(p.bought, p.sold), rel=0.02)
    assert india.real_annual < india.annual


def test_break_even_price_gives_the_same_money_after_tax():
    p = land()
    cmp = C.compare(p, market_data())
    for alt in cmp.alternatives:
        q = land(sale_price=alt.break_even)
        q.costs = p.costs  # same costs as entered
        assert C.property_kept(q, alt.break_even) == pytest.approx(
            C.simulate(next(m for m in C.markets(market_data(), C.Assumptions())[0] if m.key == alt.key),
                       C.property_flows(q, alt.break_even), q.sold, 0.0, 0.30).kept, rel=1e-5)


def test_no_sale_price_shows_alternatives_at_their_break_even():
    p = land(sale_price=0.0)
    p.costs = C.estimate_costs(C.LAND, p.price, 0.0)
    cmp = C.compare(p, market_data())
    assert cmp.property is None
    assert all(o.available and o.break_even > 0 for o in cmp.alternatives)


def test_missing_or_short_data_makes_an_alternative_unavailable():
    cmp = C.compare(land(), market_data(gold_usd=True))
    gold = cmp.alternatives[2]
    assert not gold.available and "Couldn't reach it" in gold.reason
    cmp = C.compare(land(sold=date(2026, 8, 15)), market_data())
    world = cmp.alternatives[1]
    assert not world.available and "ends in Jun 2026" in world.reason
    assert cmp.alternatives[2].available  # gold data runs to Oct 2026


def test_inputs_are_checked():
    with pytest.raises(C.InputError, match="after the purchase"):
        C.compare(land(sold=date(1989, 1, 1)), market_data())
    with pytest.raises(C.InputError, match="April 2004"):
        C.compare(land(sold=date(2003, 1, 1)), market_data())
    with pytest.raises(C.InputError, match="price in the sale deed"):
        C.compare(land(price=0), market_data())


def test_gold_costs_and_sales_tax_by_date():
    assert C.gold_sales_tax(date(2017, 6, 30)) == 0.01 and C.gold_sales_tax(date(2017, 7, 1)) == 0.03
    g = C.Gold(pd.Series(1000.0, index=pd.period_range("2018-01", "2018-12", freq="M")), C.Assumptions())
    units = g.buy(date(2018, 1, 10), 1_000_000)
    assert units == pytest.approx(1_000_000 / (1000 * 1.02 * 1.03))
    assert g.sell(date(2018, 12, 10), units) == pytest.approx(units * 1000 * 0.98)


def test_world_fund_pays_currency_costs_both_ways():
    idx = pd.period_range("2010-01", "2010-12", freq="M")
    w = C.WorldFund(pd.Series(1.0, index=idx), pd.Series(50.0, index=idx), C.Assumptions())
    units = w.buy(date(2010, 1, 5), 100_000)
    assert w.sell(date(2010, 12, 5), units) == pytest.approx(100_000 * 0.99 ** 2 * 0.999 ** 2)


def test_improvements_go_into_every_option_and_odd_dates_are_noted():
    p = land(improvements=[(date(2005, 1, 1), 300_000), (date(1985, 1, 1), 50_000)])
    p.costs = C.estimate_costs(C.LAND, p.price, p.sale_price)
    cmp = C.compare(p, market_data())
    assert any(f.label == "Improvement" and f.amount == -300_000 for f in cmp.flows)
    assert all(o.money_in == pytest.approx(cmp.property.money_in) for o in cmp.alternatives)
    assert any("before the purchase or after the sale" in n for n in cmp.notes)
    # For tax, the 2005 improvement is indexed from 2004-05 (CII 113).
    assert any(k == "Cost of improvements" and v == 300_000 for k, v in cmp.property.tax.lines)
