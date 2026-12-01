"""Developer tool: check Tiingo and Alpha Vantage with your own keys (strict-terms mode).

Uses 1 Tiingo request and 3 Alpha Vantage requests (out of your 25 a day), and
writes data/probe_prices.json. Your keys are never written to the file.

Run from the project folder (with .venv active), after adding both keys to .env:
    python tools/probe_prices.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from value_lens.cache import DiskCache  # noqa: E402
from value_lens.data import official  # noqa: E402

OUT = ROOT / "data" / "probe_prices.json"
EUROPE = [("DK0062498333", "NOVO NORDISK A/S", "DKK"), ("DE0007164600", "SAP SE", "EUR")]


def summary(mkt) -> dict:
    p = mkt.prices
    return {"points": len(p), "first": str(p.index.min())[:10] if len(p) else None,
            "last": str(p.index.max())[:10] if len(p) else None, "last_price": float(p.iloc[-1]) if len(p) else None,
            "currency": mkt.currency, "dividends": len(mkt.dividends),
            "splits": {str(k)[:10]: float(v) for k, v in mkt.splits.items()}}


def main() -> int:
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    tiingo_key, av_key = official.keys()
    report: dict = {"generated": time.strftime("%Y-%m-%d %H:%M"), "tiingo": {}, "alphavantage": {}}
    cache = DiskCache(Path(tempfile.mkdtemp()))  # fresh, so the services are really asked

    print("Tiingo (KO)...")
    if not tiingo_key:
        report["tiingo"] = {"error": "TIINGO_API_KEY isn't set in .env"}
    else:
        try:
            mkt, notes = official.tiingo_market("KO", cache, tiingo_key)
            report["tiingo"] = {"KO": summary(mkt), "notes": notes}
        except Exception as exc:
            report["tiingo"] = {"error": repr(exc)}
    print(" ", report["tiingo"])

    print("Alpha Vantage (searches and one price history; about 40 seconds)...")
    if not av_key:
        report["alphavantage"] = {"error": "ALPHAVANTAGE_API_KEY isn't set in .env"}
    else:
        client = official.AlphaVantage(av_key, cache)
        for isin, name, cur in EUROPE:
            entry: dict = {}
            try:
                matches = client.search(official.search_words(name))
                entry["matches"] = matches[:10]
                best = official.pick_listing(matches, isin, cur)
                entry["picked"] = best
                if best and isin == EUROPE[0][0]:
                    mkt, notes = client.market(best["symbol"], best["currency"])
                    entry["prices"] = summary(mkt)
                    entry["notes"] = notes
            except Exception as exc:
                entry["error"] = repr(exc)
            report["alphavantage"][isin] = entry
            print(f"  {name}: picked {(entry.get('picked') or {}).get('symbol')}", entry.get("error", ""))
        report["alphavantage"]["requests_used_today"] = official.usage_today().used

    text = json.dumps(report, indent=1, ensure_ascii=False, default=str)
    for key in (tiingo_key, av_key):
        if key:
            text = text.replace(key, "<your key>")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    print(f"\nWrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
