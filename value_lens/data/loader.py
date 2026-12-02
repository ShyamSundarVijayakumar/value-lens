"""Build one CompanyData from all the sources.

US companies (ticker, or a US ISIN): SEC 10-K filings + Yahoo prices.
European companies (ISIN): the company's SEC 20-F if it has one, its EU annual
reports (ESEF), Yahoo's recent statements, and any years you typed in.
For each fiscal year and figure the first source that has it wins:
your entries, then SEC, then EU reports, then Yahoo.
"""

from __future__ import annotations

from collections import Counter

import pandas as pd

from .. import config
from ..cache import DiskCache
from . import edgar, europe, fx, manual, market, official
from .models import ANNUAL_COLUMNS, ISIN_RE, CompanyData, DataError, fiscal_year
from .registers import Registers, RegisterError

# Yahoo symbol suffixes for European exchanges, e.g. SAP.DE or NOVO-B.CO.
EXCHANGE_SUFFIXES = {"DE", "F", "PA", "AS", "BR", "LS", "MI", "MC", "CO", "ST", "HE", "OL", "SW", "VI", "IR", "L",
                     "WA", "PR", "AT", "IC", "XC", "TL", "RG", "VS"}


YAHOO, OFFICIAL = "yahoo", "official"  # price sources: Yahoo Finance, or Tiingo + Alpha Vantage (strict terms)


def load_company(identifier: str, user_agent: str, max_years: int = 20, price_source: str = YAHOO) -> CompanyData:
    """A US ticker (KO, BRK.B) or any ISIN (US0378331005, DE0007164600)."""
    ident = identifier.strip().upper().replace(" ", "")
    if not ident:
        raise DataError("Enter a ticker or an ISIN, for example KO or DE0007164600.")
    cache = DiskCache(config.CACHE_DIR)
    if ISIN_RE.match(ident):
        if not ident.startswith("US"):
            return load_european(ident, user_agent, cache, max_years, price_source)
        from ..portfolio.resolve import Resolver, StrictResolver  # here to avoid an import loop

        if price_source == OFFICIAL:
            res = StrictResolver(cache, user_agent).resolve(ident)
            if not res.ticker:
                raise DataError({
                    "several share classes": f"{ident} belongs to a company with several share classes. Enter the "
                                             "ticker of the class you hold instead, for example BRK-B.",
                    "search failed": f"Couldn't reach GLEIF or SEC to look up {ident}. Check your internet "
                                     "connection, or enter the ticker instead.",
                }.get(res.source, f"Couldn't find a US ticker for {ident}. Enter the ticker instead."))
        else:
            res = Resolver(cache).resolve(ident)
            if not res.ticker and res.source == "search failed":
                raise DataError(f"Couldn't reach Yahoo Finance to look up {ident}. Check your internet connection, "
                                "or enter the ticker symbol instead.")
            if not res.ticker:
                raise DataError(f"Couldn't find a ticker for {ident}. Try the ticker symbol instead.")
        return load_us(res.ticker, user_agent, cache, max_years, isin=ident, price_source=price_source)
    if "." in ident and ident.rsplit(".", 1)[1] in EXCHANGE_SUFFIXES:
        raise DataError(f"{ident} looks like a European listing. Enter its ISIN instead (e.g. DE0007164600 for SAP); "
                        "you'll find it on the company's investor page or in your broker app.")
    return load_us(ident, user_agent, cache, max_years, price_source=price_source)


# ------------------------------------------------------------------ US

