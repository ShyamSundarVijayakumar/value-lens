"""Find US-listed companies by name or ticker, using SEC's own list.

SEC publishes every listed company's ticker, name and exchange in one file.
Value Lens downloads it once a week (with your SEC contact, as SEC asks) and
searches it on your computer, so what you type here isn't sent anywhere.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

# Main exchanges first; over-the-counter listings (often foreign ADRs) last.
EXCHANGE_RANK = {"NYSE": 0, "NASDAQ": 0, "CBOE": 1, "": 2, "OTC": 3}
PER_COMPANY = 2  # share classes shown per company, e.g. BRK-A and BRK-B


@dataclass(frozen=True)
class UsListing:
    cik: int
    name: str
    ticker: str
    exchange: str  # "" when unknown

    @property
    def label(self) -> str:
        return " · ".join(x for x in (self.name, self.ticker, self.exchange) if x)


def parse_listings(data) -> list[UsListing]:
    """Read either SEC file.

    company_tickers_exchange.json: {"fields": ["cik", "name", "ticker", "exchange"], "data": [[...], ...]}
    company_tickers.json:          {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}, ...}
    """
    out: list[UsListing] = []
    if isinstance(data, dict) and "fields" in data and "data" in data:
        cols = [str(f).lower() for f in data["fields"]]
        i_cik, i_name, i_tic = cols.index("cik"), cols.index("name"), cols.index("ticker")
        i_ex = cols.index("exchange") if "exchange" in cols else None
        for row in data["data"]:
            ticker = str(row[i_tic] or "").strip().upper()
            if ticker:
                ex = str(row[i_ex] or "").strip() if i_ex is not None else ""
                out.append(UsListing(int(row[i_cik]), str(row[i_name] or "").strip(), ticker, ex))
    elif isinstance(data, dict):
        for row in data.values():
            ticker = str(row.get("ticker") or "").strip().upper()
            if ticker:
                out.append(UsListing(int(row["cik_str"]), str(row.get("title") or "").strip(), ticker, ""))
    if not out:
        raise ValueError("SEC company list has an unexpected layout")
    return out


def normalize(text: str) -> str:
    """'Coca-Cola Co.' -> 'COCA COLA CO'; accents and punctuation removed."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().upper().replace("&", " AND ")
    return re.sub(r"[^A-Z0-9]+", " ", plain).strip()


def match_tier(term: str, *names: str) -> int:
    """0: a name starts with the typed text, 1: every typed word starts a word, 2: anything else."""
    query = normalize(term)
    words = query.split()
    best = 2
    for name in names:
        norm = normalize(name)
        if not norm:
            continue
        if norm.startswith(query) or norm.replace(" ", "").startswith(query.replace(" ", "")):
            return 0
        if words and all(any(nw.startswith(w) for nw in norm.split()) for w in words):
            best = 1
    return best


class UsDirectory:
    def __init__(self, listings: list[UsListing]):
        self.rows = []
        for item in listings:
            name = normalize(item.name)
            self.rows.append((item, name, name.replace(" ", ""), name.split(), item.ticker))

    def __len__(self) -> int:
        return len(self.rows)

    def search(self, term: str, limit: int = 6) -> list[UsListing]:
        query = normalize(term)
        if not query:
            return []
        compact, words = query.replace(" ", ""), query.split()
        ticker_q = term.strip().upper().replace(".", "-")
        scored = []
        for item, name, name_compact, name_words, ticker in self.rows:
            if ticker == ticker_q:
                tier = 0
            elif name.startswith(query) or name_compact.startswith(compact):
                tier = 1
            elif len(ticker_q) <= 5 and ticker.startswith(ticker_q):
                tier = 2
            elif all(any(nw.startswith(w) for nw in name_words) for w in words):
                tier = 3
            elif len(compact) >= 3 and compact in name_compact:
                tier = 4
            else:
                continue
            scored.append((tier, EXCHANGE_RANK.get(item.exchange.upper(), 2), len(name), len(ticker), ticker, item))
        scored.sort(key=lambda r: r[:5])
        out: list[UsListing] = []
        per_company: Counter = Counter()
        for *_, item in scored:
            if per_company[item.cik] >= PER_COMPANY:
                continue
            per_company[item.cik] += 1
            out.append(item)
            if len(out) >= limit:
                break
        return out

    def exact(self, ticker: str) -> UsListing | None:
        wanted = ticker.strip().upper().replace(".", "-")
        return next((item for item, *_, t in self.rows if t == wanted), None)
