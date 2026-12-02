"""ECB exchange rates and the data-source health log. All offline."""

import time

import pytest

from value_lens import config, health
from value_lens.cache import DiskCache
from value_lens.data import fx

ECB_CSV = """KEY,FREQ,CURRENCY,CURRENCY_DENOM,EXR_TYPE,EXR_SUFFIX,TIME_PERIOD,OBS_VALUE
EXR.D.USD.EUR.SP00.A,D,USD,EUR,SP00,A,2026-11-30,1.0500
EXR.D.DKK.EUR.SP00.A,D,DKK,EUR,SP00,A,2026-11-30,7.4600
EXR.D.GBP.EUR.SP00.A,D,GBP,EUR,SP00,A,2026-11-30,0.8400
EXR.D.CHF.EUR.SP00.A,D,CHF,EUR,SP00,A,2026-11-27,0.9300
EXR.D.RUB.EUR.SP00.A,D,RUB,EUR,SP00,A,2022-03-01,117.3
EXR.D.SEK.EUR.SP00.A,D,SEK,EUR,SP00,A,2026-11-30,
"""


class Resp:
    def __init__(self, status, text=""):
        self.status_code, self.text = status, text


def getter_for(*responses):
    calls = []

    def get(url, timeout=None, headers=None):
        calls.append(url)
        r = responses[min(len(calls), len(responses)) - 1]
        if isinstance(r, Exception):
            raise r
        return r
    get.calls = calls
    return get


def cache():
    return DiskCache(config.CACHE_DIR)


def test_parse_keeps_current_rates_only():
    t = fx.parse_ecb_csv(ECB_CSV)
    assert t["date"] == "2026-11-30"
    assert t["rates"] == {"USD": 1.05, "DKK": 7.46, "GBP": 0.84, "CHF": 0.93}  # RUB stale, SEK empty


def test_parse_without_currency_column_uses_the_series_key():
    text = "KEY,TIME_PERIOD,OBS_VALUE\nEXR.D.USD.EUR.SP00.A,2026-11-30,1.05\n"
    assert fx.parse_ecb_csv(text)["rates"] == {"USD": 1.05}
    with pytest.raises(ValueError):
        fx.parse_ecb_csv("nothing,here\n1,2\n")


def test_cross_rates_through_the_euro():
    get = getter_for(Resp(200, ECB_CSV))
    c = cache()
    r = fx.get_rate("DKK", "USD", c, get)
    assert r.rate == pytest.approx(1.05 / 7.46) and r.source == "ECB" and r.as_of == "2026-11-30"
    assert "Source: ECB statistics" in r.describe() and "30 Nov 2026" in r.describe()
    assert fx.get_rate("EUR", "USD", c, get).rate == pytest.approx(1.05)
    assert fx.get_rate("USD", "EUR", c, get).rate == pytest.approx(1 / 1.05)
    assert fx.get_rate("GBp", "EUR", c, get).rate == pytest.approx(0.01 / 0.84)
    assert fx.get_rate("GBp", "GBP", c, get).rate == pytest.approx(0.01)
    assert len(get.calls) == 1  # one download a day for all currencies


def test_ecb_down_uses_last_copy_then_yahoo(monkeypatch):
    c = cache()
    fx.ecb_table(c, getter_for(Resp(200, ECB_CSV)))
    # Make the copy older than a day: the ECB is asked again, fails, and the old copy is used.
    path = c._path(fx.CACHE_KEY)
    old = time.time() - 2 * 24 * 3600
    import os
    os.utime(path, (old, old))
    r = fx.get_rate("DKK", "USD", c, getter_for(Resp(503)))
    assert r.source == "ECB" and r.rate == pytest.approx(1.05 / 7.46)

    monkeypatch.setattr(fx, "_yahoo_rate", lambda b, q, cache: 0.0123 if (b, q) == ("ISK", "USD") else None)
    r = fx.get_rate("ISK", "USD", c, getter_for(Resp(503)))
    assert (r.source, r.rate) == ("Yahoo Finance", 0.0123)
    assert fx.get_rate("XYZ", "USD", c, getter_for(Resp(503))) is None


def test_ecb_refusal_shows_up_in_health():
    fx.ecb_table(cache(), getter_for(Resp(403)))
    probs = health.problems()
    assert [(p.source.key, p.status) for p in probs] == [("ecb", health.REFUSED)]
    assert "HTTP 403" in probs[0].message


# ------------------------------------------------------------------ health log

def test_status_codes():
    assert health.status_for_http(200) == health.OK
    assert health.status_for_http(403) == health.REFUSED
    assert health.status_for_http(451) == health.REFUSED
    assert health.status_for_http(429) == health.THROTTLED
    assert health.status_for_http(404) == health.ERROR
    assert health.status_for_http(503) == health.ERROR


def test_a_good_answer_clears_the_banner():
    health.record_http("sec", 403)
    assert "SEC contact" in health.problems()[0].message
    health.record("sec", health.OK)
    assert health.problems() == []


def test_throttling_needs_repeats_and_offline_never_alerts():
    health.record_http("yahoo", 429)
    health.record_http("yahoo", 429)
    assert health.problems() == []
    health.record_http("yahoo", 429)
    assert [p.status for p in health.problems()] == [health.THROTTLED]
    health.record("gleif", health.OFFLINE, "ConnectionError")
    assert [p.source.key for p in health.problems()] == ["yahoo"]


def test_old_problems_fade_and_overview_lists_every_source():
    health.record("esma", health.FORMAT, "layout")
    assert health.problems(now=time.time() + health.SHOW_FOR_S + 60) == []
    rows = {src.key: status for src, status, _ in health.overview()}
    assert rows["esma"] == health.FORMAT and rows["ecb"] == "unused" and len(rows) == 12


def test_unreadable_log_is_treated_as_empty():
    config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    (config.CACHE_DIR / "health.json").write_text("{not json", encoding="utf-8")
    assert health.problems() == []
    health.record("sec", health.OK)
    assert health.overview()[0][1] == "ok"