def load_us(ticker: str, user_agent: str, cache: DiskCache, max_years: int = 20, isin: str | None = None,
            price_source: str = YAHOO) -> CompanyData:
    ticker = edgar.normalize_ticker(ticker)
    client = edgar.EdgarClient(user_agent, cache)
    cik, sec_name = client.lookup(ticker)
    facts = client.company_facts(cik)
    values, filed, tags = edgar.parse_company_facts(facts)

    price_notes: list[str] = []
    if price_source == OFFICIAL:
        tiingo_key, _ = official.keys()
        if not tiingo_key:
            raise DataError("Add your free Tiingo key (TIINGO_API_KEY) to .env to price US shares without "
                            "Yahoo Finance.")
        mkt, price_notes = official.tiingo_market(ticker, cache, tiingo_key)
    else:
        mkt = market.fetch_market(ticker, cache)
    mmdd = _mode_mmdd(values.index)
    mv, mf = manual.as_frames(ticker, mmdd)
    values, filed, year_sources = combine_sources([("Your entries", mv, mf), ("SEC annual report (10-K)", values, filed)])
    annual = edgar.adjust_for_splits(values, filed, mkt.splits).tail(max_years)

    shares_out = None
    latest = edgar.latest_shares_outstanding(facts)
    if latest:
        shares_out = latest[0] * edgar.split_factor_after(latest[1], mkt.splits)

    notes: list[str] = list(price_notes)
    annual, worked_out = fill_missing_eps(annual, shares_out)
    _note_worked_out(worked_out, year_sources, notes)
    if len(annual) and annual.index.max() < pd.Timestamp.today() - pd.DateOffset(months=18):
        notes.append(
            f"The latest annual report found ends {annual.index.max():%b %Y}. "
            "The company may have stopped filing or changed form type."
        )
    if (mkt.currency or "USD") != "USD":
        notes.append(f"Prices are quoted in {mkt.currency} but the filings are in USD. Ratios may be off.")

    return CompanyData(
        ticker=ticker,
        name=mkt.name or sec_name,
        currency=mkt.currency or "USD",
        annual=annual,
        prices=mkt.prices,
        dividends=mkt.dividends,
        splits=mkt.splits,
        first_trade=mkt.prices.index[0] if len(mkt.prices) else None,
        shares_outstanding=shares_out,
        sources=tags,
        notes=notes,
        isin=isin,
        usd_rate=1.0,
        year_sources=year_sources,
        manual_key=ticker,
        year_end_mmdd=mmdd,
        price_source="Tiingo" if price_source == OFFICIAL else "Yahoo Finance",
    )


# ------------------------------------------------------------------ Europe

