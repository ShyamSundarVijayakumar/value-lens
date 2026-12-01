"""European companies by name, from two official registers.

ESMA FIRDS lists every share traded on an EU trading venue: its ISIN, name,
issuer (LEI) and venues. ESMA allows reuse of register data with the source
acknowledged. GLEIF gives each company's legal name and country; its LEI data
is public domain (CC0).

Only the name you type (3+ letters) and LEI codes are sent; nothing about you.
Answers are cached in .cache/ for a week.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date

import requests

from .. import health
from ..cache import DiskCache
from .directory import match_tier, normalize
from .models import ISIN_RE

GLEIF_API = "https://api.gleif.org/api/v1"
FIRDS_URL = "https://registers.esma.europa.eu/solr/esma_registers_firds/select"
FIRDS_FIELDS = ("isin,lei,gnr_full_name,gnr_cfi_code,mic,gnr_notional_curr_code,status,"
                "mrkt_trdng_trmination_date,mrkt_trdng_termination_date")
SHARES = "gnr_cfi_code:(ES* OR EP*)"  # ISO 10962: ordinary (ES) and preference (EP) shares
SEARCH_MAX_AGE = 7 * 24 * 3600
ENTITY_MAX_AGE = 30 * 24 * 3600
PER_ISSUER = 2  # share lines shown per company, e.g. ordinary and preference shares

COUNTRY_NAMES = {
    "AT": "Austria", "BE": "Belgium", "BG": "Bulgaria", "HR": "Croatia", "CY": "Cyprus", "CZ": "Czechia",
    "DK": "Denmark", "EE": "Estonia", "FI": "Finland", "FR": "France", "DE": "Germany", "GR": "Greece",
    "HU": "Hungary", "IE": "Ireland", "IT": "Italy", "LV": "Latvia", "LT": "Lithuania", "LU": "Luxembourg",
    "MT": "Malta", "NL": "Netherlands", "PL": "Poland", "PT": "Portugal", "RO": "Romania", "SK": "Slovakia",
    "SI": "Slovenia", "ES": "Spain", "SE": "Sweden", "IS": "Iceland", "LI": "Liechtenstein", "NO": "Norway",
    "CH": "Switzerland", "GB": "United Kingdom", "JE": "Jersey", "GG": "Guernsey", "IM": "Isle of Man",
    "MC": "Monaco", "FO": "Faroe Islands", "GI": "Gibraltar",
}
EUROPE = set(COUNTRY_NAMES)


class RegisterError(Exception):
    """A register couldn't be reached or answered in an unexpected way."""


@dataclass(frozen=True)
class Entity:
    lei: str
    name: str
    country: str  # legal address, two letters; "" if unknown
    category: str  # GENERAL, FUND, BRANCH, ...
    active: bool


@dataclass(frozen=True)
class ShareLine:
    """One share (ISIN) across all the venues it trades on."""
    isin: str
    name: str  # name in FIRDS, e.g. "NOVO NORDISK B A/S"
    lei: str  # the issuer
    currency: str
    venues: int
    preference: bool


@dataclass(frozen=True)
class EuHit:
    """A search answer: a share to analyse, or (if FIRDS is down) a company to look into."""
    name: str
    country: str
    lei: str
    isin: str = ""  # empty for a company-only answer
    line_name: str = ""
    several: bool = False  # the company has more than one share line in the answer


# ------------------------------------------------------------------ parsing

def _first(value) -> str:
    if isinstance(value, list):
        value = value[0] if value else ""
    return "" if value is None else str(value)


def firds_name_query(term: str) -> str | None:
    """Solr query for shares whose name starts with the typed words.

    Works whether FIRDS indexes names as whole strings or as words:
    the first half matches a whole-string prefix, the second word prefixes.
    """
    words = normalize(term).split()
    if not words or len("".join(words)) < 3:
        return None
    upper = "\\ ".join(words)
    title = "\\ ".join(w.capitalize() for w in words)
    tokens = " ".join(f"+{w}" for w in words[:-1]) + f" +{words[-1]}*"
    return f"(gnr_full_name:({upper}* OR {title}*) OR gnr_full_name:({tokens.strip()})) AND {SHARES}"


