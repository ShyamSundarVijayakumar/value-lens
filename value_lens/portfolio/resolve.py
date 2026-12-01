"""Turn ISINs into ticker symbols.

Order of preference:
1. Your own list in data/isin_tickers.csv (columns ISIN,Ticker). Always wins.
2. Yahoo Finance search, the same service that already supplies prices.
   Results are cached for 30 days in .cache/.
The data/ folder is in .gitignore, so your list never reaches GitHub.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .. import config
from ..cache import DiskCache
from ..data.demo import DEMO_ISINS
from .positions import Resolution

def overrides_file() -> Path:
    return config.DATA_DIR / "isin_tickers.csv"
SEARCH_MAX_AGE = 30 * 24 * 3600


def read_overrides(path: Path | None = None) -> dict[str, str]:
    path = path or overrides_file()
    if not path.exists():
        return {}
    df = pd.read_csv(path, dtype=str).fillna("")
    return {r["ISIN"].strip().upper(): r["Ticker"].strip().upper() for _, r in df.iterrows() if r["Ticker"].strip()}


def write_overrides(mapping: dict[str, str], path: Path | None = None) -> None:
    path = path or overrides_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = sorted((k, v) for k, v in mapping.items() if v)
    pd.DataFrame(rows, columns=["ISIN", "Ticker"]).to_csv(path, index=False)


def _pick(quotes: list[dict], isin: str) -> dict | None:
    if not quotes:
        return None
    if isin.startswith("US"):
        # Yahoo may list a US company on several exchanges (AAPL, APC.DE, ...).
        # The SEC lookup needs the plain US symbol, which has no suffix.
        for q in quotes:
            if "." not in q.get("symbol", ""):
                return q
    return quotes[0]


def yahoo_search(isin: str) -> list[dict]:
    import yfinance as yf

    from ..data.market import record_yahoo_error

    try:
        search = yf.Search(isin, max_results=8, news_count=0, lists_count=0, recommended=0)
    except Exception as exc:
        record_yahoo_error(exc)
        raise
    return [{"symbol": q.get("symbol", ""), "quoteType": q.get("quoteType", ""), "exchange": q.get("exchange", "")}
            for q in (search.quotes or [])]


class Resolver:
    def __init__(self, cache: DiskCache | None = None, overrides: dict[str, str] | None = None, search=None):
        self.cache = cache or DiskCache(config.CACHE_DIR)
        self.overrides = read_overrides() if overrides is None else overrides
        self.search = search or (lambda isin: yahoo_search(isin))

    def resolve(self, isin: str, demo: bool = False) -> Resolution:
        isin = isin.strip().upper()
        if demo:
            ticker, qt = DEMO_ISINS.get(isin, (None, None))
            return Resolution(ticker, qt, "demo" if ticker else "not found")
        if isin in self.overrides:
            cached = self.cache.get(f"isin:{isin}", SEARCH_MAX_AGE) or {}
            return Resolution(self.overrides[isin], cached.get("quoteType") or "EQUITY", "your ticker list")
        key = f"isin:{isin}"
        hit = self.cache.get(key, SEARCH_MAX_AGE)
        if hit is None:
            try:
                quote = _pick(self.search(isin), isin)
            except Exception:
                return Resolution(None, None, "search failed")  # not cached: try again next time
            hit = {"symbol": quote["symbol"] if quote else None, "quoteType": quote.get("quoteType") if quote else None}
            self.cache.set(key, hit)
        if not hit.get("symbol"):
            return Resolution(None, None, "not found")
        return Resolution(hit["symbol"], hit.get("quoteType"), "Yahoo search")


class StrictResolver:
    """ISIN -> ticker without Yahoo Finance (strict-terms mode).

    European shares are analysed by ISIN, so ESMA's register only has to say
    what the ISIN is (share, fund, bond). For US ISINs, GLEIF gives the
    company's name and SEC's list its ticker. Companies with several share
    classes (BRK-A, BRK-B) need the ticker set under Fix tickers.
    """

    def __init__(self, cache: DiskCache | None = None, user_agent: str = "", overrides: dict | None = None,
                 registers=None):
        from ..data.registers import Registers

        self.cache = cache or DiskCache(config.CACHE_DIR)
        self.user_agent = user_agent
        self.overrides = read_overrides() if overrides is None else overrides
        self.registers = registers or Registers(self.cache)

    def resolve(self, isin: str, demo: bool = False) -> Resolution:
        from ..data.registers import RegisterError, quote_type

        isin = isin.strip().upper()
        if demo:
            hit = DEMO_ISINS.get(isin)
            return Resolution(hit[0], hit[1], "demo") if hit else Resolution(None, None, "not found")
        if isin in self.overrides and isin.startswith("US"):
            return Resolution(self.overrides[isin], "EQUITY", "your list")
        if isin.startswith("US"):
            return self._us(isin)
        try:
            inst = self.registers.instrument(isin)
        except RegisterError:
            return Resolution(None, None, "search failed")
        if not inst:
            return Resolution(None, None, "not found")
        return Resolution(isin, quote_type(inst["cfi"]), "ESMA register")

    def _us(self, isin: str) -> Resolution:
        from ..data import DataError, europe
        from ..data.edgar import EdgarClient

        try:
            lei = europe.lookup_lei(isin, self.cache)
            if not lei:
                return Resolution(None, None, "not found")
            client = EdgarClient(self.user_agent, self.cache)
            hit = client.find_by_name([lei[1]])
            if not hit:
                return Resolution(None, None, "not found")
            tickers = sorted({x.ticker for x in client.company_list() if x.cik == hit[0]})
        except DataError:
            return Resolution(None, None, "search failed")
        except Exception:
            return Resolution(None, None, "search failed")
        if len(tickers) != 1:  # none, or several share classes: ask the user
            return Resolution(None, None, "several share classes" if tickers else "not found")
        return Resolution(tickers[0], "EQUITY", "SEC list")
