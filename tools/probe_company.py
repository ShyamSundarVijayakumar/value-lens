"""Developer tool: show what each source returns for one company.

For an ISIN or US ticker it lists, step by step:
  - Yahoo Finance: the symbol found, which statement rows came back, and the key rows by year
    (EPS, average shares, profit for shareholders, the balance sheet's share count)
  - the EU filings database: the company's LEI, how many reports it has, and EPS, profit and shares by year
  - the final yearly figures Value Lens uses, where each year came from, and any notes

Everything is downloaded fresh (nothing from the local cache) and written to
data/probe_company_<ISIN or ticker>.json. The file holds only public company data,
never your SEC contact or keys. Send it to Claude if figures are missing.

Run from the project folder (with .venv active), one or more companies:
    python tools/probe_company.py DE0007100000 DE0007664039
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from value_lens import config  # noqa: E402
from value_lens.cache import DiskCache  # noqa: E402
from value_lens.data import edgar, europe, loader, market  # noqa: E402
from value_lens.data.models import ISIN_RE  # noqa: E402

KEY_ROWS = ["Diluted EPS", "Basic EPS", "Diluted Average Shares", "Basic Average Shares",
            "Net Income Common Stockholders", "Net Income", "Total Revenue", "Ordinary Shares Number",
            "Share Issued", "Treasury Shares Number", "Stockholders Equity"]


def _error(exc: Exception) -> str:
    return f"{exc.__class__.__name__}: {exc}"[:300]


def probe(ident: str, user_agent: str) -> dict:
    ident = ident.strip().upper()
    out: dict = {"identifier": ident}
    try:
        import yfinance as yf
        out["yfinance_version"] = yf.__version__
    except ImportError:
        out["yfinance_version"] = None

    # 1. Yahoo Finance
    symbol = ident
    if ISIN_RE.match(ident):
        from value_lens.portfolio.resolve import Resolver

        res = Resolver(cache=DiskCache(config.CACHE_DIR / "probe"), overrides={}).resolve(ident)
        out["yahoo_symbol"] = res.ticker
        out["yahoo_lookup"] = res.source
        symbol = res.ticker
    yahoo: dict = {}
    if symbol:
        try:
            raw = market._download(symbol, statements=True)
            yahoo["prices"] = len(raw.get("prices") or {})
            yahoo["currency"] = raw.get("currency")
            yahoo["financial_currency"] = raw.get("financial_currency")
            for table, by_date in (raw.get("statements") or {}).items():
                years = sorted(by_date)
                rows = sorted({r for d in years for r in by_date[d]})
                yahoo[table] = {
                    "years": years,
                    "row_count": len(rows),
                    "all_rows": rows,
                    "key_rows": {r: {d: by_date[d].get(r) for d in years} for r in KEY_ROWS if r in rows},
                }
            found = {r for t in (raw.get("statements") or {}).values() for d in t.values() for r in d}
            yahoo["key_rows_missing"] = [r for r in KEY_ROWS if r not in found]
            if not raw.get("statements"):
                yahoo["statements"] = "none came back"
        except Exception as exc:
            yahoo["error"] = _error(exc)
    else:
        yahoo["error"] = f"no Yahoo symbol found ({out.get('yahoo_lookup')})"
    out["yahoo"] = yahoo

    # 2. EU filings database (ESEF annual reports), for European ISINs
    if ISIN_RE.match(ident) and not ident.startswith("US"):
        cache = DiskCache(Path(tempfile.mkdtemp()))
        eu: dict = {}
        try:
            lei = europe.lookup_lei(ident, cache)
            eu["lei"] = lei[0] if lei else None
            eu["legal_name"] = lei[1] if lei else None
            if lei:
                xo = europe.XbrlOrg(cache)
                filings = xo.filings(lei[0])
                eu["filings_found"] = len(filings)
                eu["period_ends"] = sorted({f.get("period_end") for f in filings if f.get("period_end")})
                mmdd = loader.filings_mmdd(filings)
                annual = europe.annual_filings(filings, mmdd)[: europe.MAX_REPORTS]
                eu["annual_reports_used"] = [a.get("period_end") for a in annual]
                reports = [(a, xo.report_facts(a["json_url"])) for a in annual]
                if reports:
                    cf = europe.esef_to_companyfacts(reports)
                    cur = edgar.reporting_currency(cf, "ifrs-full")
                    eu["currency"] = cur
                    if cur:
                        v, _, _ = edgar.parse_company_facts(cf, "ifrs-full", cur)
                        cols = [c for c in ("eps", "net_income", "shares", "revenue") if c in v.columns]
                        eu["by_year"] = {d.strftime("%Y-%m-%d"): {c: (None if v.loc[d, c] != v.loc[d, c] else
                                                                     float(v.loc[d, c])) for c in cols}
                                         for d in v.index}
        except Exception as exc:
            eu["error"] = _error(exc)
        out["eu_filings_database"] = eu

    # 3. What Value Lens ends up using
    try:
        config.CACHE_DIR = Path(tempfile.mkdtemp())  # fresh downloads for this step too
        cd = loader.load_company(ident, user_agent)
        cols = [c for c in ("eps", "net_income", "shares", "revenue", "equity") if c in cd.annual.columns]
        out["value_lens"] = {
            "name": cd.name,
            "currency": cd.currency,
            "years": {d.strftime("%Y-%m-%d"): {c: (None if cd.annual.loc[d, c] != cd.annual.loc[d, c] else
                                                   float(cd.annual.loc[d, c])) for c in cols}
                      for d in cd.annual.index},
            "year_sources": cd.year_sources,
            "notes": cd.notes,
            "shares_outstanding": cd.shares_outstanding,
        }
    except Exception as exc:
        out["value_lens"] = {"error": _error(exc)}
    return out


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    user_agent = os.getenv("SEC_USER_AGENT", "").strip().strip('"')
    original_cache = config.CACHE_DIR
    for ident in argv:
        print(f"{ident}...")
        started = time.time()
        report = {"generated": time.strftime("%Y-%m-%d %H:%M"), **probe(ident, user_agent)}
        config.CACHE_DIR = original_cache
        report["seconds"] = round(time.time() - started, 1)
        yahoo = report.get("yahoo", {})
        inc = yahoo.get("income_stmt", {})
        if yahoo.get("error") or not inc:
            print(f"  Yahoo: {yahoo.get('error') or 'no income statement came back'}")
        else:
            print(f"  Yahoo: {report.get('yahoo_symbol') or ident}, income rows {inc.get('row_count', 0)}, "
                  f"missing key rows: {', '.join(yahoo.get('key_rows_missing', [])) or 'none'}")
        eu = report.get("eu_filings_database")
        if eu is not None:
            print(f"  EU filings database: LEI {eu.get('lei')}, reports {eu.get('filings_found', 0)}, "
                  f"used {len(eu.get('annual_reports_used', []))}{', error ' + eu['error'] if eu.get('error') else ''}")
        vl = report.get("value_lens", {})
        eps_years = [d[:4] for d, row in (vl.get("years") or {}).items() if row.get("eps") is not None]
        print(f"  Value Lens: years with EPS {', '.join(eps_years) or 'none'}"
              f"{'; error ' + vl['error'] if vl.get('error') else ''}")
        path = ROOT / "data" / f"probe_company_{ident.strip().upper()}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
        print(f"  Saved {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
