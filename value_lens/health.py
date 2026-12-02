"""Is each outside data source still answering normally?

Every request to an outside source reports how it went. When a source refuses
(HTTP 401, 402, 403, 410 or 451), keeps asking us to slow down (429), or sends
data in a shape Value Lens no longer understands, the app shows a banner so you
can check that source's terms (see DATA_SOURCES.md). The log is a small file in
.cache/ on your computer and is never sent anywhere.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass

from . import config

OK, REFUSED, THROTTLED, FORMAT, OFFLINE, ERROR = "ok", "refused", "throttled", "format", "offline", "error"

# A refusal or format change stays on screen until the source answers normally
# again, or for this long at most.
SHOW_FOR_S = 14 * 24 * 3600
# One 429 is normal; this many in a row means the limits may have changed.
THROTTLE_ALERT_AFTER = 3


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    terms_url: str
    used_for: str
    watch: bool = True  # False: the weekly terms watch skips it (its page changes with every data update)


SOURCES: dict[str, Source] = {s.key: s for s in [
    Source("sec", "SEC EDGAR", "https://www.sec.gov/os/accessing-edgar-data",
           "US annual reports and the US company list"),
    Source("yahoo", "Yahoo Finance", "https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html",
           "prices, dividends and recent European statements"),
    Source("gleif", "GLEIF", "https://www.gleif.org/en/meta/lei-data-terms-of-use",
           "European company names and LEI codes"),
    Source("esma", "ESMA FIRDS", "https://registers.esma.europa.eu/publication/legalNoticePage",
           "finding European shares in search"),
    Source("xbrl", "filings.xbrl.org", "https://filings.xbrl.org/about.html",
           "EU annual reports (ESEF)"),
    Source("ecb", "ECB", "https://www.ecb.europa.eu/stats/ecb_statistics/governance_and_quality_framework/html/"
                         "usage_policy.en.html",
           "exchange rates"),
    Source("tiingo", "Tiingo", "https://www.tiingo.com/about/terms",
           "US prices in strict-terms mode"),
    Source("alphavantage", "Alpha Vantage", "https://www.alphavantage.co/terms_of_service/",
           "European prices in strict-terms mode"),
    Source("oecd", "OECD", "https://www.oecd.org/en/about/terms-conditions.html",
           "Indian share prices (India property page)"),
    Source("bis", "BIS", "https://www.bis.org/terms_statistics.htm",
           "rupees per US dollar (India property page)"),
    Source("worldbank", "World Bank", "https://www.worldbank.org/en/about/legal/terms-of-use-for-datasets",
           "gold prices and Indian inflation (India property page)"),
    Source("kenfrench", "Kenneth R. French Data Library",
           "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html",
           "world stock returns (India property page)", watch=False),
]}

_lock = threading.Lock()


def status_for_http(code: int) -> str:
    """What an HTTP status code says about the source (not about one company)."""
    if code in (401, 402, 403, 410, 451):
        return REFUSED
    if code == 429:
        return THROTTLED
    if 200 <= code < 400:
        return OK
    return ERROR  # 404 or a server error: not by itself a sign the rules changed


def _path():
    return config.CACHE_DIR / "health.json"


def _read() -> dict:
    try:
        return json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(data: dict) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)


def record(source: str, status: str, detail: str = "") -> None:
    """Remember how the latest request to `source` went. Never raises."""
    try:
        with _lock:
            data = _read()
            entry = data.get(source, {})
            now = time.time()
            if status == OK:
                if entry.get("status") == OK and now - entry.get("last_ok", 0) < 600:
                    return  # nothing new to say; skip the disk write
                entry.update(status=OK, last_ok=now, count=0, detail="")
            else:
                entry["count"] = entry.get("count", 0) + 1 if entry.get("status") == status else 1
                if entry.get("status") != status:
                    entry["since"] = now
                entry.update(status=status, detail=detail[:200], last_problem=now)
            data[source] = entry
            _write(data)
    except Exception:
        pass


def record_http(source: str, code: int) -> None:
    record(source, status_for_http(code), f"HTTP {code}")


@dataclass(frozen=True)
class Problem:
    source: Source
    status: str
    since: float
    detail: str

    @property
    def message(self) -> str:
        when = time.strftime("%d %b %Y", time.localtime(self.since))
        name = self.source.name
        if self.status == REFUSED:
            text = (f"{name} has been refusing Value Lens's requests ({self.detail}) since {when}. "
                    "Its access rules or terms may have changed, so check them before relying on it again.")
            if self.source.key == "sec":
                text += " Also make sure the SEC contact in Settings has your name and a real email."
            if self.source.key == "yahoo":
                text += " Updating the yfinance library (pip install -U yfinance) often fixes this."
            return text
        if self.status == THROTTLED:
            return (f"{name} keeps asking Value Lens to slow down (HTTP 429) since {when}. Wait a while; "
                    "if it continues, its usage limits may have changed.")
        return (f"{name} sent data in a shape Value Lens doesn't recognise (since {when}). The service may have "
                "changed. Features that use it fall back to other sources until the app is updated.")


def problems(now: float | None = None) -> list[Problem]:
    """Sources that need your attention: refused, format changed, or throttled again and again."""
    now = now or time.time()
    out = []
    for key, entry in _read().items():
        source = SOURCES.get(key)
        status = entry.get("status")
        if source is None or now - entry.get("last_problem", 0) > SHOW_FOR_S:
            continue
        if status in (REFUSED, FORMAT) or (status == THROTTLED and entry.get("count", 0) >= THROTTLE_ALERT_AFTER):
            out.append(Problem(source, status, entry.get("since", now), entry.get("detail", "")))
    return out


def overview(now: float | None = None) -> list[tuple[Source, str, float | None]]:
    """(source, latest status or "unused", time of last good answer) for the Data sources panel."""
    data = _read()
    return [(s, data.get(k, {}).get("status", "unused"), data.get(k, {}).get("last_ok")) for k, s in SOURCES.items()]