def load_european(isin: str, user_agent: str, cache: DiskCache, max_years: int = 20,
                  price_source: str = YAHOO) -> CompanyData:
    strict = price_source == OFFICIAL
    notes: list[str] = []
    lei = None
    try:
        lei = europe.lookup_lei(isin, cache)
    except Exception:
        notes.append("Couldn't reach GLEIF to identify the company, so EU annual reports were skipped this time.")

    if strict:
        inst = None
        try:
            inst = Registers(cache).instrument(isin)
        except RegisterError:
            pass
        name = (lei[1] if lei else "") or (inst or {}).get("name", "")
        _, av_key = official.keys()
        mkt, ticker, price_notes = official.europe_market(isin, name, (inst or {}).get("currency") or None,
                                                          cache, av_key)
        notes = price_notes + notes
        fin_cur = None  # learnt from the annual reports below
        yahoo_v = pd.DataFrame()
    else:
        from ..portfolio.resolve import Resolver  # here to avoid an import loop

        res = Resolver(cache).resolve(isin)
        if not res.ticker and res.source == "search failed":
            raise DataError(f"Couldn't reach Yahoo Finance to look up {isin}. Check your internet connection "
                            "and try again in a moment.")
        if not res.ticker:
            raise DataError(f"Couldn't find {isin} on Yahoo Finance. Check the ISIN, or set its symbol under "
                            "Fix tickers on the portfolio page.")
        ticker = res.ticker
        mkt = market.fetch_market(ticker, cache, statements=True)
        if mkt.prices.empty:
            raise DataError(f"Yahoo Finance has no prices for {ticker}.")
        fin_cur = mkt.financial_currency or _plain_currency(mkt.currency)
        yahoo_v = europe.yahoo_to_frame(mkt.statements or {})
    # The fiscal year-end (month-day): from Yahoo's statements, else from the reports found below.
    mmdd = _mode_mmdd(yahoo_v.index) if not yahoo_v.empty else None

    sources: list[tuple[str, pd.DataFrame, pd.DataFrame]] = []
    shares_out: tuple[float, str] | None = None

    # 1. SEC 20-F, for European companies that also report in the US
    if user_agent and "@" in user_agent:
        try:
            client = edgar.EdgarClient(user_agent, cache)
            hit = client.find_by_name([lei[1] if lei else "", mkt.name or ""])
            if hit:
                facts = client.company_facts(hit[0])
                tax = edgar.detect_taxonomy(facts)
                cur = edgar.reporting_currency(facts, tax)
                if cur and (fin_cur is None or cur == fin_cur):
                    v, f, _ = edgar.parse_company_facts(facts, tax, cur)
                    sources.append(("SEC annual report (20-F)", v, f))
                    fin_cur = fin_cur or cur
                    shares_out = shares_out or edgar.latest_shares_outstanding(facts)
                    if mmdd is None and not v.empty:
                        mmdd = _mode_mmdd(v.index)
        except DataError:
            pass
        except Exception as exc:
            notes.append(f"SEC data skipped ({exc.__class__.__name__}).")

    # 2. EU annual reports (ESEF) from filings.xbrl.org
    if lei:
        try:
            xo = europe.XbrlOrg(cache)
            filings = xo.filings(lei[0])
            mmdd = mmdd or filings_mmdd(filings)
            annual_reports = europe.annual_filings(filings, mmdd)[: europe.MAX_REPORTS]
            reports = [(a, xo.report_facts(a["json_url"])) for a in annual_reports]
            if reports:
                cf = europe.esef_to_companyfacts(reports)
                cur = edgar.reporting_currency(cf, "ifrs-full")
                if cur and (fin_cur is None or cur == fin_cur):
                    v, f, _ = edgar.parse_company_facts(cf, "ifrs-full", cur)
                    sources.append(("EU annual report (ESEF)", v, f))
                    fin_cur = fin_cur or cur
                    shares_out = europe.latest_esef_shares(cf) or shares_out
        except europe.SourceBusy:
            notes.append("The EU filings database is busy right now. Use Refresh later to fetch more years.")
        except DataError:
            pass
        except Exception as exc:
            notes.append(f"EU annual reports skipped ({exc.__class__.__name__}).")

    # 3. Yahoo's recent statements (already split-adjusted, so "filed" today)
    if not yahoo_v.empty:
        today = pd.Timestamp.today().strftime("%Y-%m-%d")
        sources.append(("Yahoo Finance", yahoo_v, pd.DataFrame(today, index=yahoo_v.index, columns=yahoo_v.columns)))
        if shares_out is None:
            rows = (mkt.statements or {}).get("balance_sheet", {})
            latest = max(rows) if rows else None
            n = rows.get(latest, {}).get("Ordinary Shares Number") if latest else None
            if n:
                shares_out = (float(n), today)

    # 4. Your own entries win over everything
    mmdd = mmdd or "12-31"
    mv, mf = manual.as_frames(isin, mmdd)
    sources.insert(0, ("Your entries", mv, mf))

    values, filed, year_sources = combine_sources(sources)
    annual = edgar.adjust_for_splits(values, filed, mkt.splits).tail(max_years) if not values.empty else values
    shares = shares_out[0] * edgar.split_factor_after(shares_out[1], mkt.splits) if shares_out else None
    annual, worked_out = fill_missing_eps(annual, shares)
    _note_worked_out(worked_out, year_sources, notes)

    # Currencies: prices in pence become pounds; accounts in another currency are converted.
    prices, dividends = mkt.prices, mkt.dividends
    px_cur = mkt.currency or fin_cur or "EUR"
    if px_cur in ("GBp", "GBX"):
        prices, dividends, px_cur = prices / 100, dividends / 100, "GBP"
    if fin_cur and fin_cur != px_cur and not annual.empty:
        fxr = fx.get_rate(fin_cur, px_cur, cache, allow_yahoo=not strict)
        if fxr:
            money = [c for c in annual.columns if c != "shares"]
            annual = annual.copy()
            annual[money] = annual[money] * fxr.rate
            notes.append(f"The company reports in {fin_cur}; figures are converted to {px_cur} at "
                         f"{fxr.describe()}: {fxr.rate:.4f}. Older years are therefore approximate.")
        else:
            notes.append(f"The company reports in {fin_cur} but trades in {px_cur}, and no exchange rate was "
                         "available. Price ratios will be off.")
    usd = fx.get_rate(px_cur, "USD", cache, allow_yahoo=not strict)
    usd_rate = usd.rate if usd else None

    if annual.empty:
        notes.append("No annual figures found yet. Add years from the company's annual report in the Data tab.")
    elif len(annual) < config.YEARS_EARNINGS_STABILITY:
        notes.append("Free digital filings only go back a few years for European companies. "
                     "You can add older years from the annual report in the Data tab.")

    return CompanyData(
        ticker=ticker,
        name=(lei[1].title() if lei and not mkt.name else mkt.name) or isin,
        currency=px_cur,
        annual=annual if not annual.empty else pd.DataFrame(columns=ANNUAL_COLUMNS, dtype="float64"),
        prices=prices,
        dividends=dividends,
        splits=mkt.splits,
        first_trade=prices.index[0] if len(prices) else None,
        shares_outstanding=shares,
        notes=notes,
        isin=isin,
        usd_rate=usd_rate,
        year_sources=year_sources,
        manual_key=isin,
        year_end_mmdd=mmdd,
        price_source="Alpha Vantage" if strict else "Yahoo Finance",
    )


