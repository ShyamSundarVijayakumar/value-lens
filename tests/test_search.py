"""Smart search: SEC list, ESMA FIRDS and GLEIF parsing, fallbacks and ordering. All offline."""

import pytest

from value_lens import config, health
from value_lens.cache import DiskCache
from value_lens.data import registers as reg
from value_lens.data import search
from value_lens.data.directory import UsDirectory, match_tier, normalize, parse_listings
from value_lens.data.registers import Registers, RegisterError

EXCHANGE_FILE = {
    "fields": ["cik", "name", "ticker", "exchange"],
    "data": [
        [21344, "COCA COLA CO", "KO", "NYSE"],
        [317540, "COCA COLA CONSOLIDATED, INC.", "COKE", "Nasdaq"],
        [910631, "COCA COLA FEMSA SAB DE CV", "KOF", "NYSE"],
        [353278, "NOVO NORDISK A S", "NVO", "NYSE"],
        [1067983, "BERKSHIRE HATHAWAY INC", "BRK-B", "NYSE"],
        [1067983, "BERKSHIRE HATHAWAY INC", "BRK-A", "NYSE"],
        [1067983, "BERKSHIRE HATHAWAY INC", "BRK-PZ", "OTC"],
        [200406, "JOHNSON & JOHNSON", "JNJ", "NYSE"],
        [999999, "KOSMOS ENERGY LTD.", "KOS", "NYSE"],
        [888888, "SOME OTC CO", "KOOO", "OTC"],
    ],
}
NOVO_LEI, SIEMENS_LEI = "549300DAQ1CVT6CXN342", "W38RGI023J3WT1HWRP32"


@pytest.fixture
def directory():
    return UsDirectory(parse_listings(EXCHANGE_FILE))


# ------------------------------------------------------------------ SEC list

def test_parse_both_sec_layouts():
    old = {"0": {"cik_str": 21344, "ticker": "KO", "title": "COCA COLA CO"}}
    assert parse_listings(old)[0].ticker == "KO" and parse_listings(old)[0].exchange == ""
    assert len(parse_listings(EXCHANGE_FILE)) == 10
    with pytest.raises(ValueError):
        parse_listings({"fields": ["cik", "name", "ticker"], "data": []})


def test_exact_ticker_comes_first(directory):
    assert directory.search("ko")[0].ticker == "KO"
    assert directory.search("brk.b")[0].ticker == "BRK-B"


def test_name_prefix_prefers_main_exchange_and_shortest_name(directory):
    tickers = [x.ticker for x in directory.search("coca cola")]
    assert tickers[0] == "KO" and set(tickers) == {"KO", "COKE", "KOF"}
    assert directory.search("cocacola")[0].ticker == "KO"


def test_word_prefix_and_share_class_limit(directory):
    assert directory.search("nordisk")[0].ticker == "NVO"
    brk = [x.ticker for x in directory.search("berkshire")]
    assert brk == ["BRK-A", "BRK-B"]  # at most two lines per company, OTC preferred stock dropped
    assert directory.search("johnson & johnson")[0].ticker == "JNJ"


def test_nothing_for_unknown_or_empty(directory):
    assert directory.search("zzzz") == []
    assert directory.search("  ") == []
    assert directory.exact("brk.a").cik == 1067983


def test_match_tier():
    assert match_tier("novo nord", "NOVO NORDISK A/S") == 0
    assert match_tier("nordisk novo", "NOVO NORDISK A/S") == 1
    assert match_tier("bank", "NOVO NORDISK A/S") == 2
    assert normalize("Nestlé S.A.") == "NESTLE S A"


# ------------------------------------------------------------------ ESMA FIRDS

def doc(isin, mic, name="NOVO NORDISK B A/S", cfi="ESNUFR", lei=NOVO_LEI, cur="DKK", end=None):
    d = {"isin": isin, "mic": mic, "gnr_full_name": name, "gnr_cfi_code": cfi, "lei": lei,
         "gnr_notional_curr_code": cur, "published_from_date": "2026-07-10T00:00:00Z"}
    if end:
        d["mrkt_trdng_trmination_date"] = end
    return d


def firds(*docs):
    return {"responseHeader": {"status": 0}, "response": {"numFound": len(docs), "start": 0, "docs": list(docs)}}


def test_parse_firds_groups_venues_and_drops_dead_lines():
    payload = firds(
        doc("DK0062498333", "XCSE"), doc("DK0062498333", "CEUX", cur="EUR"), doc("DK0062498333", "TQEX"),
        doc("DK0060534915", "XCSE", end="2023-09-20T00:00:00Z"),  # old line, no longer traded
        doc("DK0060534915", "CEUX", end="2023-09-20"),
        doc("DK0030513021", "XCSE", cfi="DBFTFB"),  # a bond: not a share
        {**doc("DK0062498333", "AQEU"), "mic": ["AQEU"], "isin": ["DK0062498333"]},  # multivalued fields
    )
    lines = reg.parse_firds(payload, today="2026-12-01")
    assert [x.isin for x in lines] == ["DK0062498333"]
    line = lines[0]
    assert line.venues == 4 and line.currency == "DKK" and line.lei == NOVO_LEI and not line.preference


