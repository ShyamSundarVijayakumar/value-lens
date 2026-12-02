"""The single-stock page: scorecard, verdict, margin of safety and charts."""

from __future__ import annotations

import os

import pandas as pd
import streamlit as st

from .. import config, health, watchlist
from ..analysis import analyze
from ..analysis.verdict import verdict
from ..data import DataError
from ..data import official
from ..data.demo import DEMO_TICKERS
from ..data.loader import OFFICIAL
from ..data.models import ISIN_RE, fiscal_labels
from . import charts, search_box
from . import components as ui
from .shared import _keep, fmt_day, get_company, html, load, settings_panel, show_chart


def _apply_open_request() -> None:
    """The portfolio and watchlist pages ask to open a company by leaving a note in session state."""
    ss = st.session_state
    req = ss.pop("open_ticker", None)
    if not req:
        return
    ticker, demo = req
    ss["demo_on"] = ss["_w_demo_on"] = demo
    if demo:
        ss["demo_ticker"] = ss["_w_demo_ticker"] = ticker
    else:
        ss["active"] = ticker
        search_box.reset()


def _watch_row(cd) -> None:
    """Add or remove this company from the watchlist (saved in data/watchlist.csv)."""
    from .pages import WATCHLIST  # imported here to avoid a circular import

    ident = watchlist.watch_id(cd)
    item = watchlist.get(ident)
    left, right = st.columns([1, 3], vertical_alignment="center")
    with left:
        if item is None:
            if st.button("☆ Add to watchlist", key="watch_toggle", width="stretch",
                         help="Follow this company's verdict on the Watchlist page. Saved on your computer only."):
                watchlist.add(ident, cd.name)
                st.rerun()
        elif st.button("★ Watching", key="watch_toggle", width="stretch",
                       help="On your watchlist. Click to remove it."):
            watchlist.remove(ident)
            st.rerun()
    with right:
        if item is not None:
            added = fmt_day(item.added)
            st.page_link(WATCHLIST, label=f"On your watchlist since {added}" if added else "On your watchlist")


def _symbol_form(isin: str) -> None:
    """Let you tell Value Lens which Alpha Vantage listing to price a European share with."""
    with st.columns([2, 3])[0], st.form("av_symbol", border=False):
        symbol = st.text_input("Alpha Vantage symbol", placeholder="For example SAP.DEX or SHEL.LON",
                               help="The symbol Alpha Vantage uses for the share's home listing: the local ticker, "
                                    "a dot, and the exchange (DEX for XETRA, LON for London, PAR for Paris, AMS for "
                                    "Amsterdam). Saved in data/alphavantage_symbols.csv on your computer.")
        if st.form_submit_button("Use this symbol"):
            if official.valid_symbol(symbol):
                official.set_symbol_override(isin, symbol)
                get_company.clear()
                st.rerun()
            else:
                st.error("That doesn't look like a symbol. Use letters, digits, dots or dashes, e.g. SAP.DEX.")


