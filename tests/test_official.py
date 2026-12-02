"""Strict-terms mode: Tiingo, Alpha Vantage, the no-Yahoo resolver, and proof that Yahoo is never called."""

import json
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from value_lens import config, health
from value_lens.cache import DiskCache
from value_lens.data import DataError, fx, loader, market, official, registers
from value_lens.data.official import AlphaVantage, QuotaReached, SymbolNotFound
from value_lens.portfolio import resolve
from value_lens.portfolio.resolve import StrictResolver

from .test_europe import NOVO, novo_offline  # noqa: F401  (fixture)
from .test_loader import offline  # noqa: F401  (fixture)


class Resp:
    def __init__(self, payload, status=200):
        self._p, self.status_code = payload, status

    def json(self):
        return self._p


def cache():
    return DiskCache(config.CACHE_DIR)


def boom(*args, **kwargs):
    raise AssertionError("Yahoo Finance was contacted in strict-terms mode")


@pytest.fixture
def no_yahoo(monkeypatch):
    monkeypatch.setattr(market, "_download", boom)
    monkeypatch.setattr(resolve, "yahoo_search", boom)
    monkeypatch.setattr(fx, "_yahoo_rate", boom)


# ------------------------------------------------------------------ Tiingo

TIINGO_ROWS = [  # raw prices, as Tiingo sends them: a 4-for-1 split on 31 Aug 2020
    {"date": "2019-01-02T00:00:00.000Z", "close": 160.0, "divCash": 0.4, "splitFactor": 1.0},
    {"date": "2020-08-31T00:00:00.000Z", "close": 13.0, "divCash": 0.0, "splitFactor": 4.0},
    {"date": "2021-02-01T00:00:00.000Z", "close": 12.0, "divCash": 0.0, "splitFactor": 1.0},
    {"date": "2025-06-02T00:00:00.000Z", "close": 14.0, "divCash": 0.1, "splitFactor": 1.0},
    {"date": "2026-11-13T00:00:00.000Z", "close": 15.0, "divCash": 0.0, "splitFactor": 1.0},
]


class TiingoGet:
    def __init__(self, rows=TIINGO_ROWS, status=200):
        self.rows, self.status, self.calls = rows, status, []

    def __call__(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, dict(params or {}), dict(headers or {})))
        start = (params or {}).get("startDate", "1970-01-01")
        return Resp([r for r in self.rows if r["date"][:10] >= start] if self.status == 200 else
                    {"detail": "error"}, self.status)


def test_tiingo_prices_are_split_adjusted_like_yahoo():
    get = TiingoGet()
    mkt, notes = official.tiingo_market("test", cache(), "secret-token", get)
    assert mkt.prices["2019-01-02"] == 40.0 and mkt.prices["2026-11-13"] == 15.0
    assert mkt.dividends["2019-01-02"] == pytest.approx(0.1)  # 0.4 before the split = 0.1 per share today
    assert mkt.dividends["2025-06-02"] == pytest.approx(0.1)
    assert mkt.splits.to_dict() == {pd.Timestamp("2020-08-31"): 4.0}
    url, params, headers = get.calls[0]
    assert headers["Authorization"] == "Token secret-token" and "secret-token" not in url + json.dumps(params)
    assert "secret-token" not in json.dumps(cache().get("tiingo:TEST", 3600))  # never cached
    assert notes == []


def test_tiingo_downloads_only_new_days_after_the_first_time():
    c = cache()
    get = TiingoGet(TIINGO_ROWS[:-1])
    official.tiingo_market("TEST", c, "k", get)
    path = c._path("tiingo:TEST")
    old = (datetime.now() - timedelta(hours=7)).timestamp()
    import os
    os.utime(path, (old, old))
    get.rows = TIINGO_ROWS
    mkt, _ = official.tiingo_market("TEST", c, "k", get)
    assert get.calls[-1][1]["startDate"] == "2025-06-02"  # from the last saved day
    assert mkt.prices.index.max() == pd.Timestamp("2026-11-13") and len(mkt.prices) == 5


