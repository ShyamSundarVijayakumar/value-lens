"""Parsing and combining the market data, with small made-up files in each source's real layout."""

import io
import json
import zipfile
from datetime import date

import pandas as pd
import pytest
import requests

from value_lens import health
from value_lens.cache import DiskCache
from value_lens.india import series as S

OECD_CSV = """STRUCTURE,STRUCTURE_ID,ACTION,REF_AREA,FREQ,MEASURE,UNIT_MEASURE,ACTIVITY,ADJUSTMENT,TRANSFORMATION,TIME_HORIZ,METHODOLOGY,TIME_PERIOD,OBS_VALUE,OBS_STATUS,UNIT_MULT,BASE_PER,DECIMALS
DATAFLOW,OECD.SDD.STES:DSD_STES@DF_FINMARK(4.0),I,IND,M,SHARE,IX,_Z,_Z,_Z,_Z,N,1990-01,10.5,A,0,2015,2
DATAFLOW,OECD.SDD.STES:DSD_STES@DF_FINMARK(4.0),I,IND,M,SHARE,IX,_Z,_Z,_Z,_Z,N,1990-02,11.0,A,0,2015,2
DATAFLOW,OECD.SDD.STES:DSD_STES@DF_FINMARK(4.0),I,IND,M,SHARE,IX,_Z,_Z,_Z,_Z,N,1990-04,12.0,A,0,2015,2
DATAFLOW,OECD.SDD.STES:DSD_STES@DF_FINMARK(4.0),I,IND,M,SHARE,IX,_Z,_Z,_Z,_Z,N,1990-05,,M,0,2015,2
"""

BIS_CSV = """DATAFLOW,FREQ,REF_AREA,CURRENCY,COLLECTION,TIME_PERIOD,OBS_VALUE,OBS_STATUS,OBS_CONF
BIS:WS_XRU(1.0),M,IN,INR,A,1990-01,16.96,A,F
BIS:WS_XRU(1.0),M,IN,INR,A,1990-02,17.07,A,F
"""

FRENCH_CSV = (
    "This file was created using the 202606 Bloomberg database.\r\n"
    "Missing data are indicated by -99.99.\r\n\r\n"
    ",Mkt-RF,SMB,HML,RF\r\n"
    "199007,    0.86,    0.77,   -0.25,    0.68\r\n"
    "199008,  -10.82,   -1.60,    0.60,    0.66\r\n"
    "199009,  -99.99,   -1.00,    0.10,    0.60\r\n"
    "\r\n Annual Factors: January-December \r\n"
    ",Mkt-RF,SMB,HML,RF\r\n"
    "1991,   18.00,   -2.00,    1.00,    5.40\r\n"
)


def french_zip(text: str = FRENCH_CSV) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Developed_3_Factors.csv", text)
    return buf.getvalue()


