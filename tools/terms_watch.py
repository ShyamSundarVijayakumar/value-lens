"""Weekly check: has any data source changed its terms page?

GitHub Actions runs this every Monday (.github/workflows/terms-watch.yml). For
each source in value_lens/health.py it downloads the terms page, keeps only the
readable text, and compares it with last week's fingerprint. It also follows the
official tax pages in value_lens/india/tax_tables.py (WATCH_PAGES), such as the
Cost Inflation Index, whose change means new figures to add. A fingerprint is
a list of short hashes, one per line of text, so no copy of the terms is
stored anywhere. If a page changed, or couldn't be read three weeks in a row,
the workflow opens a GitHub issue and GitHub emails you.

You can also run it yourself:
    python tools/terms_watch.py --state data/terms_fingerprints.json
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from value_lens.health import SOURCES  # noqa: E402  (after the path tweak above)
from value_lens.india.tax_tables import WATCH_PAGES  # noqa: E402

FAILURES_BEFORE_ALERT = 3
DEFAULT_AGENT = "Value Lens terms watch (personal, educational project)"
COPYRIGHT_LINE = re.compile(r"^(©|\(c\)|copyright\s*(©|\(c\)|\d{4}))", re.IGNORECASE)


class Watched(NamedTuple):
    key: str
    name: str
    url: str
    what: str  # a data source: what it's used for; a tax page: what to do when it changes
    tax_page: bool = False


def watched() -> list[Watched]:
    """Every page the watch follows: the data sources' terms (except ones marked watch=False) and the tax pages."""
    pages = [Watched(k, s.name, s.terms_url, s.used_for) for k, s in SOURCES.items() if s.watch]
    return pages + [Watched(f"page:{k}", name, url, todo, True) for k, name, url, todo in WATCH_PAGES]


def page_text(markup: str) -> list[str]:
    """The readable lines of a web page, without scripts, styles and menus."""
    markup = re.sub(r"(?is)<(script|style|noscript|svg|template|head)\b.*?</\1>", " ", markup)
    markup = re.sub(r"(?s)<!--.*?-->", " ", markup)
    markup = re.sub(r"(?i)<(br|/p|/div|/li|/h[1-6]|/tr|/section|/article)\b[^>]*>", "\n", markup)
    text = html.unescape(re.sub(r"<[^>]+>", " ", markup))
    lines = (re.sub(r"\s+", " ", line).strip() for line in text.splitlines())
    # Drop menu items, buttons and blanks, and copyright footers (their year changes every January).
    return [line for line in lines if len(line.split()) >= 4 and not COPYRIGHT_LINE.match(line)]


def fingerprint(lines: list[str]) -> dict:
    return {
        "sha256": hashlib.sha256("\n".join(lines).encode()).hexdigest(),
        "lines": [hashlib.sha256(line.encode()).hexdigest()[:12] for line in lines],
    }


def difference(old: dict, new: dict) -> tuple[int, int]:
    """(lines added, lines removed) between two fingerprints."""
    a, b = Counter(old.get("lines", [])), Counter(new.get("lines", []))
    return sum((b - a).values()), sum((a - b).values())


def fetch(url: str, agent: str) -> str:
    import requests

    resp = requests.get(url, timeout=60, headers={"User-Agent": agent, "Accept": "text/html"})
    resp.raise_for_status()
    return resp.text


def check(state: dict, fetcher, today: str | None = None) -> tuple[dict, list[str]]:
    """Compare every source with `state`. Returns the new state and the alerts (Markdown lines)."""
    today = today or date.today().isoformat()
    alerts: list[str] = []
    new_state = dict(state)
    for page in watched():
        key = page.key
        old = state.get(key) or {}
        what = "page" if page.tax_page else "terms page"
        try:
            lines = page_text(fetcher(page.url))
            if not lines:
                raise ValueError("no readable text on the page")
        except Exception as exc:
            failures = old.get("failures", 0) + 1
            new_state[key] = {**old, "failures": failures, "last_error": f"{exc.__class__.__name__}: {exc}"[:200]}
            if failures == FAILURES_BEFORE_ALERT:
                alerts.append(f"- **{page.name}**: its {what} couldn't be read {failures} weeks in a row "
                              f"({new_state[key]['last_error']}). Open {page.url} and check it yourself.")
            continue
        fp = fingerprint(lines)
        entry = {"url": page.url, **fp, "checked": today, "failures": 0}
        if old.get("url") != page.url or "sha256" not in old:
            entry["since"] = today  # first look (or a new address): just remember it
        elif old["sha256"] != fp["sha256"]:
            added, removed = difference(old, fp)
            entry["since"] = today
            change = f"{added} lines added, {removed} removed since {old.get('since', 'the last change')}"
            if page.tax_page:
                alerts.append(f"- **{page.name}**: {change}. {page.what} Read it: {page.url}")
            else:
                alerts.append(f"- **{page.name}** ({page.what}): {change}. Read it: {page.url}")
        else:
            entry["since"] = old.get("since", today)
        new_state[key] = entry
    return new_state, alerts


def report(alerts: list[str], today: str) -> str:
    return "\n".join([
        f"The weekly terms watch found something to look at ({today}).",
        "",
        *alerts,
        "",
        "What to do:",
        "1. Open each page and look for changes to price, rate limits, or who may use the data and how.",
        "2. If a source is no longer free or no longer allows personal use, stop using it: tell Claude in the "
        "Value Lens chat, or change the source in the code.",
        "3. Otherwise close this issue. The new version is already remembered, so you won't be told twice.",
        "",
        "A tax page (such as the Cost Inflation Index) usually changes because new figures were published: "
        "add them as its note says.",
        "",
        "Sources and their terms are listed in DATA_SOURCES.md.",
    ])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state", default="data/terms_fingerprints.json", help="fingerprints file (read and updated)")
    ap.add_argument("--report", help="write the issue text here if something changed")
    args = ap.parse_args(argv)

    state_path = Path(args.state)
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    sec_agent = os.environ.get("SEC_USER_AGENT") or DEFAULT_AGENT

    def fetcher(url: str) -> str:
        return fetch(url, sec_agent if "sec.gov" in url else DEFAULT_AGENT)

    today = date.today().isoformat()
    new_state, alerts = check(state, fetcher, today)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(new_state, indent=1), encoding="utf-8")

    names = {p.key: p.name for p in watched()}
    summary = [f"{names[k]}: " + ("couldn't read the page" if v.get("failures") else
                                  f"checked, unchanged since {v.get('since')}")
               for k, v in new_state.items() if k in names]
    print("\n".join(summary))
    if alerts:
        print("\nNeeds a look:\n" + "\n".join(alerts))
        if args.report:
            Path(args.report).write_text(report(alerts, today), encoding="utf-8")
    for var, text in (("GITHUB_OUTPUT", f"alert={'true' if alerts else 'false'}\n"),
                      ("GITHUB_STEP_SUMMARY", "### Terms watch\n\n" + "\n".join(f"- {s}" for s in summary) + "\n")):
        if os.environ.get(var):
            with open(os.environ[var], "a", encoding="utf-8") as fh:
                fh.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
