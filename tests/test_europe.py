"""European data path, tested on real responses saved from GLEIF, filings.xbrl.org,
SEC (20-F filers) and Yahoo Finance (tests/fixtures/europe_probe.json)."""

import json
from pathlib import Path

import pandas as pd
import pytest

from value_lens import config
from value_lens.analysis import analyze
from value_lens.data import DataError, edgar, europe, fx, loader, manual, market
from value_lens.portfolio import resolve

FIX = json.loads((Path(__file__).parent / "fixtures" / "europe_probe.json").read_text())
NOVO, ASML, NESTLE = "DK0062498333", "NL0010273215", "CH0038863350"


def esef_frame(isin):
    f = FIX[isin]
    attrs = next(a for a in f["filings"] if a.get("json_url") and a["json_url"] in f["report_url"])
    facts = europe.keep_useful_facts(f["facts"])
    cf = europe.esef_to_companyfacts([(attrs, facts)])
    cur = edgar.reporting_currency(cf, "ifrs-full")
    return edgar.parse_company_facts(cf, "ifrs-full", cur), cur, cf


# ------------------------------------------------------------------ ESEF (EU annual reports)

def test_breakdowns_are_dropped_and_totals_kept():
    facts = europe.keep_useful_facts(FIX[ASML]["facts"])
    equity = [f for f in facts if f["concept"] == "Equity"]
    assert equity and all(float(f["value"]) > 1e9 for f in equity)  # issued-capital line (36 M) removed


def test_esef_periods_units_and_values():
    (values, filed, _), cur, _ = esef_frame(ASML)
    assert cur == "EUR"
    assert values.loc["2025-12-31", "current_assets"] == 30240.5e6  # "2026-01-01T00:00:00" is end of 2025
    assert values.loc["2024-12-31", "current_assets"] == 30357.2e6
    assert values.loc["2025-12-31", "shares"] == 388.9e6  # diluted average preferred over basic (388.5 M)


def test_esef_report_holds_three_years_of_income():
    (values, _, _), cur, _ = esef_frame(NOVO)
    assert cur == "DKK"
    assert values.loc["2021-12-31", "revenue"] == 140800e6
    assert values.loc["2019-12-31", "revenue"] == 122021e6


def test_quarterly_reports_are_skipped():
    filings = FIX[NOVO]["filings"]
    annual = europe.annual_filings(filings, "12-31")
    assert annual and all(a["period_end"].endswith("12-31") for a in annual)
    assert len({a["period_end"] for a in annual}) == len(annual)
    assert [a["period_end"] for a in annual] == sorted((a["period_end"] for a in annual), reverse=True)


# ------------------------------------------------------------------ SEC 20-F filers

def test_sec_ifrs_filer_in_home_currency():
    facts = FIX["sec_NVO"]["facts"]
    assert edgar.detect_taxonomy(facts) == "ifrs-full"
    assert edgar.reporting_currency(facts, "ifrs-full") == "DKK"
    values, _, _ = edgar.parse_company_facts(facts, "ifrs-full", "DKK")
    assert values.loc["2025-12-31", "revenue"] == 309064e6
    assert values.loc["2025-12-31", "current_assets"] == 172453e6


def test_sec_skips_other_currency_rows():
    facts = FIX["sec_SAP"]["facts"]  # SAP filed 2017 in USD, later years in EUR
    values, _, _ = edgar.parse_company_facts(facts, "ifrs-full", "EUR")
    assert 2017 not in values.index.year


@pytest.mark.parametrize("a,b", [("NOVO NORDISK A/S", "NOVO NORDISK A S"), ("ASML Holding N.V.", "ASML HOLDING NV"),
                                 ("SAP SE", "SAP SE"), ("NESTLÉ S.A.", "Nestle SA")])
def test_company_names_match_across_sources(a, b):
    assert edgar.name_key(a) == edgar.name_key(b)


