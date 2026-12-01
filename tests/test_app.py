"""Smoke tests: the app starts and renders without errors (no network needed)."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from value_lens import health

APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "")  # never call SEC from the tests
    return AppTest.from_file(APP, default_timeout=60)


def page_html(at) -> str:
    return "\n".join(h.proto.body for h in at.get("html"))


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

    monkeypatch.setattr(search_box, "_listings", lambda lei, country: [("DE0007236101", "SIE.DE · DE0007236101")])
    opened = []

    def fake_load(ident, demo, ua):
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