def test_tiingo_errors_are_explained():
    with pytest.raises(DataError, match="TIINGO_API_KEY"):
        official.tiingo_market("KO", cache(), "bad", TiingoGet(status=401))
    with pytest.raises(DataError, match="no prices for XYZ"):
        official.tiingo_market("XYZ", cache(), "k", TiingoGet(status=404))
    with pytest.raises(DataError, match="50 requests an hour"):
        official.tiingo_market("KO", cache(), "k", TiingoGet(status=429))


def test_tiingo_limit_falls_back_to_saved_prices():
    c = cache()
    official.tiingo_market("KO", c, "k", TiingoGet())
    import os
    old = (datetime.now() - timedelta(hours=7)).timestamp()
    os.utime(c._path("tiingo:KO"), (old, old))
    mkt, notes = official.tiingo_market("KO", c, "k", TiingoGet(status=429))
    assert len(mkt.prices) == 5 and "saved earlier" in notes[0]


# ------------------------------------------------------------------ Alpha Vantage parsing

def monthly_payload(split_month="2023-09-29"):
    """Month-end prices with a 2-for-1 split in Sep 2023 and a dividend every March."""
    months = pd.date_range("2021-01-31", "2026-11-30", freq="ME")
    series, factor = {}, 2.0
    for d in months:
        day = d.strftime("%Y-%m-%d")
        if day >= split_month[:8] + "01":
            factor = 1.0
        raw = 400.0 * factor  # adjusted price stays near 400 throughout
        div = 6.0 * factor if d.month == 3 else 0.0
        series[day] = {"1. open": str(raw), "2. high": str(raw), "3. low": str(raw), "4. close": str(raw),
                       "5. adjusted close": str(raw / factor), "6. volume": "1000", "7. dividend amount": str(div)}
    return {"Meta Data": {"2. Symbol": "NOVO-B.CPH"}, "Monthly Adjusted Time Series": series}


def test_monthly_prices_find_the_split_and_adjust_like_yahoo():
    raw = official.parse_av_monthly(monthly_payload())
    assert raw["split"] == {"2023-09-30": 2.0}
    mkt = official._market_from_raw(raw, "DKK")
    assert mkt.prices["2021-01-31"] == 400.0 and mkt.prices["2026-11-30"] == 400.0  # on today's share basis
    assert mkt.dividends["2022-03-31"] == pytest.approx(6.0) and mkt.dividends["2026-03-31"] == pytest.approx(6.0)
    assert list(mkt.splits.items()) == [(pd.Timestamp("2023-09-30"), 2.0)]


def test_dividends_alone_are_not_mistaken_for_splits():
    series = {}
    adj = 1.0
    for i, d in enumerate(pd.date_range("2020-01-31", periods=24, freq="ME")):
        adj *= 0.97 if i % 6 == 0 else 1.0  # 3% dividends twice a year
        series[d.strftime("%Y-%m-%d")] = {"4. close": "100", "5. adjusted close": str(100 * adj),
                                          "7. dividend amount": "3" if i % 6 == 0 else "0"}
    raw = official.parse_av_monthly({"Monthly Adjusted Time Series": series})
    assert raw["split"] == {}


