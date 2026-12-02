"""India property page: what a property earned after costs and tax, next to the market."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from .. import config, health
from ..cache import DiskCache
from ..currency import inr, inr_short
from ..india import compare as C
from ..india import series as S
from ..india import tax_tables as tt
from . import charts
from . import components as ui
from . import theme as t
from .shared import _keep, html, show_chart, sources_panel

KINDS = {"Land or plot": C.LAND, "Flat or house": C.HOME}
SLABS = [0, 5, 10, 15, 20, 30]
IMPROVEMENT_COLUMNS = ["Date", "Amount (₹)"]

# (session key, label, Assumptions field, help) for the alternatives' costs, shown in percent.
ASSUMPTION_FIELDS = [
    ("pp_a_div", "Indian shares: dividends a year (%)", "india_dividend_yield",
     "The OECD index measures prices only, so dividends are added. Nifty 50's dividend yield was about "
     "1.2-1.3% in 2026 (NSE); 1.5% is a rounded long-run guess."),
    ("pp_a_india_fee", "Indian shares: fund costs a year (%)", "india_fund_cost",
     "Expense ratio of an index fund. Today's are 0.1-0.5%; older funds cost more."),
    ("pp_a_india_buy", "Indian shares: cost to buy (%)", "india_buy_cost",
     "Entry load or brokerage, stamp duty and securities transaction tax."),
    ("pp_a_india_sell", "Indian shares: cost to sell (%)", "india_sell_cost", "Exit costs and transaction tax."),
    ("pp_a_fx", "World shares: rupee-dollar conversion and transfer, each way (%)", "world_fx_cost",
     "The bank's exchange-rate margin plus transfer fees, paid when sending rupees abroad and again when "
     "bringing dollars home."),
    ("pp_a_broker", "World shares: brokerage per trade (%)", "world_broker_cost", "Commission to buy and to sell."),
    ("pp_a_world_fee", "World shares: fund costs a year (%)", "world_fund_cost",
     "Fund fee (about 0.2% for a world index ETF) plus tax lost on dividends inside the fund (about 0.3%)."),
    ("pp_a_gold_buy", "Gold: dealer's premium when buying (%)", "gold_premium",
     "Bars and coins cost more than the market price. GST (3% since July 2017, about 1% VAT before) is added "
     "on top automatically."),
    ("pp_a_gold_sell", "Gold: dealer's discount when selling (%)", "gold_sell_discount",
     "Dealers buy back a little below the market price."),
]
MANUAL_COSTS = [  # (session key, label, PropertyCosts field)
    ("pp_c_stamp", "Stamp duty and registration (₹)", "stamp_registration"),
    ("pp_c_buy_broker", "Brokerage when buying (₹)", "buy_brokerage"),
    ("pp_c_buy_legal", "Lawyer, documents, other buying costs (₹)", "buy_legal"),
    ("pp_c_sell_broker", "Brokerage when selling (₹)", "sell_brokerage"),
    ("pp_c_sell_other", "Other selling costs (₹)", "sell_other"),
]


@st.cache_data(ttl=3600, show_spinner=False)
def market_data() -> S.MarketData:
    return S.load_all(DiskCache(config.CACHE_DIR))


def latest_month(md: S.MarketData) -> pd.Period | None:
    """The last month every loaded market has data for."""
    ends = []
    if md.india is not None and not md.india.empty:
        ends.append(md.india.index.max())
    if md.inr_usd is not None and not md.inr_usd.empty:
        if md.developed is not None and not md.developed.empty:
            ends.append(min(md.developed.index.max(), md.inr_usd.index.max()))
        if md.gold_usd is not None and not md.gold_usd.empty:
            ends.append(min(md.gold_usd.index.max(), md.inr_usd.index.max()))
    return min(ends) if ends else None


def _init(name: str, default) -> None:
    ss = st.session_state
    ss.setdefault(name, default)
    ss.setdefault(f"_w_{name}", ss[name])  # refill the widget after a page change


def _defaults(default_sold: date) -> None:
    a = C.Assumptions()
    values = {
        "pp_kind": "Land or plot", "pp_bought": date(1990, 3, 15), "pp_price": 100_000, "pp_unrecorded": 0,
        "pp_sold": default_sold, "pp_sale_price": 0, "pp_stamp_value": 0, "pp_estimate": True,
        "pp_yearly": C.YEARLY_DEFAULT[C.LAND], "pp_other_income": 0, "pp_slab": 30, "pp_value_2001": 0,
        **{key: 0 for key, _, _ in MANUAL_COSTS},
        **{key: round(getattr(a, attr) * 100, 2) for key, _, attr, _ in ASSUMPTION_FIELDS},
    }
    for name, value in values.items():
        _init(name, value)


def _estimated() -> C.PropertyCosts:
    ss = st.session_state
    return C.estimate_costs(KINDS[ss["pp_kind"]], ss["pp_price"], ss["pp_sale_price"])


def _kind_changed() -> None:
    ss = st.session_state
    _keep("pp_kind")
    if ss["pp_estimate"]:
        ss["pp_yearly"] = ss["_w_pp_yearly"] = C.YEARLY_DEFAULT[KINDS[ss["pp_kind"]]]


def _estimate_changed() -> None:
    ss = st.session_state
    _keep("pp_estimate")
    if not ss["pp_estimate"]:  # start the manual fields from the estimate
        est = _estimated()
        for key, _, attr in MANUAL_COSTS:
            ss[key] = ss[f"_w_{key}"] = int(getattr(est, attr))
    else:
        ss["pp_yearly"] = ss["_w_pp_yearly"] = C.YEARLY_DEFAULT[KINDS[ss["pp_kind"]]]


def _reset_assumptions() -> None:
    ss = st.session_state
    a = C.Assumptions()
    for key, _, attr, _ in ASSUMPTION_FIELDS:
        ss[key] = ss[f"_w_{key}"] = round(getattr(a, attr) * 100, 2)


def _rupees(label: str, key: str, help: str | None = None, show_words: bool = True) -> None:
    st.number_input(label, min_value=0, step=10_000, key=f"_w_{key}", on_change=_keep, args=(key,), help=help)
    value = st.session_state[key]
    if show_words and value >= 1_00_000:
        html(ui.hint(f"{inr(value)}, {inr_short(value).removeprefix('₹')}"))


def _improvements() -> list[tuple[date, float]]:
    ss = st.session_state
    if "pp_impr_editor" not in ss:  # first draw after a page change: start from what was entered before
        ss["pp_impr_base"] = ss.get("pp_impr_saved", pd.DataFrame({
            "Date": pd.Series([], dtype="datetime64[ns]"), "Amount (₹)": pd.Series([], dtype="float")}))
    edited = st.data_editor(
        ss["pp_impr_base"], key="pp_impr_editor", num_rows="dynamic", hide_index=True, width="stretch",
        column_config={"Date": st.column_config.DateColumn(format="DD/MM/YYYY", min_value=date(1950, 1, 1)),
                       "Amount (₹)": st.column_config.NumberColumn(min_value=0, step=1000, format="%d")})
    ss["pp_impr_saved"] = edited
    out = []
    for _, row in edited.iterrows():
        d, a = row.get("Date"), row.get("Amount (₹)")
        if pd.notna(d) and pd.notna(a) and float(a) > 0:
            out.append((pd.Timestamp(d).date(), float(a)))
    return out


def _inputs() -> tuple[C.PropertyInput, C.Assumptions]:
    ss = st.session_state
    left, mid, right = st.columns(3, gap="large")
    with left:
        html(ui.step("Purchase"))
        st.radio("What did you buy?", list(KINDS), key="_w_pp_kind", on_change=_kind_changed, horizontal=True)
        st.date_input("Bought on", key="_w_pp_bought", on_change=_keep, args=("pp_bought",),
                      min_value=date(1950, 1, 1), max_value=date.today(), format="DD/MM/YYYY")
        _rupees("Price in the sale deed (₹)", "pp_price")
        _rupees("Paid outside the deed, if any (₹)", "pp_unrecorded",
                help="Money paid on top of the registered price. It counts as money you spent, but you can't "
                     "deduct it for tax because there's no record of it. There are no official figures on how "
                     "common this is, so Value Lens never guesses it: enter only what you actually paid.")
    with mid:
        html(ui.step("Sale"))
        st.date_input("Sold on", key="_w_pp_sold", on_change=_keep, args=("pp_sold",),
                      min_value=date(2004, 4, 1), max_value=date.today(), format="DD/MM/YYYY",
                      help="Still own it? Use a recent date and the price you think you'd get.")
        _rupees("Sale price (₹)", "pp_sale_price",
                help="Everything you received for it, including any part outside the deed: the law taxes all of "
                     "it. Leave at 0 if you don't know it: you'll see what the other investments would be worth, "
                     "and the sale price the property needed to match each one.")
        _rupees("Government guideline value on the sale date (₹, optional)", "pp_stamp_value",
                help="Section 50C: if the stamp duty value is more than 10% above your sale price (5% in 2018-20, "
                     "any amount before), you're taxed as if you sold at that value.")
    with right:
        html(ui.step("Costs"))
        st.toggle("Estimate the costs for me", key="_w_pp_estimate", on_change=_estimate_changed,
                  help="Typical figures, not data: stamp duty and registration 7% (most states charge 5-8% plus "
                       "about 1%), brokerage 1% each side, 0.5% for a lawyer and documents. Turn off to enter "
                       "what you actually paid.")
        if ss["pp_estimate"]:
            est = _estimated()
            html(ui.cost_list([
                ("Stamp duty and registration (7%)", inr(est.stamp_registration)),
                ("Brokerage when buying (1%)", inr(est.buy_brokerage)),
                ("Lawyer and documents (0.5%)", inr(est.buy_legal)),
                ("Brokerage when selling (1%)", inr(est.sell_brokerage) if ss["pp_sale_price"] else "1% of the price"),
            ]))
        else:
            for key, label, _ in MANUAL_COSTS:
                st.number_input(label, min_value=0, step=1_000, key=f"_w_{key}", on_change=_keep, args=(key,))
        st.number_input("Yearly costs while you own it (% of its value)", min_value=0.0, max_value=10.0, step=0.05,
                        format="%.2f", key="_w_pp_yearly", on_change=_keep, args=("pp_yearly",),
                        help="Property tax, upkeep, maintenance and repairs, as a share of the property's estimated "
                             "value each year: about 0.1% for land and 0.5% for a flat or house is typical. The same "
                             "money goes into each alternative on the same days. Rent isn't counted: if you let it "
                             "out, lower this to reflect the rent you kept.")

    with st.expander("Improvements: construction, extensions, major renovation"):
        st.caption("Add a row for each improvement. Repairs and upkeep aren't improvements. For tax, improvements "
                   "made before 1 April 2001 on a property bought before then are part of its value on that date.")
        improvements = _improvements()
    with st.expander("Tax details"):
        c1, c2, c3 = st.columns(3)
        with c1:
            _rupees("Your other taxable income in the year of sale (₹)", "pp_other_income",
                    help="Only used for the surcharge, which applies when your total income including the gain is "
                         "above ₹50 lakh.", show_words=False)
        with c2:
            st.selectbox("Your income-tax slab rate (%)", SLABS, key="_w_pp_slab", on_change=_keep, args=("pp_slab",),
                         help="Used only for a short-term gain, for example a property sold within two years.")
        with c3:
            if ss["pp_bought"] < tt.BASE_2001:
                _rupees("Market value on 1 April 2001 (₹)", "pp_value_2001",
                        help="For property bought before 1 April 2001, tax can use its value on that date as the cost, "
                             "if higher (a registered valuer's report; from 2020-21 capped at the stamp duty value on "
                             "that date). Leave at 0 to estimate it from your two prices.", show_words=False)
        st.caption("Assumed: you're a resident individual; your other income already uses your basic exemption "
                   "limit; you don't claim an exemption for reinvesting (sections 54, 54EC, 54F).")
    with st.expander("Costs of the other investments"):
        cols = st.columns(3)
        for i, (key, label, _, help_text) in enumerate(ASSUMPTION_FIELDS):
            with cols[i % 3]:
                st.number_input(label, min_value=0.0, max_value=20.0, step=0.05, format="%.2f", key=f"_w_{key}",
                                on_change=_keep, args=(key,), help=help_text)
        st.button("Reset to the usual figures", on_click=_reset_assumptions)

    if ss["pp_estimate"]:
        costs = _estimated()
    else:
        costs = C.PropertyCosts(**{attr: float(ss[key]) for key, _, attr in MANUAL_COSTS})
    costs.yearly_pct = float(ss["pp_yearly"])
    p = C.PropertyInput(
        kind=KINDS[ss["pp_kind"]], bought=ss["pp_bought"], price=float(ss["pp_price"]), sold=ss["pp_sold"],
        sale_price=float(ss["pp_sale_price"]), unrecorded=float(ss["pp_unrecorded"]), costs=costs,
        improvements=improvements, stamp_value=float(ss["pp_stamp_value"]) or None,
        value_2001=float(ss["pp_value_2001"]) or None, other_income=float(ss["pp_other_income"]),
        slab_rate=ss["pp_slab"] / 100)
    a = C.Assumptions(**{attr: ss[key] / 100 for key, _, attr, _ in ASSUMPTION_FIELDS})
    return p, a


# ---------------------------------------------------------------- results

def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def _day(d: date) -> str:
    return f"{d.day} {d:%b %Y}"


def _row(o: C.Outcome, best: bool) -> dict:
    row = {"key": o.key, "name": o.name, "color": t.OPTION_COLORS[o.key], "dashed": o.key == "property", "best": best}
    if not o.available:
        row["why"] = o.reason
        return row
    row["cells"] = [inr_short(o.money_in), inr_short(o.worth), inr_short(o.tax.tax if o.tax else 0),
                    inr_short(o.kept), inr_short(o.profit), _pct(o.annual), _pct(o.real_annual)]
    row["neg"] = {i for i, v in ((4, o.profit), (5, o.annual), (6, o.real_annual)) if v is not None and v < 0}
    return row


def _headline(cmp: C.Comparison, p: C.PropertyInput) -> str:
    alts = [o for o in cmp.alternatives if o.available]
    span = f"{_day(p.bought)} to {_day(p.sold)}"
    prop = cmp.property
    if prop is None:
        if not alts:
            return ui.headline("Enter a sale price to see what the property earned.",
                               "The other investments couldn't be loaded, so there's nothing to compare yet.")
        best = max(alts, key=lambda o: o.kept)
        return ui.headline(
            f"{inr_short(best.money_in)} put into {best.phrase} would have left you {inr_short(best.kept)} "
            "after tax.",
            f"From {span}, with every cost and Indian tax. Enter your sale price to see how the property did; "
            "below is the price it needed to match each option.")
    others = sorted(alts, key=lambda o: o.kept, reverse=True)
    if not others:
        return ui.headline(f"Your property left you {inr_short(prop.kept)} after tax.",
                           f"A profit of {inr_short(prop.profit)} from {span}. The other investments couldn't be "
                           "loaded, so there's nothing to compare it with.")
    top = others[0]
    if prop.kept >= top.kept:
        return ui.headline(
            "Your property did better than the market.",
            f"It left you {inr_short(prop.kept)} after every cost and tax, {inr_short(prop.kept - top.kept)} more "
            f"than {top.phrase}, the best of the others, from {span}.")
    return ui.headline(
        f"{top.name} would have left you {inr_short(top.kept - prop.kept)} more than the property.",
        f"{inr_short(top.kept)} against {inr_short(prop.kept)}, after every cost and Indian tax, from {span}.")


def _break_even_tiles(cmp: C.Comparison, p: C.PropertyInput) -> str:
    items = []
    for o in cmp.alternatives:
        if not o.available or o.break_even is None:
            continue
        if cmp.property is None:
            sub = "sale price needed"
        elif p.sale_price >= o.break_even:
            sub = f"you sold for {inr_short(p.sale_price)}: the property did better"
        else:
            sub = f"{(o.break_even / p.sale_price - 1) * 100:.0f}% more than you got"
        items.append((f"To match {o.phrase}", inr_short(o.break_even), sub))
    return ui.tiles(items, columns=max(len(items), 1)) if items else ""


def _workings(o: C.Outcome) -> str:
    if o.tax is None:
        return ""
    lines = [(k, inr(v) if isinstance(v, (int, float)) else str(v)) for k, v in o.tax.lines]
    notes = ui.callouts(o.tax.notes, "note")
    return (f"<p><b>{ui._e(o.name)}</b>: {ui._e(o.tax.method)}.</p>{ui.workings(lines)}{notes}")


def _coverage(md: S.MarketData) -> list[str]:
    def span(s) -> str:
        if s is None or not len(s):
            return "not loaded"
        return f"{C.month_name(s.index.min())} to {C.month_name(s.index.max())}"
    cpi = (f"{md.cpi.index.min()} to {md.cpi.index.max()}" if md.cpi is not None and len(md.cpi) else "not loaded")
    return [
        f"Indian share prices: OECD share price index for India (all shares), {span(md.india)}. Licence CC BY 4.0.",
        f"World shares: Kenneth R. French Data Library, developed markets {span(md.developed)}, US market before "
        f"July 1990 ({span(md.us)}). Returns include reinvested dividends, in US dollars.",
        f"Gold: World Bank Commodity Price Data (Pink Sheet), {span(md.gold_usd)}, CC BY 4.0; scaled to the RBI's "
        "yearly Mumbai prices (Handbook of Statistics on Indian Economy), and to London plus India's 6% import duty "
        "after the RBI's latest year.",
        f"Rupees per US dollar: BIS, monthly averages, {span(md.inr_usd)}.",
        f"Inflation: World Bank consumer price index for India, yearly, {cpi}. CC BY 4.0.",
        f"Tax: Income-tax Act and the Cost Inflation Index (Income Tax Department, up to "
        f"{tt.fy_label(tt.latest_cii_year())}).",
    ]


def _results(cmp: C.Comparison, p: C.PropertyInput, md: S.MarketData) -> None:
    options = ([cmp.property] if cmp.property else []) + cmp.alternatives
    ready = [o for o in options if o.available]
    best_key = max(ready, key=lambda o: o.kept).key if cmp.property and len(ready) > 1 else None
    rows = []
    if cmp.property is None:
        rows.append({"key": "property", "name": "Your property", "color": t.OPTION_COLORS["property"],
                     "dashed": True, "why": "Enter the sale price to compare. The tiles below show the price it "
                                            "needed to match each option."})
    rows += [_row(o, o.key == best_key) for o in options]

    html(_headline(cmp, p))
    html(ui.results_table(rows))
    facts = []
    if cmp.inflation:
        facts.append(f"Prices in India rose {cmp.inflation:.1f} times over these years"
                     f"{' (the last months estimated)' if cmp.inflation_estimated else ''}: ₹1 then bought what "
                     f"₹{cmp.inflation:.1f} buys at the sale date. 'After inflation' is the yearly return above that.")
    if cmp.property is not None:
        facts.append("'Money in' adds up every rupee put in: price, money outside the deed, buying costs, "
                     "improvements and yearly costs. The same rupees go into each alternative on the same days.")
    else:
        facts.append("'Money in' is the price, money outside the deed, buying costs and improvements, put into each "
                     "alternative on the same days. Yearly costs depend on the property's value, so they're left "
                     "out here; the sale prices needed include them.")
    if cmp.value_2001_estimated and cmp.value_2001:
        facts.append(f"For tax, the property's value on 1 April 2001 is estimated at {inr(cmp.value_2001)} from steady "
                     "growth between your two prices. Enter a valuer's figure under Tax details if you have one.")
    st.caption(" ".join(facts))

    html(_break_even_tiles(cmp, p))
    paths = [(o.key, o.name, o.path) for o in options if o.available and o.path is not None]
    if paths:
        show_chart(charts.growth_chart(paths))
    if cmp.property is not None and len(ready) > 1:
        show_chart(charts.keep_chart([(o.key, o.name, o.kept, o.tax.tax if o.tax else 0.0) for o in ready]))
    html(ui.callouts(cmp.notes, "note"))

    with st.expander("How the tax was worked out"):
        st.caption("Indian capital gains tax for a resident individual, under the rules on the sale date. Surcharge "
                   "and cess are included; the basic exemption limit and marginal relief aren't.")
        html("".join(_workings(o) for o in ready))
    with st.expander("Assumptions and sources"):
        a_lines = [f"- {line}" for line in _coverage(md)]
        st.markdown("\n".join(a_lines))
        st.caption("Each source is free for personal, non-commercial use with credit. Downloads are kept in .cache/ "
                   "on your computer and refreshed every few days; nothing about you is sent. Costs and dividends "
                   "are assumptions you can change above, not data.")


def render() -> None:
    ss = st.session_state
    with st.sidebar:
        st.caption("Compare a property you bought in India with Indian shares, world shares and gold, after every "
                   "cost and Indian tax.")
        sources_panel()
        st.caption("Light or dark look: open the ⋮ menu at the top right.")
        st.caption("For learning only. Not tax or financial advice.")

    html(ui.page_header("Property or the market?",
                        "Enter what you paid and what you sold for. Value Lens works out the Indian tax, then puts "
                        "the same rupees into Indian shares, world shares and gold on the same days, and sells "
                        "them on your sale date."))
    html(ui.source_alerts([pr for pr in health.problems() if pr.source.key in {"oecd", "bis", "worldbank",
                                                                                "kenfrench"}]))
    box = st.empty()
    if not ss.get("pp_loaded"):
        box.html(ui.loading("Fetching market data",
                            "Indian share prices, world shares, gold, the rupee and inflation, from the OECD, the "
                            "BIS, the World Bank and Kenneth French's data library. Only the first visit takes a "
                            "while: the data is then kept on your computer."))
    md = market_data()
    box.empty()
    ss["pp_loaded"] = True

    last = latest_month(md)
    default_sold = min(date(last.year, last.month, 15), date.today()) if last is not None else date.today()
    _defaults(default_sold)
    p, a = _inputs()
    try:
        cmp = C.compare(p, md, a)
    except C.InputError as exc:
        html(ui.callouts([str(exc)], "warn"))
        html(ui.PROPERTY_FOOTER)
        return
    _results(cmp, p, md)
    html(ui.PROPERTY_FOOTER)