def render() -> None:
    from .pages import PORTFOLIO, WATCHLIST  # imported here to avoid a circular import

    ss = st.session_state
    params = st.query_params
    # Plain keys (not widget keys) so choices survive switching pages.
    ss.setdefault("demo_on", params.get("demo") == "1")
    ss.setdefault("demo_ticker", params.get("t", "").upper() if params.get("t", "").upper() in DEMO_TICKERS else "DEMO")
    ss.setdefault("active", "" if ss["demo_on"] else params.get("t", ""))
    _apply_open_request()
    # Widgets read their starting value from these keys. Streamlit forgets
    # widget values when you change page, so they're refilled from the plain keys.
    ss.setdefault("_w_demo_on", ss["demo_on"])
    ss.setdefault("_w_demo_ticker", ss["demo_ticker"])

    with st.sidebar:
        st.caption("Benjamin Graham's tests and a plain verdict on value, using today's numbers.")
        demo = st.toggle("Demo mode", key="_w_demo_on", on_change=_keep, args=("demo_on",),
                         help="Three fictional companies so you can explore without an internet connection.")
        if demo:
            options = list(DEMO_TICKERS)
            active = st.selectbox("Sample company", options, key="_w_demo_ticker", on_change=_keep,
                                  args=("demo_ticker",),
                                  format_func=lambda k: DEMO_TICKERS[k])
            st.caption("Demo mode only has these fictional companies. Turn it off to search real ones by name, "
                       "ticker or ISIN.")
        else:
            search_box.search_panel(ss.get("user_agent") or os.getenv("SEC_USER_AGENT", ""))
            active = ss["active"]
        settings = settings_panel(strict_option=True)
        st.caption("For learning only. Not financial advice.")

    back = {"portfolio": (PORTFOLIO, "Back to My portfolio"), "watchlist": (WATCHLIST, "Back to Watchlist")}
    if ss.get("back_to") in back:
        page, label = back[ss["back_to"]]
        st.page_link(page, label=label)
    if not demo:
        html(ui.source_alerts(health.problems()))

    if not active:
        html(ui.EMPTY_STATE)
        return

    holder = st.empty()
    if not demo:
        european = ISIN_RE.match(active.strip().upper()) and not active.strip().upper().startswith("US")
        strict = settings.price_source == OFFICIAL
        price_from = ("Alpha Vantage" if european else "Tiingo") if strict else "Yahoo Finance"
        holder.html(ui.loading(
            f"Fetching {active.upper()}",
            f"Reading the company's annual reports (SEC, EU filings database) and {price_from} prices. A European "
            "company's first look can take up to a minute; after that it comes from the local cache."
            if european else
            f"Reading annual reports from SEC EDGAR and prices from {price_from}. The first look at a company takes "
            "a few seconds; after that it comes from the local cache."))
    try:
        cd = load(active, demo, settings.user_agent, settings.price_source)
    except official.SymbolNotFound as exc:
        holder.empty()
        html(ui.callouts([str(exc)], "warn"))
        _symbol_form(exc.isin)
        return
    except DataError as exc:
        holder.empty()
        html(ui.callouts([str(exc)], "error"))
        return
    except Exception as exc:  # keep the app usable and the message readable
        holder.empty()
        html(ui.callouts([f"Something went wrong while loading {active.upper()}: {exc}"], "error"))
        return
    holder.empty()

    a = analyze(cd, min_revenue=settings.min_revenue)
    v = a.valuation
    vd = verdict(v)
    today = cd.price_date or pd.Timestamp.today()

    html(ui.hero(cd))
    if not demo:
        _watch_row(cd)
    html(ui.callouts(a.notes, "note"))
    if a.years_available == 0:
        html(ui.callouts([
            "No year has earnings per share (EPS), so there's no Graham Number and no verdict. The sources gave "
            "no EPS, and profit or share count was missing too, so it couldn't be worked out. Add EPS for past years "
            "from the annual reports in the Data tab."], "warn"))
    elif a.years_available < config.YEARS_EARNINGS_STABILITY:
        html(ui.callouts([
            f"{a.years_available} {'year has' if a.years_available == 1 else 'years have'} earnings per share (EPS). "
            "Graham's tests want 10 (20 for dividends). Every test still runs on the years that exist; each card "
            "shows how many it used. You can add older years from the annual reports in the Data tab."], "warn"))

    left, right = st.columns([1, 1.7], gap="medium")
    with left:
        html(ui.score_panel(a))
    with right:
        html(ui.margin_panel(a, vd, cd.currency))

    st.write("")
    tab_score, tab_ent, tab_value, tab_earn, tab_bal, tab_div, tab_data = st.tabs(
        ["Scorecard", "Enterprising", "Valuation", "Earnings", "Balance sheet", "Dividends and price", "Data"])

    with tab_score:
        html(ui.section("The defensive investor's seven tests",
                           "From Chapter 14. A stock that passes all seven is, in Graham's view, safe enough for an "
                           "investor who doesn't want to spend much time on research."))
        html(ui.card_grid(a.checks))
        html(ui.section("Other checks from the book", "Shown for context. They don't count toward the score."))
        html(ui.card_grid(a.context))

    with tab_ent:
        html(ui.section("The enterprising investor's five tests",
                        "From Chapter 15. Graham split investors by how much time and effort they put in, not by "
                        "how much risk they like, and recommended the defensive path for most people. These tests "
                        "are looser on size and record but strict on price. The verdict at the top doesn't change; "
                        "this is a second view."))
        left_e, right_e = st.columns([1, 1.7], gap="medium")
        with left_e:
            html(ui.score_panel(a, enterprising=True))
        with right_e:
            html(ui.compare_panel())
        html(ui.card_grid(a.enterprising))

    with tab_value:
        html(ui.section("What the price implies"))
        html(ui.tiles([
            ("P/E on 3-year average EPS", ui.fmt_x(v.pe_avg3), "Graham's limit: 15"),
            ("P/E on latest annual EPS", ui.fmt_x(v.pe_latest), "Chapter 5 limit: 20"),
            ("Price to book", ui.fmt_x(v.pb, 2), "Graham's limit: 1.5"),
            ("Graham Number", ui.fmt_money(v.graham_number, cd.currency), "Highest price passing both limits"),
            ("Growth-formula value", ui.fmt_money(v.growth_value, cd.currency),
             f"At {v.growth_rate:.1f}% past growth" if v.growth_rate is not None else "Needs growth history"),
            ("Dividend yield", ui.fmt_x(v.dividend_yield, 1, "%"), "Last 12 months"),
        ]))
        show_chart(charts.pe_chart(a.pe_history, v.pe_latest, cd.price_date, cd.currency))
        st.caption("P/E here uses each year's price at fiscal year end divided by that year's EPS. "
                   "The median shows what has been normal for this stock.")

    with tab_earn:
        show_chart(charts.eps_chart(cd.annual, cd.currency))
        show_chart(charts.revenue_fcf_chart(cd.annual, cd.currency))

    with tab_bal:
        c1, c2 = st.columns(2, gap="medium")
        with c1:
            show_chart(charts.debt_chart(cd.annual, cd.currency))
        with c2:
            show_chart(charts.current_ratio_chart(cd.annual))
        st.caption("Graham wanted long-term debt below net current assets, and current assets at least twice "
                   "current liabilities.")

    with tab_div:
        show_chart(charts.dividends_chart(a.dividends_by_year, today, cd.currency))
        show_chart(charts.price_chart(cd.prices, settings.log_price, cd.currency))

    with tab_data:
        _data_tab(cd)

    html(ui.FOOTER)


