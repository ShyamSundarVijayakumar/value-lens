"""The India property page renders and reacts to its inputs (made-up market data, no network)."""

import html
from datetime import date

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from tests.test_india_compare import market_data
from value_lens.india import series as S


@pytest.fixture(autouse=True)
def _fresh_streamlit_caches():
    st.cache_data.clear()
    st.cache_resource.clear()


def _page():
    import streamlit as st

    from value_lens.ui import components as ui
    from value_lens.ui import property_page

    st.html(ui.CSS)
    property_page.render()


@pytest.fixture
def page(monkeypatch):
    monkeypatch.setattr(S, "load_all", lambda cache, getter=None: market_data())
    return AppTest.from_function(_page, default_timeout=60)


def page_html(at) -> str:
    return html.unescape("\n".join(h.proto.body for h in at.get("html")))


def test_without_a_sale_price_it_shows_the_alternatives_and_break_even(page):
    page.run()
    assert not page.exception
    text = page_html(page)
    assert "Property or the market?" in text
    assert "would have left you" in text and "after tax" in text
    assert "To match world shares" in text and "To match gold" in text
    assert "Enter the sale price to compare" in text
    assert page.session_state["pp_sold"] == date(2026, 6, 15)  # the last month every market has data for


def test_with_a_sale_price_it_compares_and_explains_the_tax(page):
    page.run()
    page.number_input(key="_w_pp_sale_price").set_value(2_500_000).run()
    assert not page.exception
    text = page_html(page)
    assert "more than the property" in text or "did better than the market" in text
    assert "Your property" in text and "Best" in text
    assert "Budget 2024 option for property bought before 23 Jul 2024" in text  # the property's tax working
    assert "Stamp duty and registration (7%)" in text and "₹7,000" in text


def test_manual_costs_start_from_the_estimate(page):
    page.run()
    page.toggle(key="_w_pp_estimate").set_value(False).run()
    assert not page.exception
    assert page.number_input(key="_w_pp_c_stamp").value == 7_000
    page.number_input(key="_w_pp_c_stamp").set_value(12_000).run()
    assert page.session_state["pp_c_stamp"] == 12_000


def test_a_missing_source_is_explained_per_row(page, monkeypatch):
    monkeypatch.setattr(S, "load_all", lambda cache, getter=None: market_data(gold_usd=True))
    page.run()
    assert not page.exception
    assert "Couldn't load its data. Couldn't reach it." in page_html(page)


def test_bad_dates_give_a_clear_message(page):
    page.run()
    page.date_input(key="_w_pp_bought").set_value(date(2025, 1, 1)).run()
    page.date_input(key="_w_pp_sold").set_value(date(2024, 6, 1)).run()
    assert not page.exception
    assert "The sale date must come after the purchase date." in page_html(page)


def test_tax_details_explain_what_counts_and_change_the_tax(page):
    page.run()
    assert "Enter the sale price to see how these details change" in page_html(page)
    page.number_input(key="_w_pp_sale_price").set_value(500_000).run()
    page.radio(key="_w_pp_regime").set_value("Old regime").run()
    page.number_input(key="_w_pp_age").set_value(65).run()
    assert not page.exception
    text = page_html(page)
    assert "How these details count for this sale" in text
    assert "for a senior citizen in the old regime" in text and "In the new regime" in text
    senior = page.session_state["pp_age"]
    assert senior == 65
    # A big other income uses up the tax-free limit, so the property pays more tax.
    page.number_input(key="_w_pp_other_income").set_value(2_000_000).run()
    assert "uses all of it" in page_html(page)


def test_old_sales_hide_the_regime_and_ask_about_women_when_it_mattered(page):
    page.run()
    page.date_input(key="_w_pp_sold").set_value(date(2009, 6, 1)).run()
    assert not page.exception
    assert not [r for r in page.radio if r.key == "_w_pp_regime"]
    assert [c for c in page.checkbox if c.key == "_w_pp_woman"]
    assert "Before 2020-21 there was only one tax regime." in page_html(page)