def test_search_words_and_home_listing():
    assert official.search_words("NOVO NORDISK A/S") == "NOVO NORDISK"
    assert official.search_words("SIEMENS AKTIENGESELLSCHAFT") == "SIEMENS"
    matches = official.parse_av_search({"bestMatches": [
        {"1. symbol": "BMWYY", "2. name": "Bayerische Motoren Werke AG", "3. type": "Equity",
         "4. region": "United States", "8. currency": "USD", "9. matchScore": "0.9"},
        {"1. symbol": "BMW3.FRK", "2. name": "BMW", "3. type": "Equity", "4. region": "Frankfurt",
         "8. currency": "EUR", "9. matchScore": "0.8"},
        {"1. symbol": "BMW.DEX", "2. name": "BMW", "3. type": "Equity", "4. region": "XETRA",
         "8. currency": "EUR", "9. matchScore": "0.75"},
        {"1. symbol": "BMW.ETF", "2. name": "BMW fund", "3. type": "ETF", "4. region": "XETRA",
         "8. currency": "EUR", "9. matchScore": "1.0"},
    ]})
    assert official.pick_listing(matches, "DE0005190003")["symbol"] == "BMW.DEX"  # XETRA beats Frankfurt
    lon = [{"symbol": "SHEL.LON", "name": "Shell", "type": "Equity", "region": "United Kingdom",
            "currency": "GBX", "score": 0.8}]
    assert official.pick_listing(lon, "GB00BP6MXD84")["symbol"] == "SHEL.LON"
    assert official.pick_listing(matches, "DK0062498333") is None  # nothing in DKK
    assert official.listing_currency("SHEL.LON", "GB00BP6MXD84") == "GBX"  # London prices are in pence


# ------------------------------------------------------------------ Alpha Vantage requests

class AvGet:
    def __init__(self, answers=None):
        self.calls = []
        self.answers = answers or {}

    def __call__(self, url, params=None, timeout=None):
        self.calls.append(dict(params))
        fn = params["function"]
        if fn in self.answers:
            return Resp(self.answers[fn])
        if fn == "SYMBOL_SEARCH":
            return Resp({"bestMatches": [
                {"1. symbol": "NVO", "2. name": "Novo Nordisk A/S", "3. type": "Equity", "4. region": "United States",
                 "8. currency": "USD", "9. matchScore": "0.9"},
                {"1. symbol": "NOVO-B.CPH", "2. name": "Novo Nordisk A/S", "3. type": "Equity",
                 "4. region": "Copenhagen", "8. currency": "DKK", "9. matchScore": "0.8"}]})
        return Resp(monthly_payload())


def av(get, key="av-key"):
    return AlphaVantage(key, cache(), get, sleep=lambda s: None)


def test_symbol_is_searched_once_then_remembered():
    get = AvGet()
    assert av(get).symbol_for(NOVO, "NOVO NORDISK A/S", "DKK") == "NOVO-B.CPH"
    assert av(get).symbol_for(NOVO, "NOVO NORDISK A/S", "DKK") == "NOVO-B.CPH"
    assert [c["function"] for c in get.calls] == ["SYMBOL_SEARCH"]
    assert get.calls[0]["keywords"] == "NOVO NORDISK"


def test_your_own_symbol_wins_and_none_found_asks_for_one():
    official.set_symbol_override(NOVO, "novo-b.cph")
    get = AvGet()
    assert av(get).symbol_for(NOVO, "anything") == "NOVO-B.CPH" and get.calls == []
    official.set_symbol_override(NOVO, "")
    assert official.read_symbol_overrides() == {}
    with pytest.raises(SymbolNotFound) as err:
        av(AvGet({"SYMBOL_SEARCH": {"bestMatches": []}})).symbol_for("SE0000108656", "ERICSSON")
    assert err.value.isin == "SE0000108656"


def test_daily_budget_is_counted_and_respected():
    get = AvGet()
    client = av(get)
    for i in range(official.AV_DAILY_LIMIT):
        client._query({"function": "SYMBOL_SEARCH", "keywords": f"x{i}"})
    assert official.usage_today().left == 0
    with pytest.raises(QuotaReached):
        client._query({"function": "SYMBOL_SEARCH", "keywords": "one too many"})
    assert len(get.calls) == official.AV_DAILY_LIMIT  # the 26th never left the computer


def test_requests_that_never_left_dont_count():
    import requests

    def offline_get(url, params=None, timeout=None):
        raise requests.ConnectionError("no internet")

    with pytest.raises(DataError, match="Couldn't reach Alpha Vantage"):
        av(offline_get)._query({"function": "SYMBOL_SEARCH", "keywords": "x"})
    assert official.usage_today().used == 0


