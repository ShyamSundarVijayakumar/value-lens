"""Your watchlist: companies you want to keep an eye on.

Saved in data/watchlist.csv on your computer. Git ignores data/, so the list
never reaches GitHub. Each company keeps the last verdict Value Lens gave it,
so the Watchlist page can flag a change, e.g. from fairly valued to
undervalued. You can open the file in Excel; keep the column names as they are.
"""

from __future__ import annotations

import csv
from dataclasses import asdict, dataclass, fields
from datetime import date, timedelta

from . import config
from .data.models import ISIN_RE

CHANGE_DAYS = 14  # how long a verdict change stays flagged


@dataclass
class Item:
    id: str  # US ticker, or ISIN for a European company
    name: str = ""
    added: str = ""  # dates as YYYY-MM-DD
    note: str = ""
    verdict: str = ""  # last verdict seen: undervalued, fair, overvalued or unknown
    verdict_since: str = ""
    previous_verdict: str = ""  # the verdict before that, if it changed

    def changed_recently(self, today: date | None = None, days: int = CHANGE_DAYS) -> bool:
        if not self.previous_verdict or not self.verdict_since:
            return False
        try:
            since = date.fromisoformat(self.verdict_since)
        except ValueError:
            return False
        return (today or date.today()) - since <= timedelta(days=days)


COLUMNS = [f.name for f in fields(Item)]


def path():
    return config.DATA_DIR / "watchlist.csv"


def normalize_id(ident: str) -> str:
    """'brk.b' -> 'BRK-B' (SEC's spelling); ISINs in capitals."""
    ident = (ident or "").strip().upper()
    return ident if ISIN_RE.match(ident) else ident.replace(".", "-")


def watch_id(cd) -> str:
    """The identifier that reopens this company: the ISIN for Europe, the ticker for the US."""
    isin = (cd.isin or "").strip().upper()
    if ISIN_RE.match(isin) and not isin.startswith("US"):
        return isin
    return normalize_id(cd.ticker)


def load() -> list[Item]:
    try:
        with open(path(), newline="", encoding="utf-8-sig") as fh:  # -sig: Excel adds a BOM
            rows = list(csv.DictReader(fh))
    except FileNotFoundError:
        return []
    items, seen = [], set()
    for row in rows:
        ident = normalize_id(row.get("id") or "")
        if not ident or ident in seen:
            continue
        seen.add(ident)
        items.append(Item(ident, **{c: (row.get(c) or "").strip() for c in COLUMNS if c != "id"}))
    return items


def save(items: list[Item]) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(asdict(i) for i in items)
    tmp.replace(p)


def contains(ident: str) -> bool:
    ident = normalize_id(ident)
    return any(i.id == ident for i in load())


def get(ident: str) -> Item | None:
    ident = normalize_id(ident)
    return next((i for i in load() if i.id == ident), None)


def add(ident: str, name: str = "", today: date | None = None) -> None:
    items = load()
    ident = normalize_id(ident)
    if ident and all(i.id != ident for i in items):
        items.append(Item(ident, name=name, added=(today or date.today()).isoformat()))
        save(items)


def remove(ident: str) -> None:
    ident = normalize_id(ident)
    items = load()
    kept = [i for i in items if i.id != ident]
    if len(kept) != len(items):
        save(kept)


def update_verdicts(items: list[Item], verdicts: dict[str, str | None],
                    today: date | None = None) -> list[Item]:
    """Record today's verdicts. Returns the items whose verdict changed just now.

    A company's first verdict isn't a change. A company that couldn't be loaded
    (verdict None) keeps its last verdict.
    """
    day = (today or date.today()).isoformat()
    changed = []
    for item in items:
        new = verdicts.get(item.id)
        if not new or new == item.verdict:
            continue
        if item.verdict:
            item.previous_verdict = item.verdict
            changed.append(item)
        item.verdict, item.verdict_since = new, day
    return changed
