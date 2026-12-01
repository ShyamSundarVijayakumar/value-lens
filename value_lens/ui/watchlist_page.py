"""Watchlist page: companies you're keeping an eye on, with today's verdicts."""

from __future__ import annotations

import os
from dataclasses import asdict
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import health, watchlist
from ..currency import amount
from ..watchlist import Item
from . import components as ui
from . import search_box
from .shared import VERDICT_COLOR, VERDICT_TEXT, VERDICT_WORD, _keep, fmt_day, html, settings_panel, summarize

ORDER = {"undervalued": 0, "fair": 1, "overvalued": 2, "unknown": 3}


def demo_items(today: date) -> list[Item]:
    """Three fictional companies. Harbor Mill's stored verdict differs from today's, to show a change."""
    return [
        Item("DEMO", "Harbor Mill Industries (fictional)", (today - timedelta(days=41)).isoformat(),
             "Waiting for a price below the Graham Number.", "overvalued", (today - timedelta(days=30)).isoformat()),
        Item("NWM", "Nordwerk Maschinenbau (fictional, EUR)", (today - timedelta(days=20)).isoformat(),
             "", "fair", (today - timedelta(days=20)).isoformat()),
        Item("NEWCO", "Lumen Grid Robotics (fictional)", (today - timedelta(days=7)).isoformat(),
             "Too young for Graham's tests. Check again in a few years.", "overvalued",
             (today - timedelta(days=7)).isoformat()),
    ]


def _summaries(items: list[Item], demo: bool, settings) -> dict[str, dict]:
    box, progress = st.empty(), st.empty()
    if not demo:
        box.html(ui.loading(
            f"Checking {len(items)} {'company' if len(items) == 1 else 'companies'}",
            "Reading annual reports and the latest prices. After the first look of the day, this comes from the "
            "local cache."))
    out = {}
    for n, item in enumerate(items):
        if not demo:
            progress.progress(n / len(items), text=f"{n + 1} of {len(items)}: {item.name or item.id}")
        out[item.id] = summarize(item.id, demo, settings.user_agent, settings.min_revenue, settings.price_source)
    box.empty()
    progress.empty()
    return out


def _editor(items: list[Item], names: dict[str, str]) -> None:
    ss = st.session_state
    with st.expander("Edit notes or remove companies"):
        st.caption("Saved in data/watchlist.csv on your computer. Git ignores that folder, so it never reaches "
                   "GitHub.")
        frame = pd.DataFrame({
            "Company": [names[i.id] for i in items],
            "Ticker or ISIN": [i.id for i in items],
            "Note": [i.note for i in items],
            "Remove": [False] * len(items),
        })
        edited = st.data_editor(
            frame, hide_index=True, width="stretch", disabled=["Company", "Ticker or ISIN"],
            key=f"wl_edit_{ss.setdefault('wl_nonce', 0)}",
            column_config={"Note": st.column_config.TextColumn(width="large", max_chars=300),
                           "Remove": st.column_config.CheckboxColumn(width="small")})
        if st.button("Save changes"):
            notes = {r["Ticker or ISIN"]: str(r["Note"] or "").strip() for _, r in edited.iterrows()}
            drop = {r["Ticker or ISIN"] for _, r in edited.iterrows() if r["Remove"]}
            current = watchlist.load()  # fresh from disk, in case it changed meanwhile
            for item in current:
                item.note = notes.get(item.id, item.note)
            watchlist.save([i for i in current if i.id not in drop])
            ss["wl_nonce"] += 1  # a fresh editor next time
            st.rerun()