def world_bank_xlsx(rows: list[tuple[str, float]]) -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.title = "Mismatch Details"
    ws = wb.create_sheet("Monthly Prices")
    ws.append(["World Bank Commodity Price Data (The Pink Sheet)"])
    ws.append(["monthly prices in nominal US dollars, 1960 to present"])
    ws.append(["(monthly series are available only in nominal US dollars)"])
    ws.append(["Updated on November 03, 2026"])
    ws.append([None, "Crude oil, average", "Gold", "Silver"])
    ws.append([None, "($/bbl)", "($/troy oz)", "($/troy oz)"])
    for period, gold in rows:
        ws.append([period, 20.0, gold, "…"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


CPI_JSON = json.dumps([{"page": 1, "pages": 1, "total": 3},
                       [{"date": "2021", "value": 110.0}, {"date": "2020", "value": 100.0},
                        {"date": "1959", "value": None}]])


def test_parse_sdmx_csv_from_oecd_and_bis():
    assert S.parse_sdmx_csv(OECD_CSV) == {"1990-01": 10.5, "1990-02": 11.0, "1990-04": 12.0}
    assert S.parse_sdmx_csv("﻿" + BIS_CSV) == {"1990-01": 16.96, "1990-02": 17.07}
    with pytest.raises(ValueError):
        S.parse_sdmx_csv("A,B\n1,2\n")


def test_parse_french_zip_reads_only_the_monthly_table():
    out = S.parse_french_zip(french_zip())
    assert out == {"1990-07": pytest.approx(0.0154), "1990-08": pytest.approx(-0.1016)}  # -99.99 skipped


def test_parse_world_bank_gold_and_cpi_and_link():
    xlsx = world_bank_xlsx([("1960M01", 35.0), ("2026M10", 4105.0)])
    assert S.parse_world_bank_gold(xlsx) == {"1960-01": 35.0, "2026-10": 4105.0}
    assert S.parse_world_bank_cpi(CPI_JSON) == {"2021": 110.0, "2020": 100.0}
    html = ('<a href="https://thedocs.worldbank.org/en/doc/abc/related/CMO-Historical-Data-Monthly.xlsx">'
            'Monthly prices</a>')
    assert S.find_world_bank_link(html).endswith("/abc/related/CMO-Historical-Data-Monthly.xlsx")
    assert S.find_world_bank_link("<p>nothing</p>") is None


def test_india_fund_nav_adds_dividends_and_fills_gaps():
    shares = S.monthly({"2000-01": 100.0, "2000-03": 110.0})
    nav = S.india_fund_nav(shares, dividend_yield=0.03, yearly_cost=0.006)
    assert list(nav.index.astype(str)) == ["2000-01", "2000-02", "2000-03"]
    assert nav.iloc[1] == pytest.approx(105.0 * (1 + 0.024 / 12))
    assert nav.iloc[2] == pytest.approx(110.0 * (1 + 0.024 / 12) ** 2)


def test_world_fund_nav_joins_us_before_developed_data():
    us = S.monthly({"1990-05": 0.10, "1990-06": 0.0, "1990-07": 0.5})
    dev = S.monthly({"1990-07": 0.02, "1990-08": 0.0})
    nav, proxy_end = S.world_fund_nav(dev, us, yearly_cost=0.0)
    assert str(proxy_end) == "1990-06"
    assert nav.iloc[0] == pytest.approx(1.10 ** 0.5)  # middle of May: half of May's 10%
    assert nav.iloc[2] == pytest.approx(1.10 * 1.02 ** 0.5)  # July uses the developed return, not the US 50%
    assert nav.iloc[3] == pytest.approx(1.10 * 1.02)


def test_gold_rupees_matches_the_rbi_yearly_average():
    months = pd.period_range("2010-04", "2012-03", freq="M")
    usd = pd.Series([1000.0 + 10 * i for i in range(len(months))], index=months)
    fx = pd.Series(50.0, index=months)
    dom = S.gold_rupees(usd, fx)
    fy2010 = dom[(dom.index >= pd.Period("2010-04", "M")) & (dom.index <= pd.Period("2011-03", "M"))]
    assert fy2010.mean() == pytest.approx(S.RBI_MUMBAI_GOLD[2010])
    # Past the RBI table, the London price plus today's 6% import duty.
    late = pd.period_range("2025-04", "2025-05", freq="M")
    out = S.gold_rupees(pd.Series(3000.0, index=late), pd.Series(85.0, index=late))
    assert out.iloc[0] == pytest.approx(3000 * 85 * 10 / S.GRAMS_PER_TROY_OUNCE * 1.06)


def test_cpi_ratio_interpolates_and_flags_estimates():
    cpi = pd.Series({2019: 100.0, 2020: 110.0})
    ratio, est = S.cpi_ratio(cpi, date(2019, 7, 1), date(2020, 6, 1))  # both inside the mid-year anchors
    assert ratio == pytest.approx(1.10 ** (11 / 12)) and not est
    ratio, est = S.cpi_ratio(cpi, date(2019, 7, 1), date(2021, 7, 1))
    assert ratio == pytest.approx(1.21, rel=0.02) and est
    assert S.cpi_ratio(cpi, date(1990, 1, 1), date(2020, 1, 1)) == (None, False)


class FakeResponse:
    def __init__(self, status=200, text="", content=b""):
        self.status_code, self.text, self.content = status, text, content


def fake_getter(fail: set[str] = frozenset()):
    def get(url, timeout=None, headers=None):
        assert headers and "Value Lens" in headers["User-Agent"]
        for key in fail:
            if key in url:
                return FakeResponse(403)
        if "oecd.org" in url:
            return FakeResponse(text=OECD_CSV)
        if "bis.org" in url:
            return FakeResponse(text=BIS_CSV)
        if "Developed" in url or "F-F_Research" in url:
            return FakeResponse(content=french_zip())
        if url.endswith(".xlsx"):
            return FakeResponse(content=world_bank_xlsx([("1990M01", 410.0)]))
        if "api.worldbank.org" in url:
            return FakeResponse(text=CPI_JSON)
        raise requests.ConnectionError(url)
    return get


def test_load_all_reads_every_source_and_records_health(tmp_path):
    md = S.load_all(DiskCache(tmp_path), getter=fake_getter())
    assert md.errors == {}
    assert md.india.iloc[0] == 10.5 and md.inr_usd.iloc[0] == 16.96 and md.gold_usd.iloc[0] == 410.0
    assert len(md.developed) == 2 and md.cpi[2020] == 100.0
    status = {s.key: st for s, st, _ in health.overview()}
    assert status["oecd"] == status["bis"] == status["kenfrench"] == status["worldbank"] == "ok"


def test_a_refusing_source_is_reported_and_cached_data_reused(tmp_path):
    cache = DiskCache(tmp_path)
    md = S.load_all(cache, getter=fake_getter(fail={"bis.org"}))
    assert md.inr_usd is None and "HTTP 403" in md.errors["inr_usd"]
    assert any(p.source.key == "bis" for p in health.problems())
    # Once a copy exists, a later failure falls back to it.
    S.load_all(cache, getter=fake_getter())
    import os
    import time
    for f in tmp_path.glob("*.json"):  # make every cached file look a week old
        os.utime(f, (time.time() - 7 * 86400,) * 2)
    md = S.load_all(cache, getter=fake_getter(fail={"bis.org", "oecd.org"}))
    assert md.inr_usd is not None and md.india is not None and not md.errors


def test_world_bank_link_is_rediscovered_when_the_file_moves(tmp_path):
    calls = []

    def get(url, timeout=None, headers=None):
        calls.append(url)
        if url == S.WORLD_BANK_MONTHLY:
            return FakeResponse(404)
        if url == S.WORLD_BANK_PAGE:
            return FakeResponse(text='<a href="/en/doc/new/related/CMO-Historical-Data-Monthly.xlsx">Monthly</a>')
        return FakeResponse(content=world_bank_xlsx([("2000M01", 284.0)]))

    cache = DiskCache(tmp_path)
    assert S.gold_dollars(cache, getter=get).iloc[0] == 284.0
    assert calls[-1] == "https://www.worldbank.org/en/doc/new/related/CMO-Historical-Data-Monthly.xlsx"
    assert cache.get("india:wb-link", 3600) == calls[-1]
