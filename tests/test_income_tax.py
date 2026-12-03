"""Income tax on the whole income: hand-worked examples for the limit, slabs, rebate and surcharge."""

from datetime import date

import pytest

from value_lens.india import tax_tables as tt
from value_lens.india.income_tax import Person, Special, income_tax
from value_lens.india.tax import Lot, explain, lots_tax, property_tax

OLD, NEW = tt.OLD, tt.NEW


def tax(year, person, slab=0.0, *specials):
    return income_tax(year, person, slab, tuple(specials))


def test_tax_free_limits_by_year_age_and_regime():
    def limit(year, regime=OLD, age=45, woman=False):
        return tt.slab_bands(year, regime, age, woman)[0]

    assert limit(2004) == limit(2004, age=70) == limit(2004, woman=True) == 50_000
    assert (limit(2005), limit(2005, woman=True), limit(2005, age=65)) == (100_000, 135_000, 185_000)
    assert limit(2005, age=64) == 100_000  # senior citizens were 65 or older until 2010-11
    assert (limit(2008), limit(2008, woman=True), limit(2008, age=70)) == (150_000, 180_000, 225_000)
    assert (limit(2011, age=60), limit(2011, age=80), limit(2011, woman=True)) == (250_000, 500_000, 190_000)
    assert limit(2012, woman=True) == 200_000  # no separate limit for women from 2012-13
    assert (limit(2025), limit(2025, age=65), limit(2025, age=85)) == (250_000, 300_000, 500_000)
    assert limit(2019, NEW) == 250_000  # no new regime before 2020-21
    assert (limit(2020, NEW), limit(2023, NEW), limit(2025, NEW, age=85)) == (250_000, 300_000, 400_000)
    # Rates: 5% from 2017-18 between the limit and Rs 5 lakh; the senior band starts at its own limit.
    assert tt.slab_tax(500_000, tt.slab_bands(2017, OLD)[1]) == 12_500
    assert tt.slab_tax(250_000, tt.slab_bands(2005, OLD, age=70)[1]) == pytest.approx(13_000)  # 20% above 1.85L
    assert tt.slab_tax(1_200_000, tt.slab_bands(2025, NEW)[1]) == 60_000
    assert tt.slab_tax(1_000_000, tt.slab_bands(2024, NEW)[1]) == 50_000


def test_rebate_rules_by_year():
    assert tt.rebate_rule(2004, OLD).section == "88D" and tt.rebate_rule(2010, OLD) is None
    assert tt.rebate_rule(2013, OLD)[:2] == (500_000, 2_000) and tt.rebate_rule(2016, OLD)[:2] == (500_000, 5_000)
    assert tt.rebate_rule(2017, OLD)[:2] == (350_000, 2_500) and tt.rebate_rule(2025, OLD)[:2] == (500_000, 12_500)
    assert tt.rebate_rule(2021, NEW)[:2] == (500_000, 12_500)
    assert tt.rebate_rule(2023, NEW)[:3] == (700_000, 25_000, True)
    assert tt.rebate_rule(2026, NEW) == tt.RebateRule(1_200_000, 60_000, True, True, "87A")


def test_no_other_income_new_regime_2025():
    # Rs 10 lakh property gain at 12.5%: Rs 4 lakh is under the tax-free limit; no rebate on special rates.
    r = tax(2025, Person(), 0, Special(1_000_000, 0.125, "112"))
    assert r.limit_used_on_gains == 400_000 and r.rebate == 0 and r.total == pytest.approx(78_000)


def test_senior_citizen_with_no_other_income():
    senior_old = Person(age=65, regime=OLD)
    # Old regime: Rs 3 lakh limit, then the Rs 12,500 rebate while total income is Rs 5 lakh or less.
    assert tax(2025, senior_old, 0, Special(400_000, 0.125, "112")).total == 0
    assert tax(2025, senior_old, 0, Special(500_000, 0.125, "112")).total == pytest.approx(13_000)
    assert tax(2025, senior_old, 0, Special(600_000, 0.125, "112")).total == pytest.approx(39_000)  # rebate gone
    # Over 80: a Rs 5 lakh limit.
    assert tax(2025, Person(age=85, regime=OLD), 0, Special(500_000, 0.125, "112")).total == 0
    # New regime: Rs 4 lakh for everyone, and no rebate on capital gains taxed at special rates.
    assert tax(2025, Person(age=65), 0, Special(400_000, 0.125, "112")).total == 0
    assert tax(2025, Person(age=65), 0, Special(500_000, 0.125, "112")).total == pytest.approx(13_000)


def test_rebate_in_the_new_regime_2023_to_2025():
    # 2023-24: the Rs 25,000 rebate, up to Rs 7 lakh of total income, also covered gains taxed at 20%.
    assert tax(2023, Person(), 0, Special(700_000, 0.20, "112")).total == pytest.approx(57_200)
    assert tax(2024, Person(), 500_000, Special(190_000, 0.20, "111A")).total == pytest.approx(23_920)
    # Never against tax on section 112A gains.
    r = tax(2023, Person(), 0, Special(700_000, 0.10, "112A", 100_000))
    assert r.rebate == 0 and r.special_tax == pytest.approx(30_000)
    # 2025-26: Rs 12 lakh of slab income is tax-free, with marginal relief just above it.
    assert tax(2025, Person(), 1_200_000).total == 0
    assert tax(2025, Person(), 1_210_000).total == pytest.approx(10_400)  # tax capped at the Rs 10,000 above


def test_unused_limit_goes_to_the_highest_rate_and_above_the_112a_exemption():
    r = tax(2025, Person(), 0, Special(400_000, 0.125, "112A", 125_000), Special(10_000, 0.20, "111A"))
    assert r.limit_used_on_gains == 285_000 and r.special_tax == 0 and r.total == 0


