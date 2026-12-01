"""Smart search: one box for company names, tickers and ISINs.

US companies come from SEC's list, searched on your computer. European
companies come from ESMA's share register and GLEIF (see registers.py), asked
only once you've typed 3 letters. A ticker or ISIN typed in full always works.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

from .directory import UsDirectory, match_tier, normalize
from .models import ISIN_RE
from .registers import COUNTRY_NAMES, Registers, RegisterError

TICKER_RE = re.compile(r"^[A-Z]{1,5}([.-][A-Z]{1,2})?$")
EU_MIN_LETTERS = 3
EU_PAUSE_AFTER_FAILURE_S = 120  # don't make every keystroke wait for a register that's down
MAX_SUGGESTIONS = 10

_eu_down_until = 0.0


@dataclass(frozen=True)
class Suggestion:
    label: str
    kind: str  # "us", "eu", "isin", "ticker": analyse `ident`; "company": find its shares; "info": a note
    ident: str = ""
    name: str = ""
    lei: str = ""
    country: str = ""


def _eu_label(hit) -> str:
    country = COUNTRY_NAMES.get(hit.country, hit.country)
    if not hit.isin:
        return f"{hit.name} · {country} · find its shares"
    if hit.several and hit.line_name and hit.line_name != hit.name:
        return f"{hit.name} · {hit.line_name} · {hit.isin}"
    return f"{hit.name} · {hit.isin} · {country}"


def suggest(term: str, us: UsDirectory | None, eu: Registers | None, us_note: str = "",
            limit: int = 6, now: float | None = None) -> list[Suggestion]:
    global _eu_down_until
    term = term.strip()
    if not term:
        return []
    now = now or time.time()
    compact = term.upper().replace(" ", "")
    ranked: list[tuple[tuple, Suggestion]] = []
    notes: list[Suggestion] = []

    if ISIN_RE.match(compact):
        ranked.append(((-1, 0), Suggestion(f"Analyze ISIN {compact}", "isin", compact)))

    ticker_q = compact.replace(".", "-")
    if us is not None:
        for h in us.search(term, limit):
            tier = -1 if h.ticker == ticker_q else match_tier(term, h.name)
            ranked.append(((tier, 1), Suggestion(h.label, "us", h.ticker, h.name)))
    else:
        if TICKER_RE.match(compact):
            ranked.append(((0, 1), Suggestion(f"Analyze ticker {ticker_q}", "ticker", ticker_q)))
        if us_note:
            notes.append(Suggestion(us_note, "info"))

    wants_eu = len(normalize(term).replace(" ", "")) >= EU_MIN_LETTERS and not ISIN_RE.match(compact)
    if eu is not None and wants_eu:
        if now < _eu_down_until:
            notes.append(Suggestion("European search is paused for a moment (the registers didn't answer). "
                                    "You can still type an ISIN.", "info"))
        else:
            try:
                for h in eu.find(term, limit):
                    kind = "eu" if h.isin else "company"
                    tier = match_tier(term, h.name, h.line_name)
                    ranked.append(((tier, 2), Suggestion(_eu_label(h), kind, h.isin, h.name, h.lei, h.country)))
            except RegisterError:
                _eu_down_until = now + EU_PAUSE_AFTER_FAILURE_S
                notes.append(Suggestion("European search is unavailable right now. You can still type an ISIN.",
                                        "info"))

    ranked.sort(key=lambda r: r[0])  # stable: equal matches keep US before Europe
    return [s for _, s in ranked][:MAX_SUGGESTIONS] + notes
