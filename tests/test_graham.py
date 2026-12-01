import pandas as pd

from value_lens.analysis import analyze
from value_lens.analysis.graham import FAIL, NA, PASS, coverage_warning, dividend_streak
from value_lens.data.demo import load_demo
from value_lens.data.models import ANNUAL_COLUMNS, CompanyData


def company(eps, start_year=2016, price=50.0, dividends=None, **latest):
    idx = pd.DatetimeIndex([pd.Timestamp(f"{start_year + i}-12-31") for i in range(len(eps))])
    annual = pd.DataFrame(index=idx, columns=ANNUAL_COLUMNS, dtype="float64")
    annual["eps"] = eps
    annual["shares"] = 100.0
    annual["revenue"] = 2e9
    for k, v in latest.items():
        annual.loc[idx[-1], k] = v
    prices = pd.Series([price, price], index=pd.to_datetime(["2005-01-03", "2026-11-13"]))
    return CompanyData(
        ticker="TEST", name="Test", currency="USD", annual=annual, prices=prices,
        dividends=dividends if dividends is not None else pd.Series(dtype="float64"),
        splits=pd.Series(dtype="float64"), first_trade=prices.index[0], shares_outstanding=100.0,
    )


def by_key(a):
    return {c.key: c for c in a.checks + a.context}


def test_coverage_warning_only_when_short():
    assert coverage_warning(10, 10) is None
    assert "5 of the 10" in coverage_warning(5, 10)


def test_short_history_still_calculates_with_warning():
    a = analyze(company([1, 1.1, 1.2, 1.3, 1.5]))
    stab = by_key(a)["stability"]
    assert stab.status == PASS
    assert stab.years_used == 5 and stab.warning


def test_loss_year_fails_stability():
    a = analyze(company([1, 1.1, -0.2, 1.3, 1.5, 1.6, 1.7, 1.8, 1.9, 2.0]))
    stab = by_key(a)["stability"]
    assert stab.status == FAIL and "2018" in stab.value
    assert stab.warning is None


def test_growth_one_third_rule():
    # 3-year averages: start 1.0, end 1.4 -> +40%
    a = analyze(company([1, 1, 1, 1.1, 1.2, 1.2, 1.3, 1.4, 1.4, 1.4]))
    assert by_key(a)["growth"].status == PASS
    # start 1.0, end 1.2 -> +20%
    a = analyze(company([1, 1, 1, 1, 1, 1, 1.1, 1.2, 1.2, 1.2]))
    assert by_key(a)["growth"].status == FAIL


def test_moderate_pe_uses_three_year_average():
    a = analyze(company([1, 1, 1, 1, 1, 1, 1, 3, 3, 3], price=44.0))  # 44 / 3 = 14.7
    assert by_key(a)["pe"].status == PASS
    a = analyze(company([1, 1, 1, 1, 1, 1, 1, 3, 3, 3], price=46.0))  # 15.3
    assert by_key(a)["pe"].status == FAIL


def test_price_to_assets_either_rule():
    # P/B 2.0 but P/E 10 -> product 20 <= 22.5 -> pass
    a = analyze(company([5] * 10, price=50.0, equity=2500.0))
    assert by_key(a)["pb"].status == PASS
    assert abs(a.valuation.graham_number - (22.5 * 5 * 25) ** 0.5) < 1e-9


def test_financial_condition_na_for_banks():
    a = analyze(company([2] * 10))
    assert by_key(a)["condition"].status == NA


def test_financial_condition_debt_rule():
    a = analyze(company([2] * 10, current_assets=300.0, current_liabilities=100.0, lt_debt=250.0))
    assert by_key(a)["condition"].status == FAIL  # ratio 3 but debt 250 > 200
    a = analyze(company([2] * 10, current_assets=300.0, current_liabilities=100.0, lt_debt=150.0))
    assert by_key(a)["condition"].status == PASS


def test_dividend_streak_counts_back_from_last_paid_year():
    d = pd.Series(1.0, index=pd.to_datetime([f"{y}-06-01" for y in range(2000, 2026)]))
    assert dividend_streak(d, pd.Timestamp("2026-03-01")) == 26  # 2026 not paid yet
    gap = d.drop(pd.Timestamp("2010-06-01"))
    assert dividend_streak(gap, pd.Timestamp("2026-03-01")) == 15


def test_demo_companies_run():
    for t in ("DEMO", "NEWCO"):
        a = analyze(load_demo(t))
        assert a.scored_total == 7
    newco = by_key(analyze(load_demo("NEWCO")))
    assert newco["ipo"].status == FAIL
    assert newco["stability"].warning


