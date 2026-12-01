"""Smoke tests: the app starts and renders without errors (no network needed)."""

import html
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from value_lens import health

APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture(autouse=True)
def _fresh_streamlit_caches():
    st.cache_data.clear()  # AppTest runs in this process, so cached results would leak between tests
    st.cache_resource.clear()


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "")  # never call SEC from the tests
    return AppTest.from_file(APP, default_timeout=60)


def page_html(at) -> str:
    return html.unescape("\n".join(h.proto.body for h in at.get("html")))


def test_starts_with_search_and_empty_state(app):
    app.run()
    assert not app.exception
    assert "Find a company in the sidebar by name, ticker or ISIN" in page_html(app)
    assert app.session_state["company_search"]["result"] is None  # the search box is there, nothing picked


def test_demo_companies_render(app):
    app.run()
    app.sidebar.toggle[0].set_value(True).run()
    assert not app.exception
    assert "Harbor Mill Industries" in page_html(app)
    assert "The enterprising investor's five tests" in page_html(app) and "Enterprising scorecard" in page_html(app)
    app.sidebar.selectbox[0].set_value("NWM").run()
    assert not app.exception
    assert "Nordwerk Maschinenbau" in page_html(app)


def test_source_problem_shows_a_banner(app):
    health.record_http("esma", 403)
    app.run()
    assert not app.exception
    html = page_html(app)
    assert "ESMA FIRDS has been refusing" in html and "registers.esma.europa.eu" in html


def test_picking_a_company_lists_its_shares_and_opens_one(app, monkeypatch):
    from value_lens.data import DataError
    from value_lens.ui import analysis_page, search_box

    monkeypatch.setattr(search_box, "_listings",
                        lambda lei, country, strict=False: [("DE0007236101", "SIE.DE · DE0007236101")])
    opened = []

    def fake_load(ident, demo, ua, price_source="yahoo"):
        opened.append(ident)
        raise DataError("offline test")
    monkeypatch.setattr(analysis_page, "load", fake_load)

    app.session_state["pick_company"] = {"kind": "company", "name": "SIEMENS AKTIENGESELLSCHAFT",
                                         "lei": "W38RGI023J3WT1HWRP32", "country": "DE"}
    app.run()
    radio = app.sidebar.radio[0]
    assert radio.label == "Shares of SIEMENS AKTIENGESELLSCHAFT"
    radio.set_value("DE0007236101").run()
    assert not app.exception
    assert opened == ["DE0007236101"] and app.session_state["active"] == "DE0007236101"
    assert "offline test" in page_html(app)


# ------------------------------------------------------------------ watchlist

def _fake_load(ident, demo, ua, price_source="yahoo"):
    from value_lens.data import DataError
    from value_lens.data.demo import load_demo

    if ident.upper() == "XYZ":
        raise DataError("Couldn't reach Yahoo Finance to look up XYZ.")
    return load_demo(ident.upper() if ident.upper() in ("DEMO", "NEWCO", "NWM") else "DEMO")


def test_watch_button_adds_and_removes(app, monkeypatch):
    from value_lens import watchlist
    from value_lens.ui import analysis_page

    monkeypatch.setattr(analysis_page, "load", _fake_load)
    app.session_state["active"] = "NEWCO"
    app.run()
    assert not app.exception
    app.button(key="watch_toggle").click().run()
    assert watchlist.contains("NEWCO") and watchlist.get("NEWCO").name.startswith("Lumen Grid Robotics")
    assert app.button(key="watch_toggle").label == "★ Watching"
    app.button(key="watch_toggle").click().run()
    assert not watchlist.contains("NEWCO")


def watchlist_app(monkeypatch):
    from value_lens.ui import shared

    monkeypatch.setenv("SEC_USER_AGENT", "")
    monkeypatch.setattr(shared, "load", _fake_load)
    return AppTest.from_string("from value_lens.ui import watchlist_page\nwatchlist_page.render()",
                               default_timeout=60)


def test_watchlist_flags_changes_and_failures(monkeypatch):
    from value_lens import watchlist
    from value_lens.watchlist import Item

    watchlist.save([Item("DEMO", "Harbor Mill", "2026-10-01", "Buy below the Graham Number", "overvalued",
                         "2026-10-01"),
                    Item("XYZ", "Some Company", "2026-11-01", "", "fair", "2026-11-01")])
    at = watchlist_app(monkeypatch)
    at.run()
    assert not at.exception
    text = page_html(at)
    assert "changed from overvalued to fairly valued" in text
    assert "Some Company: Couldn't reach Yahoo Finance" in text
    saved = {i.id: i for i in watchlist.load()}
    assert (saved["DEMO"].previous_verdict, saved["DEMO"].verdict) == ("overvalued", "fair")
    assert saved["DEMO"].name.startswith("Harbor Mill Industries")  # name kept up to date
    assert saved["XYZ"].verdict == "fair"  # couldn't load: last verdict kept
    table = at.dataframe[0].value
    assert list(table["Ticker or ISIN"]) == ["DEMO", "XYZ"] and table["Changed"][0].endswith("was overvalued")


def test_empty_and_demo_watchlists(monkeypatch):
    at = watchlist_app(monkeypatch)
    at.run()
    assert not at.exception and "Keep an eye on the companies" in page_html(at)
    at.toggle[0].set_value(True).run()
    assert not at.exception
    assert "3 companies, all fictional" in page_html(at)
    from value_lens import watchlist
    assert watchlist.load() == []  # the demo list is never saved