def test_parse_firds_rejects_a_changed_layout():
    with pytest.raises(KeyError):
        reg.parse_firds({"docs": []})


def test_firds_name_query_is_safe_and_covers_both_index_types():
    q = reg.firds_name_query('novo nord" OR *:*')
    assert '"' not in q and "*:*" not in q
    assert "gnr_full_name:(NOVO\\ NORD\\ OR*" in q  # whole-name prefix
    assert "+NOVO +NORD +OR*" in q  # word prefixes
    assert q.endswith("AND gnr_cfi_code:(ES* OR EP*)")
    assert reg.firds_name_query("ab") is None


# ------------------------------------------------------------------ GLEIF

def gleif_record(lei, name, country, category="GENERAL", status="ACTIVE"):
    return {"type": "lei-records", "id": lei, "attributes": {
        "lei": lei, "entity": {"legalName": {"name": name, "language": "en"},
                               "legalAddress": {"country": country}, "jurisdiction": country,
                               "category": category, "status": status},
        "registration": {"status": "ISSUED"}}}


def test_parse_gleif_payloads():
    ents = reg.parse_gleif_records({"data": [gleif_record(NOVO_LEI, "NOVO NORDISK A/S", "DK")]})
    assert ents[0] == reg.Entity(NOVO_LEI, "NOVO NORDISK A/S", "DK", "GENERAL", True)
    auto = reg.parse_gleif_autocomplete({"data": [
        {"type": "autocompletions", "attributes": {"value": "NOVO NORDISK A/S"},
         "relationships": {"lei-records": {"data": {"type": "lei-records", "id": NOVO_LEI}}}},
        {"type": "autocompletions", "attributes": {"value": "novo nordisk"}},
    ]})
    assert auto == [("NOVO NORDISK A/S", NOVO_LEI), ("novo nordisk", None)]
    isins = reg.parse_gleif_isins({"data": [{"type": "isins", "attributes": {"lei": NOVO_LEI, "isin": "DK0062498333"}},
                                            {"type": "isins", "id": "XS1234567890"}, {"attributes": {"isin": "bad"}}]})
    assert isins == ["DK0062498333", "XS1234567890"]
    with pytest.raises(KeyError):
        reg.parse_gleif_records({"errors": [{"title": "changed"}]})


# ------------------------------------------------------------------ the registers together

class Resp:
    def __init__(self, status, payload):
        self.status_code, self._p = status, payload

    def json(self):
        if isinstance(self._p, Exception):
            raise self._p
        return self._p


class FakeSession:
    """Answers like ESMA and GLEIF; each service can be switched to fail."""

    def __init__(self, firds_status=200, gleif_status=200, firds_payload=None):
        self.firds_status, self.gleif_status, self.firds_payload = firds_status, gleif_status, firds_payload
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, dict(params or {})))
        if "esma" in url:
            if self.firds_status != 200:
                return Resp(self.firds_status, {})
            if self.firds_payload is not None:
                return Resp(200, self.firds_payload)
            q = params["q"]
            if f"lei:({SIEMENS_LEI}" in q:  # Siemens is found by its LEI, not by the typed share name
                return Resp(200, firds(doc("DE0007236101", "XETR", name="SIEMENS AG NA O.N.", lei=SIEMENS_LEI,
                                           cur="EUR")))
            if "NOVO" in q or NOVO_LEI in q:
                return Resp(200, firds(doc("DK0062498333", "XCSE"), doc("DK0062498333", "CEUX"),
                                       doc("US6701002056", "XFRA", name="NOVO NORDISK ADR", lei=NOVO_LEI)))
            return Resp(200, firds())
        if self.gleif_status != 200:
            return Resp(self.gleif_status, {})
        if url.endswith("/autocompletions"):
            return Resp(200, {"data": [
                {"attributes": {"value": "SIEMENS AKTIENGESELLSCHAFT"},
                 "relationships": {"lei-records": {"data": {"id": SIEMENS_LEI}}}},
                {"attributes": {"value": "Siemens Fonds"},
                 "relationships": {"lei-records": {"data": {"id": "FUND00000000000000001"}}}}]})
        if url.endswith("/isins"):
            return Resp(200, {"data": [{"attributes": {"isin": "DE0007236101"}},
                                       {"attributes": {"isin": "XS2526839175"}}]})
        leis = params["filter[lei]"].split(",")
        known = {NOVO_LEI: gleif_record(NOVO_LEI, "NOVO NORDISK A/S", "DK"),
                 SIEMENS_LEI: gleif_record(SIEMENS_LEI, "SIEMENS AKTIENGESELLSCHAFT", "DE"),
                 "FUND00000000000000001": gleif_record("FUND00000000000000001", "Siemens Fonds", "DE", "FUND")}
        return Resp(200, {"data": [known[x] for x in leis if x in known]})


def registers(session):
    return Registers(DiskCache(config.CACHE_DIR), session)


