# Data sources

Everything Value Lens downloads comes from the sources below, straight to your own computer. Nothing is sent
to the author, and there are no accounts, analytics or trackers. Downloads are cached in `.cache/`, which Git
ignores, so no data ever reaches the repository.

Last reviewed: 1 December 2026. A weekly check watches each terms page for changes (see the end of this file).

| Source | Used for | Terms in short | What Value Lens sends |
|---|---|---|---|
| [SEC EDGAR](https://www.sec.gov/os/accessing-edgar-data) | US annual reports (10-K, 20-F); the list of US-listed companies for search | Free public data. Automated access must identify itself (name and email in the User-Agent) and stay under 10 requests per second. | Your SEC contact, as SEC requires; the companies you look at. US name search runs on your computer, so what you type isn't sent. |
| [ESMA FIRDS](https://registers.esma.europa.eu/publication/legalNoticePage) | Finding European shares by name in search | Free. Reproduction is allowed if ESMA is acknowledged as the source; anyone who changes and republishes the data must say so. | European names you type (3+ letters) and company LEI codes. |
| [GLEIF](https://www.gleif.org/en/meta/lei-data-terms-of-use) | European company names, LEI codes, and which company an ISIN belongs to | Free. LEI data is public domain (CC0). | European names you type (3+ letters), LEI codes and ISINs. |
| [filings.xbrl.org](https://filings.xbrl.org/about.html) | European annual reports (ESEF) | Free public repository run by XBRL International, with an open API. | Company LEI codes. |
| [ECB](https://www.ecb.europa.eu/stats/ecb_statistics/governance_and_quality_framework/html/usage_policy.en.html) | Exchange rates (euro reference rates; cross rates via the euro) | Free reuse, if the source is quoted ("Source: ECB statistics") and the figures aren't modified. | Nothing about you: one request a day for all rates. |
| [Yahoo Finance](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html) via [yfinance](https://github.com/ranaroussi/yfinance) | Prices, dividends, splits, ISIN-to-ticker search, recent European statements | Unofficial access. Yahoo's terms restrict automated collection, and yfinance is meant for personal use only, which is the only way Value Lens is used. | The tickers and ISINs you look at. |

The app quotes its sources in the page footer, and in each note that uses an exchange rate.

## How the app checks its sources

- **In the app.** Every request records how it went. If a source refuses (HTTP 401, 402, 403, 410 or 451),
  keeps asking the app to slow down (HTTP 429, three times in a row), or answers in a format the app no longer
  understands, a banner appears with a link to that source's terms. Open **Data sources** in the sidebar to
  see each source's latest status. The log is `.cache/health.json` on your computer.
- **Every week on GitHub.** The *Terms watch* workflow (`.github/workflows/terms-watch.yml`) reads each terms
  page above and compares it with the week before. If one changed, or couldn't be read three weeks in a row,
  it opens an issue, and GitHub emails you. Only short hashes of each line are stored (on the
  `terms-watch-state` branch), never a copy of the terms. Run it by hand from the Actions tab, or locally with
  `python tools/terms_watch.py`.

## If a source changes its terms

1. Read the new terms. Look for a price, a new rate limit, or limits on who may use the data and how.
2. If personal, non-commercial use is still free, nothing needs to change: close the issue.
3. If not, stop using that source and switch to another one before running the app again. For prices, the
   plan already includes a strict-terms option that uses official API keys instead of Yahoo (Tiingo for US
   stocks, Alpha Vantage for Europe).
4. Update the "Last reviewed" date above.
