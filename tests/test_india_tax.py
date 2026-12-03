"""Indian capital gains tax: hand-worked examples for each rule and each era."""

from datetime import date

import pytest

from value_lens.india import tax_tables as tt
from value_lens.india.income_tax import Person
from value_lens.india.tax import Lot, lots_tax, property_tax

# Other income above the tax-free limit, too high for the rebate and too low for surcharge: the gain alone decides.
PAYS = Person(other_income=600_000, regime=tt.OLD)


def test_cii_tables_match_the_official_figures():
    assert tt.CII_2001[2001] == 100 and tt.CII_2001[2017] == 272 and tt.CII_2001[2024] == 363
    assert tt.CII_2001[2025] == 376 and tt.CII_2001[2026] == 384  # Notification 85/2026
    assert tt.CII_1981[1981] == 100 and tt.CII_1981[1990] == 182 and tt.CII_1981[2016] == 1125
    assert list(tt.CII_2001) == list(range(2001, 2027)) and list(tt.CII_1981) == list(range(1981, 2017))
    assert tt.cii(2030) == (384, False)  # not notified yet: the latest is used and flagged


def test_financial_year_and_holding_periods():
    assert tt.fy(date(2021, 1, 15)) == 2020 and tt.fy(date(2021, 4, 1)) == 2021
    assert tt.fy_label(2024) == "2024-25" and tt.fy_label(1999) == "1999-00"
    # Property: more than 36 months before April 2017, more than 24 after.
    assert not tt.is_long_term(tt.PROPERTY, date(2014, 1, 10), date(2016, 6, 1))
    assert tt.is_long_term(tt.PROPERTY, date(2015, 6, 1), date(2017, 6, 2))
    assert not tt.is_long_term(tt.PROPERTY, date(2015, 6, 1), date(2017, 6, 1))  # exactly 24 months: short
    # Gold: 36 months until 22 Jul 2024, then 24.
    assert not tt.is_long_term(tt.GOLD, date(2022, 1, 1), date(2024, 7, 22))
    assert tt.is_long_term(tt.GOLD, date(2022, 1, 1), date(2024, 7, 23))
    # Foreign shares: 24 months from April 2016. Listed Indian equity: 12 months.
    assert tt.is_long_term(tt.FOREIGN, date(2014, 1, 1), date(2016, 4, 2))
    assert tt.is_long_term(tt.EQUITY, date(2020, 1, 1), date(2021, 1, 2))
    assert tt.add_months(date(2020, 1, 31), 1) == date(2020, 2, 29)


def test_surcharge_and_cess_by_year():
    assert tt.cess_rate(2005) == 0.02 and tt.cess_rate(2010) == 0.03 and tt.cess_rate(2020) == 0.04

    def rate(year, income, regime=tt.OLD):
        return tt.tier_rate(tt.surcharge_tiers(year, regime), income)

    assert rate(2004, 9e5) == 0.10  # above Rs 8.5 lakh in 2004-05
    assert rate(2006, 2e6) == 0.10  # above Rs 10 lakh, 2005-06 to 2008-09
    assert rate(2010, 5e7) == 0.0  # none for individuals 2009-10 to 2012-13
    assert rate(2015, 2e7) == 0.12 and rate(2016, 2e7) == 0.15
    assert rate(2018, 6e6) == 0.10 and rate(2020, 6e7) == 0.37
    assert rate(2023, 6e7, tt.NEW) == 0.25  # the new regime stops at 25% from 2023-24
    assert tt.capped_sections(2018) == set() and tt.capped_sections(2020) == {"111A", "112A"}
    assert tt.capped_sections(2022) == {"111A", "112", "112A"}


def test_property_20_percent_with_indexation():
    # Bought Jun 2005 for Rs 10 lakh (with costs), sold Jun 2020 for 50 lakh with Rs 50,000 brokerage.
    r = property_tax(date(2005, 6, 1), date(2020, 6, 15), cost=1_000_000, sale_price=5_000_000, sale_costs=50_000,
                     person=PAYS)
    indexed_cost = 1_000_000 * 301 / 117
    assert r.term == "long-term" and r.method == "20% of the gain after indexation"
    assert r.base_tax == pytest.approx(0.20 * (4_950_000 - indexed_cost))
    assert r.surcharge == 0 and r.cess == pytest.approx(0.04 * r.base_tax)
    assert r.tax == pytest.approx(494_488.89, abs=0.01)