def test_find_by_share_name_uses_gleif_names_and_caches():
    s = FakeSession()
    hits = registers(s).find("novo nord")
    assert [(h.name, h.isin, h.country) for h in hits] == [("NOVO NORDISK A/S", "DK0062498333", "DK")]
    n = len(s.calls)
    assert registers(s).find("Novo  Nord") == hits and len(s.calls) == n  # second time from the cache
    assert health.overview()[3][1] == "ok"  # ESMA answered normally


def test_find_falls_back_to_company_names_when_share_names_dont_match():
    s = FakeSession()
    hits = registers(s).find("siemens")  # no share is *named* like that in this fake FIRDS
    assert [(h.name, h.isin, h.country) for h in hits] == [("SIEMENS AKTIENGESELLSCHAFT", "DE0007236101", "DE")]
    assert any(url.endswith("/autocompletions") for url, _ in s.calls)


def test_firds_down_gives_companies_to_look_into_and_isnt_cached():
    s = FakeSession(firds_status=503)
    hits = registers(s).find("siemens")
    assert [(h.name, h.isin) for h in hits] == [("SIEMENS AKTIENGESELLSCHAFT", "")]  # the fund is filtered out
    n = len(s.calls)
    registers(s).find("siemens")
    assert len(s.calls) > n  # failures aren't cached


def test_changed_firds_layout_is_reported_to_health():
    s = FakeSession(firds_payload={"unexpected": True})
    registers(s).find("siemens")
    assert [p.source.key for p in health.problems()] == ["esma"]
    assert "shape" in health.problems()[0].message


def test_everything_down_raises():
    with pytest.raises(RegisterError):
        registers(FakeSession(firds_status=503, gleif_status=503)).find("novo")


def test_listings_for_a_company():
    out = registers(FakeSession()).listings_for(NOVO_LEI, "DK")
    assert out[0][0] == "DK0062498333"

    class Res:
        def __init__(self, ticker, qt):
            self.ticker, self.quote_type = ticker, qt

    def resolve(isin):
        return Res("SIE.DE", "EQUITY") if isin == "DE0007236101" else Res(None, None)

    out = registers(FakeSession(firds_status=503)).listings_for(SIEMENS_LEI, "DE", resolve=resolve)
    assert out == [("DE0007236101", "SIE.DE · DE0007236101")]  # the bond (XS...) isn't a share

    class Failed:
        ticker, quote_type, source = None, None, "search failed"

    with pytest.raises(RegisterError):  # Yahoo unreachable: don't report "no shares"
        registers(FakeSession(firds_status=503)).listings_for(SIEMENS_LEI, "DE", resolve=lambda isin: Failed())


# ------------------------------------------------------------------ suggestions

class FakeEu:
    def __init__(self, hits=None, fail=False):
        self.hits, self.fail, self.calls = hits or [], fail, 0

    def find(self, term, limit=6):
        self.calls += 1
        if self.fail:
            raise RegisterError("down")
        return self.hits


@pytest.fixture(autouse=True)
def _no_pause(monkeypatch):
    monkeypatch.setattr(search, "_eu_down_until", 0.0)


def test_isin_typed_is_offered_first(directory):
    out = search.suggest("dk0062498333", directory, FakeEu())
    assert out[0].kind == "isin" and out[0].ident == "DK0062498333"


def test_us_and_european_matches_in_one_list(directory):
    eu = FakeEu([reg.EuHit("NOVO NORDISK A/S", "DK", NOVO_LEI, "DK0062498333", "NOVO NORDISK B A/S")])
    out = search.suggest("novo nordisk", directory, eu)
    assert [(s.kind, s.ident) for s in out] == [("us", "NVO"), ("eu", "DK0062498333")]
    assert out[1].label == "NOVO NORDISK A/S · DK0062498333 · Denmark"


def test_strong_european_match_beats_weak_us_match(directory):
    eu = FakeEu([reg.EuHit("KONE OYJ", "FI", "x", "FI0009013403", "KONE OYJ")])
    out = search.suggest("kone", directory, eu)
    assert out[0].ident == "FI0009013403"


def test_short_terms_stay_on_this_computer(directory):
    eu = FakeEu()
    search.suggest("ko", directory, eu)
    assert eu.calls == 0


def test_without_sec_list_a_ticker_still_works():
    out = search.suggest("brk.b", None, None, us_note="Add your SEC contact")
    assert (out[0].kind, out[0].ident) == ("ticker", "BRK-B")
    assert out[-1].kind == "info"


def test_register_failure_pauses_european_search(directory):
    eu = FakeEu(fail=True)
    out = search.suggest("novo", directory, eu, now=1000.0)
    assert out[-1].kind == "info" and "unavailable" in out[-1].label
    out = search.suggest("novo n", directory, eu, now=1010.0)
    assert eu.calls == 1 and "paused" in out[-1].label
    search.suggest("novo no", directory, eu, now=1000.0 + search.EU_PAUSE_AFTER_FAILURE_S + 1)
    assert eu.calls == 2


def test_company_without_known_shares_is_labelled(directory):
    out = search.suggest("siemens", directory, FakeEu([reg.EuHit("SIEMENS AKTIENGESELLSCHAFT", "DE", SIEMENS_LEI)]))
    assert out[0].kind == "company" and out[0].label.endswith("find its shares")