def render() -> None:
    from .pages import ANALYSIS  # imported here to avoid a circular import

    ss = st.session_state
    ss.setdefault("wl_demo", False)
    ss.setdefault("_w_wl_demo", ss["wl_demo"])
    with st.sidebar:
        st.caption("Companies you're keeping an eye on, with today's verdict.")
        demo = st.toggle("Demo watchlist", key="_w_wl_demo", on_change=_keep, args=("wl_demo",),
                         help="Three fictional companies, so you can try this page without an internet connection.")
        if not demo:
            search_box.search_panel(ss.get("user_agent") or os.getenv("SEC_USER_AGENT", ""), action="watch")
        settings = settings_panel()
        st.caption("For learning only. Not financial advice.")

    today = date.today()
    items = demo_items(today) if demo else watchlist.load()
    if not items:
        html(ui.WATCHLIST_EMPTY)
        html(ui.FOOTER)
        return
    count = f"{len(items)} {'company' if len(items) == 1 else 'companies'}"
    html(ui.page_header("Watchlist", f"{count}{', all fictional' if demo else ''}. Verdicts use the latest "
                                     "prices, and a change of verdict is flagged for two weeks."))
    alert_slot = st.empty()

    summaries = _summaries(items, demo, settings)
    ok = {i.id: s for i, s in ((i, summaries[i.id]) for i in items) if not s.get("error")}
    before = [asdict(i) for i in items]
    watchlist.update_verdicts(items, {k: s["verdict"] for k, s in ok.items()}, today)
    for item in items:  # keep the stored name current, so it shows even when a company can't be loaded
        if item.id in ok and ok[item.id]["name"]:
            item.name = ok[item.id]["name"]
    if not demo and [asdict(i) for i in items] != before:
        watchlist.save(items)

    alerts = "" if demo else ui.source_alerts(health.problems())
    changes = [f"{i.name or i.id} changed from {VERDICT_WORD.get(i.previous_verdict, i.previous_verdict).lower()} "
               f"to {VERDICT_WORD.get(i.verdict, i.verdict).lower()} on {fmt_day(i.verdict_since)}."
               for i in items if i.changed_recently(today)]
    failed = [f"{i.name or i.id}: {summaries[i.id]['error']}" for i in items if i.id not in ok]
    slot_html = alerts + ui.callouts(changes, "note") + ui.callouts(failed, "warn")
    if slot_html:
        alert_slot.html(slot_html)

    # Recent changes first, then cheapest verdicts first.
    def sort_key(i: Item):
        s = ok.get(i.id)
        ratio = s["ratio"] if s and s["ratio"] is not None and pd.notna(s["ratio"]) else float("inf")
        return (not i.changed_recently(today), ORDER.get(s["verdict"], 4) if s else 5, ratio, i.name)

    items = sorted(items, key=sort_key)
    names = {i.id: (ok[i.id]["name"] if i.id in ok else i.name or i.id) for i in items}
    view = pd.DataFrame({
        "Company": [names[i.id] for i in items],
        "Verdict": [VERDICT_TEXT[ok[i.id]["verdict"]] if i.id in ok else "○ Couldn't load" for i in items],
        "Changed": [f"{fmt_day(i.verdict_since, year=False)}, was {VERDICT_WORD.get(i.previous_verdict, '').lower()}"
                    if i.changed_recently(today) else "" for i in items],
        "Price": [amount(ok[i.id]["price"], ok[i.id]["currency"]) if i.id in ok else "" for i in items],
        "Price vs Graham Number": [f"{ok[i.id]['ratio']:.2f}x" if i.id in ok and ok[i.id]["ratio"] is not None
                                   and pd.notna(ok[i.id]["ratio"]) else "" for i in items],
        "Defensive score": [f"{ok[i.id]['score']} of {ok[i.id]['total']}" if i.id in ok else "" for i in items],
        "Enterprising score": [f"{ok[i.id]['ent_score']} of {ok[i.id]['ent_total']}" if i.id in ok else ""
                               for i in items],
        "Note": [i.note for i in items],
        "Ticker or ISIN": [i.id for i in items],
        "Added": [fmt_day(i.added) for i in items],
    })
    styled = view.style.map(lambda v: f"color: {VERDICT_COLOR.get(v, '#8a95a8')}; font-weight: 600",
                            subset=["Verdict"])
    html(ui.section("Your companies", "Select a row to open the full analysis. Within 15% of the Graham Number "
                                      "either side counts as fairly valued."))
    ss.setdefault("wl_table_nonce", 0)
    event = st.dataframe(
        styled,
        key=f"wl_table_{ss['wl_table_nonce']}",
        on_select="rerun",
        selection_mode="single-row",
        hide_index=True,
        width="stretch",
        height=min(35 * (len(view) + 1) + 3, 640),
        column_config={
            "Company": st.column_config.TextColumn(width=250, pinned=True),
            "Changed": st.column_config.TextColumn(help="Verdict changes from the last two weeks"),
            "Note": st.column_config.TextColumn(width="large"),
        },
    )
    picked = event.selection.rows if event and event.selection else []
    if picked:
        item = items[picked[0]]
        ss["open_ticker"] = (item.id, demo)
        ss["back_to"] = "watchlist"
        ss["wl_table_nonce"] += 1  # a fresh table next time, with nothing selected
        st.switch_page(ANALYSIS)

    if not demo:
        _editor(items, names)
    html(ui.FOOTER)