def test_property_after_budget_2024_pays_the_lower_of_two():
    # Same property sold in Aug 2024: 20% indexed (3,69,487) beats 12.5% plain (4,93,750).
    r = property_tax(date(2005, 6, 1), date(2024, 8, 15), cost=1_000_000, sale_price=5_000_000, sale_costs=50_000,
                     person=PAYS)
    assert r.base_tax == pytest.approx(0.20 * (4_950_000 - 1_000_000 * 363 / 117))
    assert "lower than 12.5%" in r.method
    assert r.tax == pytest.approx(384_266.67, abs=0.01)
    # Bought in 2016 instead: indexation helps less, so 12.5% without it is lower.
    r2 = property_tax(date(2016, 6, 1), date(2024, 8, 15), cost=1_000_000, sale_price=5_000_000)
    assert r2.base_tax == pytest.approx(0.125 * 4_000_000) and r2.method.startswith("12.5% without")
    # Bought after 23 Jul 2024: no choice.
    r3 = property_tax(date(2024, 8, 1), date(2026, 9, 1), cost=1_000_000, sale_price=2_000_000)
    assert r3.method == "12.5% of the gain without indexation" and r3.base_tax == pytest.approx(125_000)


def test_property_bought_before_2001_uses_its_2001_value():
    r = property_tax(date(1990, 3, 1), date(2020, 6, 1), cost=100_000, sale_price=5_000_000, sale_costs=50_000,
                     value_2001=300_000, person=PAYS)
    assert r.base_tax == pytest.approx(0.20 * (4_950_000 - 300_000 * 301 / 100))
    assert r.tax == pytest.approx(841_776.0)
    # A 2001 value below the price paid: the price paid is used, still indexed from 2001-02.
    low = property_tax(date(1990, 3, 1), date(2020, 6, 1), cost=100_000, sale_price=5_000_000, value_2001=50_000)
    assert low.base_tax == pytest.approx(0.20 * (5_000_000 - 100_000 * 301 / 100))


def test_property_sold_before_april_2017_uses_the_1981_series():
    r = property_tax(date(1980, 3, 1), date(2010, 6, 1), cost=50_000, sale_price=2_000_000, value_1981=60_000,
                     person=PAYS)
    assert r.base_tax == pytest.approx(0.20 * (2_000_000 - 60_000 * 711 / 100))
    assert r.surcharge == 0 and r.cess == pytest.approx(0.03 * r.base_tax)
    assert r.tax == pytest.approx(324_120.40)


def test_property_short_term_surcharge_50c_and_improvements():
    # Short-term: the gain sits on top of Rs 10 lakh of other income, all of it in the 30% band.
    st = property_tax(date(2019, 1, 1), date(2020, 6, 1), cost=4_000_000, sale_price=5_000_000,
                      person=Person(other_income=1_000_000, regime=tt.OLD))
    assert st.term == "short-term" and st.base_tax == pytest.approx(300_000) and st.slab_gain == 1_000_000
    # Section 50C: a stamp duty value more than 10% above the price replaces it (from 2020-21).
    r = property_tax(date(2010, 1, 1), date(2021, 6, 1), cost=1_000_000, sale_price=5_000_000, stamp_value=5_400_000)
    assert r.lines[0][1] == 5_000_000  # within 10%: the price stands
    r = property_tax(date(2010, 1, 1), date(2021, 6, 1), cost=1_000_000, sale_price=5_000_000, stamp_value=6_000_000)
    assert r.lines[0][1] == 6_000_000 and "50C" in r.notes[0]
    # Improvements are indexed from their own year; ones before 2001 fold into the 2001 value.
    r = property_tax(date(1995, 1, 1), date(2020, 6, 1), cost=100_000, sale_price=5_000_000, value_2001=400_000,
                     improvements=[(date(1998, 1, 1), 200_000), (date(2010, 6, 1), 500_000)])
    expected = 5_000_000 - 400_000 * 301 / 100 - 500_000 * 301 / 167
    assert r.base_tax == pytest.approx(0.20 * expected)
    assert any("aren't counted separately" in n for n in r.notes)
    # A big gain: 15% surcharge above Rs 1 crore of total income in 2023-24.
    # It also brings surcharge onto the Rs 32,500 tax on the other Rs 6 lakh.
    big = property_tax(date(2005, 6, 1), date(2023, 6, 1), cost=1_000_000, sale_price=30_000_000, person=PAYS)
    assert big.with_sale.surcharge_rate_gains == 0.15
    assert big.surcharge == pytest.approx(0.15 * (big.base_tax + 32_500))