def test_verdict_bands():
    from value_lens.analysis.graham import Valuation
    from value_lens.analysis.verdict import verdict

    assert verdict(Valuation(price=80, graham_number=100)).code == "undervalued"
    assert verdict(Valuation(price=110, graham_number=100)).code == "fair"
    assert verdict(Valuation(price=120, graham_number=100)).code == "overvalued"
    assert verdict(Valuation(price=120, graham_number=None)).code == "unknown"


JNJ_YEAR_ENDS = ["2008-12-28", "2010-01-03", "2011-01-02", "2012-01-01", "2012-12-30", "2013-12-29",
                 "2014-12-28", "2016-01-03", "2017-01-01", "2017-12-31", "2018-12-30", "2019-12-29",
                 "2021-01-03", "2022-01-02", "2023-01-01", "2023-12-31", "2024-12-29", "2025-12-28"]


def test_52_53_week_years_get_one_label_each():
    from value_lens.data.models import fiscal_labels

    labels = fiscal_labels(pd.to_datetime(JNJ_YEAR_ENDS))
    assert len(set(labels)) == len(labels)
    assert labels[:3] == ["2008", "2009", "2010"]  # 3 Jan 2010 closes fiscal 2009
    assert labels[-4:] == ["2022", "2023", "2024", "2025"]


def test_changed_year_end_still_gives_unique_labels():
    from value_lens.data.models import fiscal_labels

    labels = fiscal_labels(pd.to_datetime(["2020-06-30", "2020-12-31", "2021-12-31"]))
    assert labels == ["2020 (Jun)", "2020 (Dec)", "2021"]


def test_european_demo_uses_euros():
    a = analyze(load_demo("NWM"), min_revenue=800e6)
    size = by_key(a)["size"]
    assert size.value.startswith("€") and "about $800 M" in size.rule


def test_no_annual_figures_does_not_crash():
    from value_lens.data.models import ANNUAL_COLUMNS

    cd = load_demo("NWM")
    cd.annual = pd.DataFrame(columns=ANNUAL_COLUMNS, dtype="float64")
    a = analyze(cd)
    assert by_key(a)["stability"].status == NA



# ------------------------------------------------------------------ enterprising investor (Ch. 15)

def _ent(cd):
    a = analyze(cd)
    return a, {c.key: c for c in a.enterprising}


def test_enterprising_tests_on_demo_company():
    from value_lens.data.demo import load_demo

    a, c = _ent(load_demo("DEMO"))
    assert a.enterprising_total == 5 and a.enterprising_score == 4
    assert [k for k in c] == ["e_condition", "e_stability", "e_dividend", "e_growth", "e_price"]
    assert all(x.source == "Ch. 15" for x in a.enterprising)
    assert c["e_price"].status == "fail" and "231% of net tangible assets" in c["e_price"].value
    assert a.score == 5  # the defensive score is unchanged


def test_enterprising_rules_at_their_limits():
    from value_lens.analysis.graham import (_ent_earnings_growth, _ent_financial_condition,
                                            _ent_price_to_tangible_assets, Valuation)

    row = pd.Series({"current_assets": 150.0, "current_liabilities": 100.0, "lt_debt": 55.0})
    assert _ent_financial_condition(row, 2025).status == "pass"  # 1.5x, debt exactly 110% of 50
    assert _ent_financial_condition(row.replace(55.0, 56.0), 2025).status == "fail"
    assert _ent_financial_condition(pd.Series({"current_assets": 149.0, "current_liabilities": 100.0,
                                               "lt_debt": 0.0}), 2025).status == "fail"
    eps = pd.Series([2.0, 1.0, -0.5, 1.5, 1.8, 2.1], index=pd.to_datetime([f"{y}-12-31" for y in range(2020, 2026)]))
    growth = _ent_earnings_growth(eps)
    assert growth.status == "pass" and "FY2025 vs 2.00 in FY2020" in growth.value and growth.warning is None
    assert _ent_earnings_growth(eps.replace(2.1, 2.0)).status == "fail"  # equal isn't higher
    assert _ent_price_to_tangible_assets(Valuation(price=11.9, tangible_bvps=10.0)).status == "pass"
    assert _ent_price_to_tangible_assets(Valuation(price=12.0, tangible_bvps=10.0)).status == "fail"
    assert _ent_price_to_tangible_assets(Valuation(price=5.0, tangible_bvps=-1.0)).status == "fail"


def test_enterprising_handles_banks_and_short_history():
    from value_lens.analysis.graham import _ent_earnings_growth, _ent_financial_condition

    assert _ent_financial_condition(pd.Series({"lt_debt": 5.0}), 2025).status == "na"
    short = pd.Series([1.0, 1.5, 2.0], index=pd.to_datetime(["2023-12-31", "2024-12-31", "2025-12-31"]))
    check = _ent_earnings_growth(short)
    assert check.status == "pass" and check.warning  # compared with the earliest year there is