def test_surcharge_caps_tiers_and_marginal_relief():
    # New regime 2025-26: 25% at most; 15% on capital gains.
    r = tax(2025, Person(), 30_000_000, Special(10_000_000, 0.125, "112"))
    assert (r.surcharge_rate_other, r.surcharge_rate_gains) == (0.25, 0.15)
    # 2019-21: the 25% and 37% tiers look at income without 111A/112A gains, so here it's 15% on all.
    r = tax(2020, Person(regime=OLD), 15_000_000, Special(10_000_000, 0.10, "112A", 100_000))
    assert (r.surcharge_rate_other, r.surcharge_rate_gains) == (0.15, 0.15)
    # ... but a property gain (section 112) wasn't capped until 2022-23.
    assert tax(2020, Person(regime=OLD), 15_000_000, Special(10_000_000, 0.20, "112")).surcharge_rate_gains == 0.25
    # Marginal relief: Rs 49 lakh of other income plus a Rs 2 lakh gain. Tax and surcharge may exceed the tax on
    # Rs 50 lakh by no more than the Rs 1 lakh above it.
    base = tax(2025, Person(), 4_900_000)
    w = tax(2025, Person(), 4_900_000, Special(200_000, 0.125, "112"))
    assert base.total == pytest.approx(1_092_000) and w.relief == pytest.approx(37_500)
    assert w.total == pytest.approx(1_190_800)


def test_old_years():
    assert tax(2004, Person(), 100_000).total == 0  # section 88D: no tax up to Rs 1 lakh in 2004-05
    assert tax(2005, Person(woman=True), 135_000).total == 0 and tax(2005, Person(age=66), 185_000).total == 0
    assert tax(2017, Person(regime=OLD), 300_000).total == 0  # Rs 2,500 rebate up to Rs 3.5 lakh
    assert tax(2015, Person(regime=OLD), 20_000_000).surcharge_rate_other == 0.12


def test_property_tax_is_the_difference_the_sale_makes():
    # Old regime, 70 years old, no other income: a Rs 5 lakh gain sold in 2025-26.
    r = property_tax(date(2024, 8, 1), date(2026, 9, 1), cost=1_000_000, sale_price=1_500_000,
                     person=Person(age=70, regime=OLD))
    assert r.base_tax == pytest.approx(62_500) and r.limit_saving == pytest.approx(37_500)
    assert r.rebate == pytest.approx(12_500) and r.tax == pytest.approx(13_000)
    topics = dict(explain(r))
    assert "for a senior citizen in the old regime" in topics["Tax-free limit"]
    assert topics["Slab rates"].startswith("Not used") and "₹12,500 off" in topics["Rebate"]
    assert any("Income-tax Act, 2025" in n for n in r.notes)
    # The same with Rs 10 lakh of other income: no limit left, no rebate.
    r2 = property_tax(date(2024, 8, 1), date(2026, 9, 1), cost=1_000_000, sale_price=1_500_000,
                      person=Person(other_income=1_000_000, age=70, regime=OLD))
    assert r2.tax == pytest.approx(65_000) and "uses all of it" in dict(explain(r2))["Tax-free limit"]


def test_short_term_gain_takes_the_rebate_away():
    # New regime 2025-26: Rs 6 lakh of other income is tax-free on its own (rebate); a Rs 10 lakh short-term
    # gain is taxed at 5-15% on top, and the rebate is lost.
    r = property_tax(date(2025, 1, 1), date(2025, 10, 1), cost=4_000_000, sale_price=5_000_000,
                     person=Person(other_income=600_000))
    assert r.slab_gain == 1_000_000 and r.rebate == pytest.approx(-10_000)
    assert r.tax == pytest.approx((110_000 + 10_000) * 1.04)
    assert "5% to 15%" in dict(explain(r))["Slab rates"]


def test_alternatives_use_the_same_person():
    lots = [Lot(date(2020, 1, 1), 500_000, 900_000), Lot(date(2025, 6, 1), 100_000, 110_000)]
    assert lots_tax(tt.EQUITY, lots, date(2025, 10, 1), Person()).tax == 0  # all under the Rs 4 lakh limit
    paid = lots_tax(tt.EQUITY, lots, date(2025, 10, 1), Person(other_income=1_000_000))
    assert paid.tax == pytest.approx((0.125 * 275_000 + 0.20 * 10_000) * 1.04)


def test_working_shows_the_taxable_gain_after_the_limit():
    # Aged 80, old regime, no other income: Rs 5 lakh of the gain is tax-free and the rest is taxed.
    r = property_tax(date(1990, 3, 15), date(2026, 6, 15), cost=1_000, sale_price=20_000_000, sale_costs=200_000,
                     value_2001=20_000, person=Person(age=80, regime=OLD))
    lines = dict(r.lines)
    gain = 19_800_000 - 20_000
    assert lines["Less: tax-free limit your other income leaves unused"] == -500_000
    assert lines["Taxable gain"] == pytest.approx(gain - 500_000)
    assert lines["Tax at 12.5%"] == pytest.approx(0.125 * (gain - 500_000))
    assert "You pay the lower of the two (Budget 2024 option): 12.5% without indexation" in lines
    assert r.tax == pytest.approx(0.125 * (gain - 500_000) * 1.15 * 1.04)
    # With the limit used up by other income, the working stays as before: no limit lines.
    r2 = property_tax(date(1990, 3, 15), date(2026, 6, 15), cost=1_000, sale_price=20_000_000, sale_costs=200_000,
                      value_2001=20_000, person=Person(other_income=600_000, age=80, regime=OLD))
    assert "Taxable gain" not in dict(r2.lines)