def parse_firds(payload: dict, today: str | None = None) -> list[ShareLine]:
    docs = payload["response"]["docs"]
    if not isinstance(docs, list):
        raise ValueError("FIRDS docs isn't a list")
    today = today or date.today().isoformat()
    groups: dict[str, dict] = {}
    for d in docs:
        isin = _first(d.get("isin")).strip().upper()
        cfi = _first(d.get("gnr_cfi_code")).strip().upper()
        if not ISIN_RE.match(isin) or cfi[:2] not in ("ES", "EP"):  # shares only
            continue
        g = groups.setdefault(isin, {"names": Counter(), "leis": Counter(), "curs": Counter(), "mics": set(),
                                     "live": False, "pref": cfi.startswith("EP")})
        name = _first(d.get("gnr_full_name")).strip()
        if name:
            g["names"][name] += 1
        if _first(d.get("lei")).strip():
            g["leis"][_first(d.get("lei")).strip().upper()] += 1
        if _first(d.get("gnr_notional_curr_code")).strip():
            g["curs"][_first(d.get("gnr_notional_curr_code")).strip().upper()] += 1
        g["mics"].add(_first(d.get("mic")).strip().upper())
        end = (_first(d.get("mrkt_trdng_trmination_date")) or _first(d.get("mrkt_trdng_termination_date")))[:10]
        status = _first(d.get("status")).strip().upper()
        if (not end or end >= today) and not status.startswith(("INAC", "TERM", "CANC", "EXP")):
            g["live"] = True
    lines = []
    for isin, g in groups.items():
        if not g["live"] or not g["leis"]:
            continue
        lines.append(ShareLine(
            isin=isin,
            name=g["names"].most_common(1)[0][0] if g["names"] else isin,
            lei=g["leis"].most_common(1)[0][0],
            currency=g["curs"].most_common(1)[0][0] if g["curs"] else "",
            venues=len(g["mics"] - {""}),
            preference=g["pref"],
        ))
    return lines


def parse_firds_instrument(payload: dict) -> dict | None:
    """Any instrument (share, fund, bond...) by ISIN: its CFI code, name, currency and issuer."""
    docs = payload["response"]["docs"]
    if not isinstance(docs, list):
        raise ValueError("FIRDS docs isn't a list")
    if not docs:
        return None
    pick = lambda field: Counter(_first(d.get(field)).strip() for d in docs if _first(d.get(field)).strip())  # noqa: E731
    cfi, name, cur, lei = (pick(f) for f in ("gnr_cfi_code", "gnr_full_name", "gnr_notional_curr_code", "lei"))
    top = lambda c: c.most_common(1)[0][0] if c else ""  # noqa: E731
    return {"cfi": top(cfi).upper(), "name": top(name), "currency": top(cur).upper(), "lei": top(lei).upper()}


def quote_type(cfi: str) -> str:
    """ISO 10962 category -> the security types the portfolio page uses."""
    cfi = (cfi or "").upper()
    if cfi[:2] in ("ES", "EP", "EC", "EF"):
        return "EQUITY"
    if cfi[:2] == "CE":
        return "ETF"
    if cfi[:1] == "C":
        return "MUTUALFUND"
    if cfi[:1] == "D":
        return "BOND"
    return "OTHER" if cfi else ""


def parse_gleif_records(payload: dict) -> list[Entity]:
    data = payload["data"]
    if not isinstance(data, list):
        raise ValueError("GLEIF data isn't a list")
    out = []
    for item in data:
        attrs = item.get("attributes") or {}
        ent = attrs.get("entity") or {}
        lei = str(attrs.get("lei") or item.get("id") or "").upper()
        if not lei:
            continue
        country = str((ent.get("legalAddress") or {}).get("country") or (ent.get("jurisdiction") or "")[:2]).upper()
        out.append(Entity(
            lei=lei,
            name=str((ent.get("legalName") or {}).get("name") or lei),
            country=country,
            category=str(ent.get("category") or "").upper(),
            active=str(ent.get("status") or "ACTIVE").upper() == "ACTIVE",
        ))
    return out


