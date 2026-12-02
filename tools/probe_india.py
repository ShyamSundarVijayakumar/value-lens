"""Developer tool: check every data source of the India property page.

Downloads each series fresh (OECD, BIS, Kenneth R. French Data Library, World
Bank), prints what came back, and writes data/probe_india.json with the first
and last months and a few sample values. No keys are needed and nothing about
you is sent. Send Claude the file if a source fails.

Run from the project folder (with .venv active):
    python tools/probe_india.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from value_lens.cache import DiskCache  # noqa: E402
from value_lens.india import series as S  # noqa: E402

OUT = ROOT / "data" / "probe_india.json"


def describe(s) -> dict:
    if s is None or len(s) == 0:
        return {"points": 0}
    return {"points": len(s), "first": str(s.index.min()), "last": str(s.index.max()),
            "first_value": round(float(s.iloc[0]), 6), "last_value": round(float(s.iloc[-1]), 6)}


def main() -> int:
    cache = DiskCache(Path(tempfile.mkdtemp()))  # fresh, so every source is really asked
    report: dict = {"generated": time.strftime("%Y-%m-%d %H:%M")}
    jobs = [
        ("india_shares (OECD)", lambda: S.india_shares(cache)),
        ("rupees_per_dollar (BIS)", lambda: S.rupees_per_dollar(cache)),
        ("world_returns (Kenneth R. French)", lambda: S.world_returns(cache)),
        ("gold_dollars (World Bank)", lambda: S.gold_dollars(cache)),
        ("india_cpi (World Bank)", lambda: S.india_cpi(cache)),
    ]
    data = {}
    for name, job in jobs:
        print(f"{name}...")
        started = time.time()
        try:
            value = job()
            if isinstance(value, tuple):
                entry = {"developed": describe(value[0]), "us": describe(value[1])}
            else:
                entry = describe(value)
            data[name] = value
        except Exception as exc:
            entry = {"error": f"{exc.__class__.__name__}: {exc}"}
        entry["seconds"] = round(time.time() - started, 1)
        report[name] = entry
        print("  ", entry)

    gold, fx = data.get("gold_dollars (World Bank)"), data.get("rupees_per_dollar (BIS)")
    if gold is not None and fx is not None:
        dom = S.gold_rupees(gold, fx)
        report["gold_in_india_rs_per_10g"] = {str(p): round(float(v), 2) for p, v in dom.iloc[::120].items()}
        report["gold_in_india_rs_per_10g"]["latest " + str(dom.index.max())] = round(float(dom.iloc[-1]), 2)
    cpi = data.get("india_cpi (World Bank)")
    if cpi is not None:
        ratio, est = S.cpi_ratio(cpi, date(1990, 3, 15), date(2020, 6, 15))
        report["prices_rose_1990_to_2020"] = round(ratio, 2) if ratio else None
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {OUT.relative_to(ROOT)}")
    return 0 if all("error" not in v for k, v in report.items() if isinstance(v, dict) and "seconds" in v) else 1


if __name__ == "__main__":
    sys.exit(main())
