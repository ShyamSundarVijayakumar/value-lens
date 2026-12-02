"""Things both pages need: settings that survive page switches, and cached loaders."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date

import streamlit as st

from .. import config
from ..analysis import analyze
from ..analysis.verdict import verdict
from ..data import DataError
from ..data.demo import DEMO_TICKERS, load_demo
from ..data import official
from ..data.loader import OFFICIAL, YAHOO, load_company


@dataclass
class Settings:
    user_agent: str
    min_revenue: float  # USD
    log_price: bool
    price_source: str = YAHOO  # or OFFICIAL: Tiingo and Alpha Vantage, never Yahoo


def html(markup: str) -> None:
    """st.html, but skip empty strings (Streamlit raises an error for them)."""
    if markup and markup.strip():
        st.html(markup)


def show_chart(fig) -> None:
    """A Plotly chart with its title drawn in HTML, so the title follows the theme."""
    from . import charts, components

    meta = fig.layout.meta
    title = meta.get("title") if isinstance(meta, dict) else None
    if title:
        st.html(components.chart_title(title))
    st.plotly_chart(fig, width="stretch", config=charts.PLOTLY_CONFIG)


def _keep(name: str) -> None:
    # Widget values are dropped when you change page; copy them to plain keys.
    st.session_state[name] = st.session_state[f"_w_{name}"]


def settings_panel(strict_option: bool = False) -> Settings:
    """The sidebar settings. strict_option: offer strict-terms mode (Stock analysis only; the portfolio and
    watchlist always use Yahoo Finance, because strict mode can't analyse most European holdings)."""
    ss = st.session_state
    ss.setdefault("user_agent", os.getenv("SEC_USER_AGENT", ""))
    ss.setdefault("min_rev_m", config.DEFAULT_MIN_REVENUE_USD // 1_000_000)
    ss.setdefault("log_price", True)
    for name in ("user_agent", "min_rev_m", "log_price"):
        ss.setdefault(f"_w_{name}", ss[name])  # refill after a page change
    with st.expander("Settings"):
        st.text_input("SEC contact (name and email)", key="_w_user_agent",
                      on_change=_keep, args=("user_agent",),
                      help="SEC asks every user of its free API to identify themselves. Set it once in your .env file.")
        st.number_input("Size test: smallest company to accept (yearly sales, USD millions)", min_value=0, step=50,
                        key="_w_min_rev_m", on_change=_keep, args=("min_rev_m",),
                        help="Graham's first test only accepts companies with enough yearly sales (revenue). "
                             "He used $100 million in 1971, which is about $800 million today. Lower it to "
                             "include smaller companies.")
        st.toggle("Price chart: show percentage moves evenly (log scale)", key="_w_log_price",
                  on_change=_keep, args=("log_price",),
                  help="On a log scale a rise from $10 to $20 looks as big as $100 to $200, since both are +100%. "
                       "Best for long histories. Turn off to see plain dollar amounts.")
        if strict_option:
            _strict_toggle()
        else:
            ss.setdefault("price_source", YAHOO)
            if ss["price_source"] == OFFICIAL:
                st.caption("Strict terms is on for Stock analysis. This page always uses Yahoo Finance prices.")
    sources_panel()
    st.caption("Light or dark look: open the ⋮ menu at the top right.")
    return Settings(ss["user_agent"], ss["min_rev_m"] * 1_000_000, ss["log_price"],
                    ss["price_source"] if strict_option else YAHOO)


def sources_panel() -> None:
    """Each outside data source, its terms and how its last answer went."""
    from .. import health
    from . import components

    with st.expander("Data sources"):
        used = official.usage_today()
        html(components.source_status(health.overview(), extra={
            "alphavantage": f"{used.used} of {used.limit} free requests used today"} if used.used else None))
        st.caption("Names link to each source's terms of use. DATA_SOURCES.md in the project explains what is "
                   "sent where. Nothing about you is collected.")


def _strict_toggle() -> None:
    """Strict-terms mode: prices from Tiingo and Alpha Vantage with your own keys; Yahoo is never contacted."""
    ss = st.session_state
    tiingo, av = official.keys()
    wanted = os.getenv("PRICE_SOURCE", "").strip().strip('"').lower() == OFFICIAL
    ss.setdefault("price_source", OFFICIAL if wanted and (tiingo or av) else YAHOO)
    if not (tiingo or av):
        ss["price_source"] = YAHOO
    ss.setdefault("_w_strict", ss["price_source"] == OFFICIAL)

    def keep() -> None:
        ss["price_source"] = OFFICIAL if ss["_w_strict"] else YAHOO

    st.toggle("Strict terms: no Yahoo Finance", key="_w_strict", on_change=keep, disabled=not (tiingo or av),
              help="Prices from official APIs with your own free keys instead of Yahoo Finance, whose terms "
                   "restrict automated downloads. US prices come from Tiingo (daily). European prices come from "
                   "Alpha Vantage (month-end; its free key allows 25 requests a day). Yahoo's statements aren't "
                   "used either, so a European company has only the EU annual reports, and the EU database has few "
                   "German ones: add missing years by hand in the Data tab. Applies to this page only; the "
                   "portfolio and watchlist always use Yahoo Finance.")
    if not (tiingo or av):
        st.caption("To use it, add free keys from Tiingo and Alpha Vantage to your .env file (see README).")
    elif ss["price_source"] == OFFICIAL and not av:
        st.caption("No Alpha Vantage key in .env: European shares can't be priced in this mode.")
    elif ss["price_source"] == OFFICIAL and not tiingo:
        st.caption("No Tiingo key in .env: US shares can't be priced in this mode.")


@st.cache_data(ttl=3600, show_spinner=False)
def get_company(ticker: str, user_agent: str, price_source: str = YAHOO):
    return load_company(ticker, user_agent, price_source=price_source)


def load(ticker: str, demo: bool, user_agent: str, price_source: str = YAHOO):
    return load_demo(ticker) if demo else get_company(ticker, user_agent, price_source)


@st.cache_data(ttl=3600, show_spinner=False)
def summarize(ticker: str, demo: bool, user_agent: str, min_revenue: float, price_source: str = YAHOO) -> dict:
    """Score, verdict and price for one ticker or ISIN, for the portfolio and watchlist tables."""
    try:
        cd = load(ticker, demo, user_agent, price_source)
    except DataError as exc:
        return {"error": str(exc)}
    except Exception as exc:  # one bad holding mustn't break the whole table
        return {"error": f"{exc.__class__.__name__}: {exc}"}
    a = analyze(cd, min_revenue=min_revenue)
    vd = verdict(a.valuation)
    return {
        "error": None,
        "name": cd.name,
        "score": a.score,
        "total": a.scored_total,
        "ent_score": a.enterprising_score,
        "ent_total": a.enterprising_total,
        "short_history": sum(1 for c in a.checks if c.warning),
        "verdict": vd.code,
        "verdict_label": vd.label,
        "ratio": vd.ratio,
        "currency": cd.currency,
        "price": cd.price,
        "price_date": cd.price_date.strftime("%Y-%m-%d") if cd.price_date is not None else None,
    }


def fmt_day(iso: str | None, year: bool = True) -> str:
    """'2026-12-01' -> '1 Dec 2026' (or '1 Dec'); '' if it isn't a date."""
    try:
        d = date.fromisoformat(str(iso))
    except (TypeError, ValueError):
        return ""
    return f"{d.day} {d.strftime('%b %Y' if year else '%b')}"


VERDICT_TEXT = {
    "undervalued": "✓ Undervalued",
    "fair": "≈ Fairly valued",
    "overvalued": "▲ Overvalued",
    "unknown": "– Can't value",
}
VERDICT_WORD = {"undervalued": "Undervalued", "fair": "Fairly valued", "overvalued": "Overvalued",
                "unknown": "Can't value"}
VERDICT_COLOR = {  # mid-tones that read on light and dark tables
    "✓ Undervalued": "#16a34a",
    "≈ Fairly valued": "#3b82f6",
    "▲ Overvalued": "#dc2626",
}


def is_demo_ticker(ticker: str) -> bool:
    return ticker.upper() in DEMO_TICKERS
