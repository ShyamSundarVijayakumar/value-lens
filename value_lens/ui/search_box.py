"""The sidebar search: type a company name, a ticker or an ISIN and pick a match."""

from __future__ import annotations

import time

import streamlit as st
from streamlit_searchbox import st_searchbox

from .. import config, watchlist
from ..cache import DiskCache
from ..data.directory import UsDirectory
from ..data.edgar import EdgarClient
from ..data.registers import Registers, RegisterError
from ..data.search import suggest
from ..portfolio.resolve import Resolver, StrictResolver

SEARCH_KEY = "company_search"
# Per use of the box: (search box state, company waiting for a share pick, share picker)
KEYS = {
    "open": (SEARCH_KEY, "pick_company", "_w_pick_share"),  # Stock analysis: open the company
    "watch": ("watch_search", "pick_company_watch", "_w_pick_share_watch"),  # Watchlist: add it
}
_sec_failed_at: dict[str, float] = {}


@st.cache_resource(ttl=6 * 3600, show_spinner=False)
def _directory(user_agent: str) -> UsDirectory:
    return UsDirectory(EdgarClient(user_agent, DiskCache(config.CACHE_DIR)).company_list())


def _us_directory(user_agent: str) -> tuple[UsDirectory | None, str]:
    if not user_agent or "@" not in user_agent:
        return None, "Add your SEC contact under Settings to search US companies by name."
    if time.time() - _sec_failed_at.get(user_agent, 0) < 300:
        return None, "SEC's company list couldn't be loaded. You can still type a US ticker."
    try:
        return _directory(user_agent), ""
    except Exception:
        _sec_failed_at[user_agent] = time.time()
        return None, "SEC's company list couldn't be loaded. You can still type a US ticker."


def _search(term: str, user_agent: str = "") -> list[tuple[str, dict]]:
    # Not cached here on purpose: the US list is searched in memory, and European
    # answers are cached on disk by Registers, except failures, which retry later.
    term = (term or "").strip()
    if not term:
        return []
    us, note = _us_directory(user_agent)
    eu = Registers(DiskCache(config.CACHE_DIR), timeout=8)
    return [(s.label, dict(s.__dict__)) for s in suggest(term, us, eu, note)]


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def _listings(lei: str, country: str, strict: bool = False) -> list[tuple[str, str]]:
    # Raises RegisterError when a register can't be reached; errors aren't cached, so it retries next time.
    cache = DiskCache(config.CACHE_DIR)
    resolver = StrictResolver(cache) if strict else Resolver(cache)  # strict-terms mode: no Yahoo
    return Registers(cache).listings_for(lei, country, resolve=resolver.resolve)


def _choose(ident: str, name: str, action: str) -> None:
    ss = st.session_state
    box_key, pick_key, _ = KEYS[action]
    ss.pop(pick_key, None)
    if action == "watch":
        watchlist.add(ident, name)
        ss.pop(box_key, None)  # an empty box, ready for the next company
    else:
        ss["active"] = ident
        ss["back_to"] = None
    st.rerun()  # the whole page, not just the search box


def _on_pick(value: dict | None, action: str = "open") -> None:
    if not value:
        return
    if value.get("kind") in ("us", "eu", "isin", "ticker") and value.get("ident"):
        _choose(value["ident"], value.get("name", ""), action)
    elif value.get("kind") == "company":
        st.session_state[KEYS[action][1]] = value


def reset() -> None:
    """Empty the box, e.g. when the portfolio page opens a company."""
    st.session_state.pop(SEARCH_KEY, None)
    st.session_state.pop("pick_company", None)


@st.fragment
def search_panel(user_agent: str, action: str = "open") -> None:
    """The search box. action "open" analyses the pick; "watch" adds it to the watchlist."""
    # A fragment: typing reruns only this box, not the whole page.
    box_key, pick_key, radio_key = KEYS[action]
    st_searchbox(
        _search,
        placeholder="Name, ticker or ISIN",
        label="Find a company" if action == "open" else "Add a company",
        key=box_key,
        debounce=350,
        rerun_scope="fragment",
        submit_function=lambda value: _on_pick(value, action),
        help="US companies are searched on your computer, in SEC's list. For European companies, the name you "
             "type (3+ letters) is looked up in ESMA's and GLEIF's official registers. Tickers and ISINs work "
             "as they are.",
        user_agent=user_agent,
    )
    pick = st.session_state.get(pick_key)
    if not pick:
        return
    with st.spinner(f"Looking up the shares of {pick['name']}…"):
        try:
            options = _listings(pick["lei"], pick.get("country", ""),
                                st.session_state.get("price_source") == "official")
        except RegisterError:
            st.caption("Couldn't reach the registers to list its shares. Try again in a moment, or type its ISIN.")
            return
    if not options:
        st.caption(f"No listed shares found for {pick['name']}. Try its ISIN, from your broker app "
                   "or the company's investor page.")
        return
    labels = dict(options)
    choice = st.radio(f"Shares of {pick['name']}", list(labels), index=None, format_func=labels.get,
                      key=radio_key)
    if choice:
        st.session_state.pop(radio_key, None)
        _choose(choice, pick["name"], action)