# ------------------------------------------------------------------ helpers

def combine_sources(sources: list[tuple[str, pd.DataFrame, pd.DataFrame]]
                    ) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, str]]:
    """Merge sources per fiscal year and figure; earlier sources in the list win."""
    slots: dict[int, dict] = {}
    for label, values, filed in sources:
        if values is None or values.empty:
            continue
        for end, row in values.iterrows():
            fy = fiscal_year(end)
            slot = slots.setdefault(fy, {"end": end, "values": {}, "filed": {}, "source": None})
            for col in ANNUAL_COLUMNS:
                v = row.get(col)
                if col not in slot["values"] and v is not None and pd.notna(v):
                    slot["values"][col] = float(v)
                    f = filed.loc[end, col] if filed is not None and col in filed.columns else None
                    slot["filed"][col] = f if isinstance(f, str) else None
            if slot["source"] is None and any(c in slot["values"] for c in ("eps", "net_income")):
                slot["source"] = label
    if not slots:
        return pd.DataFrame(columns=ANNUAL_COLUMNS, dtype="float64"), pd.DataFrame(columns=ANNUAL_COLUMNS), {}
    order = sorted(slots)
    index = pd.DatetimeIndex([slots[y]["end"] for y in order])
    values = pd.DataFrame([slots[y]["values"] for y in order], index=index).reindex(columns=ANNUAL_COLUMNS).astype("float64")
    filed = pd.DataFrame([slots[y]["filed"] for y in order], index=index).reindex(columns=ANNUAL_COLUMNS).astype("object")
    year_sources = {str(y): slots[y]["source"] or "" for y in order}
    return values, filed, year_sources


def fill_missing_eps(annual: pd.DataFrame, latest_shares: float | None = None
                     ) -> tuple[pd.DataFrame, list[int]]:
    """EPS = profit for shareholders / shares, for years whose sources gave profit but no EPS.

    Uses that year's share count; for the latest year only, today's count if the year has none.
    Returns the table and the fiscal years worked out. Close to the reported EPS, not exact (companies
    with two share classes, such as Volkswagen, report a slightly different EPS for each).
    """
    if annual.empty or "eps" not in annual or "net_income" not in annual:
        return annual, []
    out = annual.copy()
    filled = []
    latest = out.index.max()
    for end, row in out.iterrows():
        if pd.notna(row.get("eps")) or pd.isna(row.get("net_income")):
            continue
        shares = row.get("shares")
        if (pd.isna(shares) or not shares) and end == latest and latest_shares:
            shares = latest_shares
            out.loc[end, "shares"] = shares
        if pd.notna(shares) and shares > 0:
            out.loc[end, "eps"] = row["net_income"] / shares
            filled.append(fiscal_year(end))
    return out, filled


def _note_worked_out(years: list[int], year_sources: dict[str, str], notes: list[str]) -> None:
    if not years:
        return
    for y in years:
        label = year_sources.get(str(y)) or ""
        year_sources[str(y)] = f"{label}, EPS worked out" if label else "EPS worked out"
    span = f"{min(years)}" if len(years) == 1 else f"{min(years)} to {max(years)}"
    notes.append(f"EPS for {span} was worked out as profit for shareholders divided by the number of shares, "
                 "because the sources gave no EPS for those years. It is close to the reported figure, not "
                 "exact. Type the reported EPS in the Data tab if you have it.")


def filings_mmdd(filings: list[dict]) -> str | None:
    """The month-day most annual reports end on, e.g. "09-30" for Siemens."""
    days = [f["period_end"][5:10] for f in filings if isinstance(f.get("period_end"), str) and len(f["period_end"]) >= 10]
    return Counter(days).most_common(1)[0][0] if days else None


def _mode_mmdd(index) -> str:
    days = [pd.Timestamp(d).strftime("%m-%d") for d in index]
    return Counter(days).most_common(1)[0][0] if days else "12-31"


def _plain_currency(cur: str | None) -> str | None:
    return "GBP" if cur in ("GBp", "GBX") else cur