def test_usage_starts_again_each_day():
    path = config.CACHE_DIR / "alphavantage_usage.json"
    config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    path.write_text(json.dumps({"day": yesterday, "used": 25}), encoding="utf-8")
    assert official.usage_today().used == 0


@pytest.mark.parametrize("answer, error, used_up", [
    ({"Information": "Thank you for using Alpha Vantage! Our standard API rate limit is 25 requests per day."},
     QuotaReached, True),
    ({"Information": "Thank you for using Alpha Vantage! This is a premium endpoint."}, DataError, False),
    ({"Note": "Our standard API call frequency is 5 calls per minute."}, DataError, False),
    ({"Error Message": "the parameter apikey is invalid or missing."}, DataError, False),
])
def test_alpha_vantage_notices(answer, error, used_up):
    with pytest.raises(error):
        av(AvGet({"TIME_SERIES_MONTHLY_ADJUSTED": answer}))._query({"function": "TIME_SERIES_MONTHLY_ADJUSTED"})
    assert (official.usage_today().left == 0) is used_up


def test_prices_fall_back_to_the_saved_copy_when_the_day_is_used_up():
    c = cache()
    get = AvGet()
    AlphaVantage("k", c, get, sleep=lambda s: None).market("NOVO-B.CPH", "DKK")
    import os
    old = (datetime.now() - timedelta(days=2)).timestamp()
    os.utime(c._path("av:monthly:NOVO-B.CPH"), (old, old))
    official._set_usage(official.AV_DAILY_LIMIT)
    mkt, notes = AlphaVantage("k", c, get, sleep=lambda s: None).market("NOVO-B.CPH", "DKK")
    assert len(mkt.prices) > 60 and "saved earlier" in notes[0]
    with pytest.raises(QuotaReached, match="will load tomorrow"):
        AlphaVantage("k", c, get, sleep=lambda s: None).market("SAP.DEX", "EUR")


def test_requests_are_spaced_for_the_per_minute_limit():
    waits = []
    client = AlphaVantage("k", cache(), AvGet(), sleep=waits.append)
    client._query({"function": "SYMBOL_SEARCH", "keywords": "a"})
    client._query({"function": "SYMBOL_SEARCH", "keywords": "b"})
    assert waits and waits[-1] > 10  # about 12.5 seconds between requests


def test_europe_market_needs_a_key():
    with pytest.raises(DataError, match="ALPHAVANTAGE_API_KEY"):
        official.europe_market(NOVO, "NOVO NORDISK A/S", "DKK", cache(), "")


# ------------------------------------------------------------------ no-Yahoo resolver

class FakeRegisters:
    def __init__(self, answers):
        self.answers = answers

    def instrument(self, isin):
        a = self.answers.get(isin)
        if isinstance(a, Exception):
            raise a
        return a


def test_strict_resolver_reads_what_an_isin_is_from_esma(no_yahoo):
    regs = FakeRegisters({
        NOVO: {"cfi": "ESVUFR", "name": "NOVO NORDISK B A/S", "currency": "DKK", "lei": ""},
        "IE00B4L5Y983": {"cfi": "CEOGLS", "name": "ISHARES CORE MSCI WORLD", "currency": "EUR", "lei": ""},
        "DE000A383J95": {"cfi": "DBFTFB", "name": "SIEMENS FIN 2030", "currency": "EUR", "lei": ""},
        "FR0000120271": registers.RegisterError("down"),
    })
    r = StrictResolver(cache(), "", overrides={}, registers=regs)
    assert (r.resolve(NOVO).ticker, r.resolve(NOVO).quote_type) == (NOVO, "EQUITY")
    assert r.resolve("IE00B4L5Y983").quote_type == "ETF"
    assert r.resolve("DE000A383J95").quote_type == "BOND"
    assert r.resolve("FR0000120271").source == "search failed"
    assert r.resolve("NL0000000000").source == "not found"
    assert r.resolve("ZZDEMO000001", demo=True).ticker == "DEMO"