def test_gold_and_foreign_fund_rules():
    lots = [Lot(date(2010, 5, 1), 100_000, 400_000), Lot(date(2019, 5, 1), 10_000, 12_000)]
    # Sold Jun 2020: the 2019 lot is short-term (36 months for gold before Budget 2024).
    r = lots_tax(tt.GOLD, lots, date(2020, 6, 1), Person(other_income=1_000_000, regime=tt.OLD))
    assert r.term == "both"
    assert r.base_tax == pytest.approx(0.20 * (400_000 - 100_000 * 301 / 167) + 0.30 * 2_000)
    # After Budget 2024: 12.5% without indexation, 24 months.
    r = lots_tax(tt.GOLD, lots, date(2024, 9, 1))
    assert r.term == "long-term" and r.base_tax == pytest.approx(0.125 * (300_000 + 2_000))
    # Bought before 2001: its value on 1 Apr 2001 counts as cost if higher.
    old = [Lot(date(1990, 3, 1), 100_000, 2_000_000, fmv_2001=150_000)]
    r = lots_tax(tt.FOREIGN, old, date(2020, 6, 1))
    assert r.base_tax == pytest.approx(0.20 * (2_000_000 - 150_000 * 301 / 100))
    r = lots_tax(tt.FOREIGN, old, date(2025, 6, 1))
    assert r.base_tax == pytest.approx(0.125 * (2_000_000 - 150_000))


def test_indian_equity_fund_rules_by_era():
    lot = [Lot(date(2005, 1, 1), 100_000, 500_000, fmv_jan2018=450_000)]
    assert lots_tax(tt.EQUITY, lot, date(2015, 6, 1)).tax == 0  # exempt under section 10(38)
    # 2019: 10% above Rs 1 lakh, cost = value on 31 Jan 2018 (lower than the sale value).
    r = lots_tax(tt.EQUITY, lot, date(2019, 6, 1))
    assert r.base_tax == 0  # a Rs 50,000 gain over the 31 Jan 2018 value: under the Rs 1 lakh exemption
    lot = [Lot(date(2005, 1, 1), 100_000, 900_000, fmv_jan2018=450_000)]
    r = lots_tax(tt.EQUITY, lot, date(2019, 6, 1))
    assert r.base_tax == pytest.approx(0.10 * (900_000 - 450_000 - 100_000))
    # After Budget 2024: 12.5% above Rs 1.25 lakh. Short-term: 15%, then 20%.
    r = lots_tax(tt.EQUITY, lot, date(2025, 1, 1))
    assert r.base_tax == pytest.approx(0.125 * (900_000 - 450_000 - 125_000))
    st = [Lot(date(2025, 1, 1), 100_000, 120_000)]
    assert lots_tax(tt.EQUITY, st, date(2025, 6, 1)).base_tax == pytest.approx(4_000)
    st_old = [Lot(date(2006, 1, 1), 100_000, 120_000)]
    assert lots_tax(tt.EQUITY, st_old, date(2006, 6, 1)).base_tax == pytest.approx(2_000)  # 10% before Apr 2008
    # Before 1 Oct 2004: the lower of 10% plain and 20% indexed.
    pre = [Lot(date(1995, 6, 1), 100_000, 400_000, fmv_1981=None)]
    r = lots_tax(tt.EQUITY, pre, date(2004, 6, 1))
    assert r.base_tax == pytest.approx(min(0.10 * 300_000, 0.20 * (400_000 - 100_000 * 480 / 281)))


def test_a_loss_is_not_taxed_and_short_losses_offset_long_gains():
    r = property_tax(date(2010, 1, 1), date(2020, 1, 1), cost=5_000_000, sale_price=4_000_000)
    assert r.tax == 0
    lots = [Lot(date(2010, 1, 1), 100_000, 300_000), Lot(date(2019, 1, 1), 100_000, 50_000)]
    r = lots_tax(tt.GOLD, lots, date(2020, 6, 1))
    assert r.base_tax == pytest.approx(0.20 * (300_000 - 100_000 * 301 / 148 - 50_000))
