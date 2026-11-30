"""Developer tool: collect sample responses from the official sources planned for
smart search (v0.5), so it can be built and tested against their real formats.

Run from the project folder (with .venv active):
    python tools/probe_search.py

Writes data/probe_search.json (public reference data only). Takes about a minute.
Sources: GLEIF (company search, ISINs), ESMA FIRDS (instrument types),
SEC (company list with exchanges), ECB (exchange rates).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from urllib.parse import quote

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "probe_search.json"

QUERIES = ["nvid", "novo nord", "siemens", "berkshire", "nestl", "asml"]
LEIS = {
    "Novo Nordisk": "549300DAQ1CVT6CXN342",
    "Siemens": "W38RGI023J3WT1HWRP32",
    "ASML": "724500Y6DUVHQD6OXN27",
}
ISINS = ["DK0062498333", "DE0007236101", "NL0010273215", "CH0038863350"]

s = requests.Session()
s.headers["Accept"] = "application/json, application/vnd.api+json"


def grab(url, limit=6000, headers=None):
    t0 = time.time()
    try:
        r = s.get(url, timeout=40, headers=headers or {})
        body = r.text
        try:
            body = r.json()
        except ValueError:
            pass
        text = json.dumps(body) if not isinstance(body, str) else body
        return {"url": url, "status": r.status_code, "seconds": round(time.time() - t0, 2),
                "content_type": r.headers.get("content-type"),
                "body": body if len(text) <= limit else {"_truncated": True, "_preview": text[:limit]}}
    except Exception as exc:
        return {"url": url, "error": repr(exc)}
    finally:
        time.sleep(0.6)


def main():
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    ua = os.getenv("SEC_USER_AGENT", "")
    report = {"generated": time.strftime("%Y-%m-%d %H:%M"), "gleif": {}, "firds": {}, "sec": {}, "ecb": {}}

    print("GLEIF company search...")
    for q in QUERIES:
        qq = quote(q)
        report["gleif"][f"autocomplete:{q}"] = grab(
            f"https://api.gleif.org/api/v1/autocompletions?field=fulltext&q={qq}")
        report["gleif"][f"fuzzy:{q}"] = grab(
            f"https://api.gleif.org/api/v1/fuzzycompletions?field=entity.legalName&q={qq}")
        report["gleif"][f"records:{q}"] = grab(
            f"https://api.gleif.org/api/v1/lei-records?filter[fulltext]={qq}&page[size]=5", limit=8000)

    print("GLEIF ISINs per company...")
    for name, lei in LEIS.items():
        report["gleif"][f"isins:{name}"] = grab(
            f"https://api.gleif.org/api/v1/lei-records/{lei}/isins?page[size]=50", limit=8000)

    print("ESMA FIRDS instrument types...")
    base = "https://registers.esma.europa.eu/solr/esma_registers_firds/select"
    for isin in ISINS:
        report["firds"][f"isin:{isin}"] = grab(f"{base}?q=isin:{isin}&wt=json&rows=5", limit=8000)
    for name, lei in LEIS.items():
        report["firds"][f"issuer:{name}"] = grab(
            f"{base}?q=*:*&fq=lei:{lei}&wt=json&rows=10", limit=8000)
        report["firds"][f"issuer2:{name}"] = grab(
            f"{base}?q=gnr_issuer_lei:{lei}&wt=json&rows=10", limit=8000)
    report["firds"]["schema_sample"] = grab(f"{base}?q=*:*&wt=json&rows=2", limit=8000)

    if ua and "@" in ua:
        print("SEC company list with exchanges...")
        r = grab("https://www.sec.gov/files/company_tickers_exchange.json", limit=3000,
                 headers={"User-Agent": ua, "Accept-Encoding": "gzip, deflate"})
        report["sec"]["company_tickers_exchange"] = r
    else:
        report["sec"]["error"] = "SEC_USER_AGENT not set in .env"

    print("ECB exchange rates...")
    report["ecb"]["usd"] = grab(
        "https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A?lastNObservations=2&format=jsondata")
    report["ecb"]["several"] = grab(
        "https://data-api.ecb.europa.eu/service/data/EXR/D.USD+DKK+SEK+CHF+GBP.EUR.SP00.A"
        "?lastNObservations=1&format=csvdata")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print(f"\nDone. Saved {OUT} ({OUT.stat().st_size / 1e3:.0f} KB). Please upload this file in the chat.")


if __name__ == "__main__":
    main()