def test_strict_resolver_finds_us_tickers_in_secs_list(monkeypatch, no_yahoo):
    from value_lens.data import edgar, europe
    from value_lens.data.directory import UsListing

    names = {"US1912161007": "THE COCA-COLA COMPANY", "US0846707026": "BERKSHIRE HATHAWAY INC."}
    monkeypatch.setattr(europe, "lookup_lei", lambda isin, c: ("LEI", names[isin]) if isin in names else None)
    monkeypatch.setattr(edgar.EdgarClient, "find_by_name",
                        lambda self, n: {"THE COCA-COLA COMPANY": (21344, "COCA COLA CO"),
                                         "BERKSHIRE HATHAWAY INC.": (1067983, "BERKSHIRE HATHAWAY INC")}.get(n[0]))
    monkeypatch.setattr(edgar.EdgarClient, "company_list", lambda self: [
        UsListing(21344, "COCA COLA CO", "KO", "NYSE"), UsListing(1067983, "BERKSHIRE", "BRK-A", "NYSE"),
        UsListing(1067983, "BERKSHIRE", "BRK-B", "NYSE")])
    r = StrictResolver(cache(), "Jane Doe jane@example.com", overrides={"US0846707026": "BRK-B"},
                       registers=FakeRegisters({}))
    assert (r.resolve("US1912161007").ticker, r.resolve("US1912161007").source) == ("KO", "SEC list")
    assert r.resolve("US0846707026").ticker == "BRK-B"  # your own choice
    r.overrides = {}
    assert r.resolve("US0846707026").source == "several share classes"


# ------------------------------------------------------------------ whole loads, without Yahoo

def test_us_company_in_strict_mode(offline, no_yahoo, monkeypatch):  # noqa: F811
    monkeypatch.setenv("TIINGO_API_KEY", "t-key")
    real = official.tiingo_market
    monkeypatch.setattr(official, "tiingo_market", lambda t, c, k, getter=None: real(t, c, k, TiingoGet()))
    cd = loader.load_company("TEST", "Jane Doe jane@example.com", price_source=loader.OFFICIAL)
    assert cd.price_source == "Tiingo" and cd.name == "Test Corp"  # SEC's name; Tiingo isn't asked for one
    assert cd.annual.loc["2018-12-31", "eps"] == 1.75  # split from Tiingo adjusts SEC's per-share figures
    assert cd.price == 15.0


def test_us_company_needs_a_tiingo_key(offline, no_yahoo, monkeypatch):  # noqa: F811
    monkeypatch.delenv("TIINGO_API_KEY", raising=False)
    with pytest.raises(DataError, match="TIINGO_API_KEY"):
        loader.load_company("TEST", "Jane Doe jane@example.com", price_source=loader.OFFICIAL)


def test_european_company_in_strict_mode(novo_offline, no_yahoo, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ALPHAVANTAGE_API_KEY", "av-key")
    monkeypatch.setattr(registers.Registers, "instrument",
                        lambda self, isin: {"cfi": "ESVUFR", "name": "NOVO NORDISK B A/S", "currency": "DKK"})
    real = official.europe_market
    monkeypatch.setattr(official, "europe_market", lambda isin, name, cur, c, key, getter=None, sleep=None:
                        real(isin, name, cur, c, key, AvGet(), lambda s: None))
    cd = loader.load_company(NOVO, "Jane Doe jane@example.com", price_source=loader.OFFICIAL)
    assert (cd.ticker, cd.currency, cd.price_source) == ("NOVO-B.CPH", "DKK", "Alpha Vantage")
    assert cd.year_end_mmdd == "12-31"  # read from the EU filings, as Yahoo's statements aren't used
    assert "Yahoo Finance" not in cd.year_sources.values()
    assert list(cd.splits.items()) == [(pd.Timestamp("2023-09-30"), 2.0)]
    assert cd.year_sources["2019"] == "EU annual report (ESEF)"
    assert any("month-end" in n for n in cd.notes)
    assert official.usage_today().used == 2  # one search, one price download
    assert {src.key: st for src, st, _ in health.overview()}["alphavantage"] == "ok"  # it answered normally
