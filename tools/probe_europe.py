"""Developer tool: collect sample responses from the European data sources
(GLEIF, filings.xbrl.org, Yahoo Finance, SEC) to check their formats.
The test fixtures in tests/fixtures/europe_probe.json came from this script.

Run from the project folder (with .venv active):
    python tools/probe_europe.py

It writes data/probe_report.json (public company data only; your SEC contact
is used for the requests but not written to the file). Takes about a minute.
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "probe_report.json"

# Large, well-known companies from different countries and filing regimes.
SAMPLES = [
    ("DE0007164600", "SAP", "Germany, also files 20-F with the SEC"),
    ("DK0062498333", "Novo Nordisk B", "Denmark, also files 20-F with the SEC"),
    ("FR0000121014", "LVMH", "France, no SEC filings"),
    ("SE0017486889", "Atlas Copco A", "Sweden, no SEC filings"),
    ("CH0038863350", "Nestle", "Switzerland, not in the EU filing system"),
    ("NL0010273215", "ASML", "Netherlands, also files 20-F with the SEC"),
]
SEC_TICKERS = ["SAP", "NVO", "ASML"]

KEY_IFRS = [
    "Revenue", "RevenueFromContractsWithCustomers", "ProfitLoss", "ProfitLossAttributableToOwnersOfParent",
    "BasicEarningsLossPerShare", "DilutedEarningsLossPerShare", "CurrentAssets", "CurrentLiabilities", "Assets", "Liabilities", "Equity",
    "EquityAttributableToOwnersOfParent", "NoncurrentFinancialLiabilities", "NoncurrentPortionOfNoncurrentBorrowings",
    "LongtermBorrowings", "CashFlowsFromUsedInOperatingActivities", "PurchaseOfPropertyPlantAndEquipment",
    "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities", "DividendsPaidClassifiedAsFinancingActivities",
    "Goodwill", "IntangibleAssetsOtherThanGoodwill", "WeightedAverageShares",
    "AdjustedWeightedAverageShares", "NumberOfSharesOutstanding", "PaymentsToAcquireOrRedeemEntitysShares",
]

session = requests.Session()
session.headers["Accept"] = "application/json, application/vnd.api+json"


def short(obj, limit=4000):
    text = json.dumps(obj, default=str)
    return obj if len(text) <= limit else {"_truncated": True, "_preview": text[:limit]}


def get(url, **kw):
    r = session.get(url, timeout=40, **kw)
    return {"url": r.url, "status": r.status_code, "json": (r.json() if "json" in r.headers.get("content-type", "") else None),
            "text": None if "json" in r.headers.get("content-type", "") else r.text[:1500]}


def probe_gleif(isin):
    res = get(f"https://api.gleif.org/api/v1/lei-records?filter[isin]={isin}")
    data = (res["json"] or {}).get("data") or []
    lei = data[0]["id"] if data else None
    name = data[0]["attributes"]["entity"]["legalName"]["name"] if data else None
    return {"status": res["status"], "lei": lei, "name": name, "count": len(data)}


def probe_filings(lei):
    out = {"queries": {}}
    for label, url in [
        ("filings_by_entity_identifier", f"https://filings.xbrl.org/api/filings?filter[entity.identifier]={lei}&sort=-period_end&page[size]=20"),
        ("entity_by_identifier", f"https://filings.xbrl.org/api/entities?filter[identifier]={lei}"),
    ]:
        try:
            res = get(url)
            out["queries"][label] = {"status": res["status"], "body": short(res["json"] or res["text"], 6000)}
        except Exception as exc:
            out["queries"][label] = {"error": repr(exc)}

    # Follow the entity's filings link if the first query didn't work.
    filings = []
    q1 = out["queries"].get("filings_by_entity_identifier", {})
    body = q1.get("body") if isinstance(q1.get("body"), dict) else None
    if body and not body.get("_truncated"):
        filings = body.get("data") or []
    if not filings:
        try:
            ent = get(f"https://filings.xbrl.org/api/entities?filter[identifier]={lei}")["json"] or {}
            ents = ent.get("data") or []
            if ents:
                link = ents[0].get("relationships", {}).get("filings", {}).get("links", {}).get("related")
                if link:
                    link = link if link.startswith("http") else "https://filings.xbrl.org" + link
                    out["entity_filings_link"] = link
                    filings = (get(link)["json"] or {}).get("data") or []
        except Exception as exc:
            out["entity_filings_error"] = repr(exc)
    if not filings:
        try:  # last resort: fetch the full list once and look for this LEI
            res = get(f"https://filings.xbrl.org/api/filings?include=entity&filter[entity.identifier]={lei}")
            out["queries"]["filings_include_entity"] = {"status": res["status"], "body": short(res["json"], 3000)}
            filings = (res["json"] or {}).get("data") or []
        except Exception as exc:
            out["filings_include_error"] = repr(exc)

    out["filings"] = [{"id": f.get("id"), "attributes": short(f.get("attributes"), 1500)} for f in filings[:20]]

    # Download one xBRL-JSON report and keep the key facts.
    for f in filings:
        attrs = f.get("attributes") or {}
        json_url = attrs.get("json_url")
        if not json_url:
            continue
        url = json_url if json_url.startswith("http") else "https://filings.xbrl.org" + json_url
        try:
            r = session.get(url, timeout=90)
            doc = r.json()
        except Exception as exc:
            out["report_error"] = {"url": url, "error": repr(exc)}
            continue
        facts = doc.get("facts", {})
        key = {}
        for fid, fact in facts.items():
            concept = (fact.get("dimensions") or {}).get("concept", "")
            name = concept.split(":")[-1]
            if name in KEY_IFRS:
                key.setdefault(concept, [])
                if len(key[concept]) < 6:
                    key[concept].append(fact)
        concepts = sorted({(fct.get("dimensions") or {}).get("concept", "") for fct in facts.values()})
        out["report"] = {
            "url": url,
            "period_end": attrs.get("period_end"),
            "documentInfo": short(doc.get("documentInfo"), 3000),
            "fact_count": len(facts),
            "concept_count": len(concepts),
            "concepts_sample": concepts[:400],
            "key_facts": key,
        }
        break
    return out


def probe_yahoo(isin):
    import yfinance as yf

    out = {}
    s = yf.Search(isin, max_results=8, news_count=0, lists_count=0)
    out["search"] = [{"symbol": q.get("symbol"), "quoteType": q.get("quoteType"), "exchange": q.get("exchange"),
                      "shortname": q.get("shortname")} for q in (s.quotes or [])]
    if not out["search"]:
        return out
    sym = out["search"][0]["symbol"]
    t = yf.Ticker(sym)
    out["symbol"] = sym
    try:
        info = t.get_info()
        out["info"] = {k: info.get(k) for k in ("longName", "currency", "financialCurrency", "exchange", "country",
                                                 "sharesOutstanding", "bookValue", "trailingEps", "quoteType")}
    except Exception as exc:
        out["info_error"] = repr(exc)
    for name in ("income_stmt", "balance_sheet", "cashflow"):
        try:
            df = getattr(t, name)
            out[name] = {"columns": [str(c.date()) for c in df.columns], "rows": list(map(str, df.index)),
                         "values": json.loads(df.head(60).to_json(date_format="iso"))}
        except Exception as exc:
            out[name + "_error"] = repr(exc)
    try:
        h = t.history(period="max", auto_adjust=False, actions=True)
        out["history"] = {"first": str(h.index[0]), "last": str(h.index[-1]), "rows": len(h),
                          "last_close": float(h["Close"].iloc[-1]),
                          "dividends": int((h["Dividends"] > 0).sum()) if "Dividends" in h else None,
                          "splits": {str(k): float(v) for k, v in h["Stock Splits"][h["Stock Splits"] > 0].items()}
                          if "Stock Splits" in h else None}
    except Exception as exc:
        out["history_error"] = repr(exc)
    return out


def probe_sec(ua):
    out = {}
    s = requests.Session()
    s.headers.update({"User-Agent": ua, "Accept-Encoding": "gzip, deflate"})
    tickers = s.get("https://www.sec.gov/files/company_tickers.json", timeout=30).json()
    for tk in SEC_TICKERS:
        row = next((r for r in tickers.values() if r["ticker"] == tk), None)
        if not row:
            out[tk] = {"error": "not in SEC ticker list"}
            continue
        time.sleep(0.3)
        facts = s.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{int(row['cik_str']):010d}.json", timeout=60).json()
        tax = {k: sorted(v.keys())[:300] for k, v in facts.get("facts", {}).items()}
        sample = {}
        ifrs = facts.get("facts", {}).get("ifrs-full", {})
        for c in KEY_IFRS:
            if c in ifrs:
                units = ifrs[c].get("units", {})
                sample[c] = {u: rows[-8:] for u, rows in units.items()}
        out[tk] = {"cik": row["cik_str"], "title": row["title"], "taxonomies": list(tax), "concepts": tax,
                   "ifrs_samples": sample}
    return out


def main():
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    ua = os.getenv("SEC_USER_AGENT", "")
    report = {"generated": time.strftime("%Y-%m-%d %H:%M"), "python": sys.version.split()[0], "companies": {}}
    try:
        import yfinance
        report["yfinance"] = yfinance.__version__
    except Exception:
        pass

    for isin, name, note in SAMPLES:
        print(f"Checking {name} ({isin})...")
        entry = {"name": name, "note": note}
        for label, fn in [("gleif", lambda: probe_gleif(isin)), ("yahoo", lambda: probe_yahoo(isin))]:
            try:
                entry[label] = fn()
            except Exception:
                entry[label + "_error"] = traceback.format_exc(limit=3)
        lei = (entry.get("gleif") or {}).get("lei")
        if lei:
            try:
                entry["filings_xbrl_org"] = probe_filings(lei)
            except Exception:
                entry["filings_error"] = traceback.format_exc(limit=3)
        report["companies"][isin] = entry

    if ua and "@" in ua:
        print("Checking SEC filings for SAP, Novo Nordisk and ASML...")
        try:
            report["sec"] = probe_sec(ua)
        except Exception:
            report["sec_error"] = traceback.format_exc(limit=3)
    else:
        report["sec_error"] = "SEC_USER_AGENT not set in .env"

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print(f"\nDone. Saved {OUT} ({OUT.stat().st_size / 1e6:.1f} MB). Please upload this file in the chat.")


if __name__ == "__main__":
    main()