SOURCE_SHORT = {
    "Your entries": "you", "SEC annual report (10-K)": "SEC", "SEC annual report (20-F)": "SEC",
    "EU annual report (ESEF)": "EU report", "Yahoo Finance": "Yahoo",
}

LABELS = {
    "revenue": "Revenue", "net_income": "Net income", "eps": "EPS (diluted, per share)",
    "shares": "Diluted shares (millions)", "op_cash_flow": "Operating cash flow", "capex": "Capital spending",
    "dividends_paid": "Dividends paid", "buybacks": "Share buybacks", "current_assets": "Current assets",
    "current_liabilities": "Current liabilities", "total_assets": "Total assets",
    "total_liabilities": "Total liabilities", "lt_debt": "Long-term debt", "equity": "Shareholders' equity",
    "goodwill": "Goodwill", "intangibles": "Other intangibles",
}


def _data_tab(cd) -> None:
    cur = cd.currency or "USD"
    html(ui.section("Annual figures", f"Money in {cur} millions. EPS in {cur} per share, adjusted for later splits."))
    if cd.annual.empty:
        html(ui.callouts(["No annual figures yet. Add years from the company's annual report below."], "note"))
    else:
        table = cd.annual.sort_index(ascending=False).copy()
        scale = [c for c in table.columns if c != "eps"]
        table[scale] = table[scale] / 1e6
        labels = fiscal_labels(table.index)
        sources = [cd.year_sources.get(lab.split(" ")[0], "") for lab in labels]
        if len({x for x in sources if x}) > 1 or (cd.isin and not cd.isin.startswith("US")):
            # Mixed sources: say where each year came from, right in the column header.
            table.index = [f"FY{lab} ({SOURCE_SHORT.get(src, src)})" if src else f"FY{lab}"
                           for lab, src in zip(labels, sources)]
            st.caption("In brackets: where each year's figures come from. SEC = annual report filed with the US "
                       "SEC; EU report = the company's official EU annual report; Yahoo = Yahoo Finance; "
                       "you = your own entries below.")
        else:
            table.index = [f"FY{label}" for label in labels]
        table = table.rename(columns=LABELS).T
        st.dataframe(table.style.format("{:,.2f}", na_rep="n/a"), width="stretch", height=(len(table) + 1) * 35 + 3)
        st.download_button("Download as CSV", data=cd.annual.to_csv().encode("utf-8"),
                           file_name=f"{cd.ticker}_annual.csv", mime="text/csv")
    if cd.sources and not cd.is_demo:
        html(ui.section("Where each figure comes from", "The XBRL tag used for the latest year."))
        st.dataframe(pd.DataFrame(sorted(cd.sources.items()), columns=["Field", "XBRL tag"]),
                     hide_index=True, width="stretch")
    if not cd.is_demo and cd.manual_key:
        _manual_editor(cd)


def _manual_editor(cd) -> None:
    from ..data import manual
    from .shared import get_company, summarize

    html(ui.section("Add or correct years",
                    "Type figures from the company's annual report, for years the free sources don't cover "
                    "(Graham wants 10). Use the report's currency and millions; EPS per share as printed "
                    "(the app adjusts it for later splits). Your entries win over every other source. "
                    "Saved only on this computer, in data/manual/."))
    table = manual.read_table(cd.manual_key)
    edited = st.data_editor(
        table, num_rows="dynamic", hide_index=True, width="stretch", key=f"manual_{cd.manual_key}",
        column_config={"Year": st.column_config.NumberColumn(min_value=1950, max_value=2100, step=1, format="%d")},
    )
    if st.button("Save years", type="primary"):
        manual.write_table(cd.manual_key, edited)
        get_company.clear()
        summarize.clear()
        st.rerun()