def parse_gleif_autocomplete(payload: dict) -> list[tuple[str, str | None]]:
    data = payload["data"]
    if not isinstance(data, list):
        raise ValueError("GLEIF data isn't a list")
    out = []
    for item in data:
        value = str((item.get("attributes") or {}).get("value") or "")
        rel = ((item.get("relationships") or {}).get("lei-records") or {}).get("data")
        lei = rel.get("id") if isinstance(rel, dict) else None
        out.append((value, str(lei).upper() if lei else None))
    return out


def parse_gleif_isins(payload: dict) -> list[str]:
    data = payload["data"]
    if not isinstance(data, list):
        raise ValueError("GLEIF data isn't a list")
    out = []
    for item in data:
        isin = str((item.get("attributes") or {}).get("isin") or item.get("id") or "").strip().upper()
        if ISIN_RE.match(isin):
            out.append(isin)
    return out


# ------------------------------------------------------------------ the registers

def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"Accept": "application/json, application/vnd.api+json",
                      "User-Agent": "Value Lens (personal, educational use)"})
    return s


class Registers:
    def __init__(self, cache: DiskCache, session: requests.Session | None = None, timeout: float = 20):
        self.cache = cache
        self.http = session or _session()
        self.timeout = timeout

    def _get(self, source: str, url: str, params: dict, parse):
        try:
            resp = self.http.get(url, params=params, timeout=self.timeout)
        except requests.RequestException as exc:
            health.record(source, health.OFFLINE, exc.__class__.__name__)
            raise RegisterError(f"{source}: {exc.__class__.__name__}") from exc
        if resp.status_code == 404:
            health.record(source, health.OK)
            return parse({"data": [], "response": {"docs": []}})
        if resp.status_code != 200:
            health.record_http(source, resp.status_code)
            raise RegisterError(f"{source}: HTTP {resp.status_code}")
        try:
            result = parse(resp.json())
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            health.record(source, health.FORMAT, f"unexpected answer layout ({exc.__class__.__name__})")
            raise RegisterError(f"{source}: unexpected answer") from exc
        health.record(source, health.OK)
        return result

    # ESMA FIRDS
    def shares_by_name(self, term: str) -> list[ShareLine]:
        query = firds_name_query(term)
        if not query:
            return []
        return self._get("esma", FIRDS_URL, {"q": query, "fl": FIRDS_FIELDS, "rows": 400, "wt": "json"}, parse_firds)

    def shares_by_lei(self, leis: list[str]) -> list[ShareLine]:
        leis = [x for x in leis if x and x.isalnum()]
        if not leis:
            return []
        query = f"lei:({' OR '.join(leis)}) AND {SHARES}"
        return self._get("esma", FIRDS_URL, {"q": query, "fl": FIRDS_FIELDS, "rows": 400, "wt": "json"}, parse_firds)

    def instrument(self, isin: str) -> dict | None:
        """What ESMA's register says about one ISIN (cached for a month)."""
        isin = isin.strip().upper()
        ck = f"firds:isin:{isin}"
        hit = self.cache.get(ck, ENTITY_MAX_AGE)
        if hit is not None:
            return hit or None
        found = self._get("esma", FIRDS_URL, {"q": f"isin:{isin}", "fl": FIRDS_FIELDS, "rows": 50, "wt": "json"},
                          parse_firds_instrument)
        self.cache.set(ck, found or {})
        return found

    # GLEIF
    def entities(self, leis: list[str]) -> dict[str, Entity]:
        found: dict[str, Entity] = {}
        missing = []
        for lei in dict.fromkeys(leis):
            hit = self.cache.get(f"gleif:entity:{lei}", ENTITY_MAX_AGE)
            if hit:
                found[lei] = Entity(**hit)
            else:
                missing.append(lei)
        if missing:
            params = {"filter[lei]": ",".join(missing), "page[size]": len(missing)}
            for e in self._get("gleif", f"{GLEIF_API}/lei-records", params, parse_gleif_records):
                found[e.lei] = e
                self.cache.set(f"gleif:entity:{e.lei}", e.__dict__)
        return found

    def autocomplete(self, term: str) -> list[tuple[str, str | None]]:
        return self._get("gleif", f"{GLEIF_API}/autocompletions", {"field": "fulltext", "q": term},
                         parse_gleif_autocomplete)

    def isins(self, lei: str) -> list[str]:
        return self._get("gleif", f"{GLEIF_API}/lei-records/{lei}/isins", {"page[size]": 200}, parse_gleif_isins)

    # Putting it together
    def find(self, term: str, limit: int = 6) -> list[EuHit]:
        """European shares whose company or share name matches `term`."""
        key = f"eu-search:v1:{normalize(term)}"
        hit = self.cache.get(key, SEARCH_MAX_AGE)
        if hit is not None:
            return [EuHit(**h) for h in hit]
        failed = False
        try:
            lines = [x for x in self.shares_by_name(term) if x.isin[:2] in EUROPE]
            firds_ok = True
        except RegisterError:
            lines, firds_ok, failed = [], False, True
        entities: dict[str, Entity] = {}
        if lines:
            # Names for the most likely companies only: one GLEIF request.
            lines.sort(key=lambda x: (match_tier(term, x.name), -x.venues))
            top = list(dict.fromkeys(x.lei for x in lines))[: max(limit * 2, 8)]
            lines = [x for x in lines if x.lei in top]
            try:
                entities = self.entities(top)
            except RegisterError:
                failed = True  # labels fall back to the share names
        else:
            # Nothing under that share name: try company names, then their shares.
            try:
                leis = [lei for _, lei in self.autocomplete(term) if lei][:15]
                entities = {k: e for k, e in self.entities(leis).items()
                            if e.active and e.country in EUROPE and e.category not in ("FUND", "BRANCH")}
            except RegisterError:
                failed = True
            if entities and firds_ok:
                try:
                    lines = [x for x in self.shares_by_lei(list(entities)) if x.isin[:2] in EUROPE]
                except RegisterError:
                    firds_ok, failed = False, True
        if lines:
            hits = self._rank(term, lines, entities, limit)
        elif entities and not firds_ok:
            hits = [EuHit(name=e.name, country=e.country, lei=e.lei) for e in list(entities.values())[:limit]]
        else:
            hits = []
        if not failed:
            self.cache.set(key, [h.__dict__ for h in hits])
        elif not hits:
            raise RegisterError("European registers unavailable")
        return hits

    @staticmethod
    def _rank(term: str, lines: list[ShareLine], entities: dict[str, Entity], limit: int) -> list[EuHit]:
        def sort_key(x: ShareLine):
            ent = entities.get(x.lei)
            home = ent is not None and x.isin[:2] == ent.country
            return (match_tier(term, ent.name if ent else "", x.name), -x.venues, not home, x.preference, x.isin)

        per_issuer: Counter = Counter(x.lei for x in lines)
        shown: Counter = Counter()
        hits = []
        for x in sorted(lines, key=sort_key):
            if shown[x.lei] >= PER_ISSUER:
                continue
            shown[x.lei] += 1
            ent = entities.get(x.lei)
            hits.append(EuHit(name=ent.name if ent else x.name, country=x.isin[:2], lei=x.lei, isin=x.isin,
                              line_name=x.name, several=per_issuer[x.lei] > 1))
            if len(hits) >= limit:
                break
        return hits

    def listings_for(self, lei: str, country: str = "", resolve=None, max_checks: int = 12) -> list[tuple[str, str]]:
        """(ISIN, description) of a company's shares, for when the name search couldn't give them.

        FIRDS first; otherwise the company's ISINs from GLEIF, keeping those that
        Yahoo lists as shares (most ISINs of a big company are bonds).
        """
        try:
            lines = self.shares_by_lei([lei])
            if lines:
                lines.sort(key=lambda x: (-x.venues, x.preference))
                return [(x.isin, f"{x.name} · {x.isin}") for x in lines]
        except RegisterError:
            pass
        isins = [i for i in self.isins(lei) if i[:2] in EUROPE]
        isins.sort(key=lambda i: i[:2] != country)
        out, unreachable = [], False
        for isin in isins[:max_checks]:
            res = resolve(isin) if resolve else None
            unreachable |= getattr(res, "source", "") == "search failed"
            if res is not None and res.ticker and (res.quote_type or "").upper() == "EQUITY":
                out.append((isin, f"{res.ticker} · {isin}"))
        if not out and unreachable:
            raise RegisterError("Yahoo Finance couldn't be reached to check which ISINs are shares")
        return out