def test_different_companies_dont_match():
    assert edgar.name_key("Novo Nordisk A/S") != edgar.name_key("Novozymes A/S")


# ------------------------------------------------------------------ Yahoo statements

def test_yahoo_statements_mapping():
    v = europe.yahoo_to_frame(FIX["yahoo_" + NESTLE]["statements"])
    assert v.loc["2025-12-31", "revenue"] == 89885e6
    assert v.loc["2025-12-31", "capex"] == 4911e6  # outflows made positive
    assert v.loc["2025-12-31", "lt_debt"] == 46246e6  # falls back when "Long Term Debt" is missing
    assert v.loc["2025-12-31", "eps"] == 3.51


# ------------------------------------------------------------------ merging and manual years

def test_combine_sources_priority_and_labels():
    idx = pd.to_datetime(["2024-12-31"])
    a = pd.DataFrame({"eps": [1.0]}, index=idx)
    b = pd.DataFrame({"eps": [2.0], "revenue": [100.0]}, index=idx)
    values, _, src = loader.combine_sources([("first", a, None), ("second", b, None)])
    assert values.loc["2024-12-31", "eps"] == 1.0
    assert values.loc["2024-12-31", "revenue"] == 100.0  # filled from the next source
    assert src == {"2024": "first"}


def test_manual_years_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    table = pd.DataFrame([{"Year": 2015, "Revenue (millions)": 1200, "Diluted EPS (per share)": 4.0}],
                         columns=manual.COLUMNS)
    manual.write_table("DE0007164600", table)
    v, f = manual.as_frames("DE0007164600", "12-31")
    assert v.loc["2015-12-31", "revenue"] == 1200e6
    assert v.loc["2015-12-31", "eps"] == 4.0
    assert f.loc["2015-12-31", "eps"] == "2016-04-29"


def test_european_listing_asks_for_isin():
    with pytest.raises(DataError, match="ISIN"):
        loader.load_company("SAP.DE", "x y@z.com")


# ------------------------------------------------------------------ the whole European path, offline

class FakeResp:
    def __init__(self, data, status=200):
        self._d, self.status_code = data, status

    def json(self):
        return self._d

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


