"""Developer tool: check smart search and ECB rates against the real services.

Runs the app's own search code for a few names, records each raw answer
(shortened) and what the app made of it, and writes data/probe_search.json.
If European search or exchange rates misbehave, send that file to whoever
maintains the code. It holds only public reference data, plus nothing about
you except that the SEC contact is replaced by "<your SEC contact>".

Run from the project folder (with .venv active):
    python tools/probe_search.py
Takes about a minute.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from value_lens.cache import DiskCache  # noqa: E402
from value_lens.data import fx  # noqa: E402
from value_lens.data.directory import UsDirectory  # noqa: E402
from value_lens.data.edgar import EdgarClient  # noqa: E402
from value_lens.data.registers import Registers  # noqa: E402
from value_lens.data import search  # noqa: E402

OUT = ROOT / "data" / "probe_search.json"
TERMS = ["novo nord", "siemens", "nestle", "asml", "volkswagen", "shell", "coca cola", "berkshire"]
LEIS = {"Siemens": ("W38RGI023J3WT1HWRP32", "DE"), "Novo Nordisk": ("549300DAQ1CVT6CXN342", "DK")}


class Recorder(requests.Session):
    """A requests session that keeps a short copy of every answer."""

    def __init__(self, log: list):
        super().__init__()
        self.log = log
        self.headers.update({"Accept": "application/json, application/vnd.api+json",
                             "User-Agent": "Value Lens (personal, educational use)"})

    def get(self, url, **kw):
        t0 = time.time()
        try:
            r = super().get(url, **kw)
        except Exception as exc:
            self.log.append({"url": url, "params": kw.get("params"), "error": repr(exc)})
            raise
        self.log.append({"url": r.url, "status": r.status_code, "seconds": round(time.time() - t0, 2),
                         "content_type": r.headers.get("content-type"), "body_start": r.text[:3000]})
        time.sleep(0.5)  # polite
        return r


def main() -> int:
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    ua = os.getenv("SEC_USER_AGENT", "")
    report: dict = {"generated": time.strftime("%Y-%m-%d %H:%M"), "registers_raw": [], "search": {},
                    "listings": {}, "ecb": {}, "sec": {}}
    cache = DiskCache(Path(tempfile.mkdtemp()))  # fresh, so every answer is really fetched

    print("SEC company list...")
    us = None
    try:
        listings = EdgarClient(ua, cache).company_list()
        us = UsDirectory(listings)
        report["sec"] = {"count": len(listings), "first": [x.__dict__ for x in listings[:3]]}
    except Exception as exc:
        report["sec"] = {"error": repr(exc)}

    print("European search (ESMA FIRDS + GLEIF)...")
    reg = Registers(cache, Recorder(report["registers_raw"]), timeout=30)
    for term in TERMS:
        search._eu_down_until = 0.0  # try every term, even after a failure
        try:
            report["search"][term] = [s.label for s in search.suggest(term, us, reg, "no SEC list")]
        except Exception as exc:
            report["search"][term] = {"error": repr(exc)}
        print(f"  {term}: {report['search'][term]}")
    for name, (lei, country) in LEIS.items():
        try:
            report["listings"][name] = reg.listings_for(lei, country)
        except Exception as exc:
            report["listings"][name] = {"error": repr(exc)}

    print("ECB exchange rates...")
    try:
        r = requests.get(fx.ECB_URL, timeout=30, headers={"Accept": "text/csv"})
        report["ecb"]["status"] = r.status_code
        report["ecb"]["body_start"] = r.text[:1500]
        table = fx.parse_ecb_csv(r.text)
        report["ecb"]["parsed"] = {"date": table["date"], "currencies": sorted(table["rates"])}
        report["ecb"]["DKK_to_USD"] = fx._cross(table, "DKK", "USD")
    except Exception as exc:
        report["ecb"]["error"] = repr(exc)

    text = json.dumps(report, indent=1, ensure_ascii=False)
    if ua:
        text = text.replace(ua, "<your SEC contact>")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    print(f"\nWrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