@pytest.fixture
def novo_offline(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    y = FIX["yahoo_" + NOVO]

    monkeypatch.setattr(resolve, "yahoo_search", lambda isin: [{"symbol": y["symbol"], "quoteType": "EQUITY"}])
    dates = pd.bdate_range("2019-01-02", "2026-11-13")
    monkeypatch.setattr(market, "_download", lambda t, statements=False: {
        "prices": {d.strftime("%Y-%m-%d"): 400.0 for d in dates[::20]},
        "dividends": {f"{yr}-03-30": 5.0 for yr in range(2019, 2027)},
        "splits": {"2023-09-13": 2.0},
        "name": "Novo Nordisk A/S", "currency": "DKK", "financial_currency": "DKK",
        "statements": y["statements"] if statements else None,
    })
    monkeypatch.setattr(fx, "get_rate", lambda b, q, c, getter=None, allow_yahoo=True: fx.FxRate(1.0 if b == q else 0.155, "ECB", "2026-11-28"))
    monkeypatch.setattr(europe, "lookup_lei", lambda isin, cache: ("549300DAQ1CVT6CXN342", "NOVO NORDISK A/S"))

    nvo = FIX[NOVO]

    class FakeXbrlSession:
        headers = {}

        def get(self, url, timeout=60):
            if "/api/filings" in url:
                return FakeResp({"data": [{"attributes": a} for a in nvo["filings"]]})
            if url.endswith(".json") and "NOVO-2021-12-31" in url:
                return FakeResp({"facts": nvo["facts"]})
            return FakeResp({"facts": {}})

    real_init = europe.XbrlOrg.__init__
    monkeypatch.setattr(europe.XbrlOrg, "__init__",
                        lambda self, cache, session=None, gap=1.5: real_init(self, cache, FakeXbrlSession(), 0))

    class FakeSecSession:
        def __init__(self):
            self.headers = {}

        def get(self, url, timeout=30):
            if url == edgar.TICKERS_URL:
                return FakeResp({"0": {"cik_str": FIX["sec_NVO"]["cik"], "ticker": "NVO", "title": "NOVO NORDISK A S"}})
            return FakeResp(FIX["sec_NVO"]["facts"])

    real_sec = edgar.EdgarClient.__init__
    monkeypatch.setattr(edgar.EdgarClient, "__init__",
                        lambda self, ua, cache, session=None: real_sec(self, ua, cache, FakeSecSession()))


def test_novo_nordisk_end_to_end(novo_offline):
    cd = loader.load_company(NOVO, "Jane Doe jane@example.com")
    assert cd.currency == "DKK" and cd.isin == NOVO and cd.ticker == "NOVO-B.CO"
    years = sorted(int(y) for y in cd.year_sources)
    assert years[0] <= 2019 and years[-1] == 2025  # EU report reaches back, SEC/Yahoo bring it up to date
    assert cd.year_sources["2025"] == "SEC annual report (20-F)"
    assert cd.year_sources["2019"] == "EU annual report (ESEF)"
    assert cd.annual.loc["2025-12-31", "eps"] == 23.03  # from Yahoo, filling the gap in the SEC sample
    a = analyze(cd, min_revenue=800e6)
    size = next(c for c in a.checks if c.key == "size")
    assert size.status == "pass" and "DKK" in size.value


def test_manual_years_win(novo_offline):
    manual.write_table(NOVO, pd.DataFrame([{"Year": 2016, "Diluted EPS (per share)": 15.0,
                                           "Revenue (millions)": 111780}], columns=manual.COLUMNS))
    cd = loader.load_company(NOVO, "Jane Doe jane@example.com")
    assert cd.year_sources["2016"] == "Your entries"
    assert cd.annual.loc["2016-12-31", "eps"] == 7.5  # typed as printed in 2016; halved for the 2023 split


def test_yahoo_without_eps_rows_still_gives_a_verdict(novo_offline, monkeypatch):
    """Yahoo's 2026 move to a new Morningstar dataset left some companies with profit but no EPS or
    average shares. EPS is then worked out from profit and the balance sheet's share count."""
    y = FIX["yahoo_" + NOVO]
    dropped = {"Diluted EPS", "Basic EPS", "Diluted Average Shares", "Basic Average Shares"}
    statements = {t: {d: {k: v for k, v in rows.items() if k not in dropped} for d, rows in table.items()}
                  for t, table in y["statements"].items()}
    dates = pd.bdate_range("2019-01-02", "2026-11-13")
    monkeypatch.setattr(market, "_download", lambda t, statements_=False, **kw: {
        "prices": {d.strftime("%Y-%m-%d"): 400.0 for d in dates[::20]},
        "dividends": {}, "splits": {}, "name": "Novo Nordisk A/S", "currency": "DKK", "financial_currency": "DKK",
        "statements": statements})
    monkeypatch.setattr(europe, "lookup_lei", lambda isin, cache: None)  # no EU reports, as for many German firms
    cd = loader.load_company(NOVO, "")  # no SEC contact: Yahoo is the only source
    row = cd.annual.loc["2025-12-31"]
    income = y["statements"]["income_stmt"]["2025-12-31"]
    shares = y["statements"]["balance_sheet"]["2025-12-31"]["Ordinary Shares Number"]
    assert row["eps"] == pytest.approx(income["Net Income Common Stockholders"] / shares)
    assert "EPS worked out" in cd.year_sources["2025"]
    assert any("worked out as profit for shareholders" in n for n in cd.notes)
    a = analyze(cd, min_revenue=800e6)
    assert a.years_available >= 4 and a.valuation.graham_number
