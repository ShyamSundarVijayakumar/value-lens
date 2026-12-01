# Value Lens

![tests](https://github.com/ShyamSundarVijayakumar/value-lens/actions/workflows/tests.yml/badge.svg)

Is a stock undervalued, fairly valued or overvalued? Value Lens answers with Benjamin Graham's tests from
*The Intelligent Investor* (revised 1973 edition), applied to today's numbers for US and European companies,
and runs it across your whole portfolio. Everything runs on your own computer: no account, no tracking, no analytics.

![Scorecard for a fictional demo company](docs/screenshot-scorecard.png)

## What it does

**Stock analysis**
- **Seven defensive-investor tests** (Chapter 14): size, financial condition, earnings stability, dividend
  record, earnings growth, P/E and price-to-assets. Each shows the rule, the company's number and what the
  result means.
- **Five enterprising-investor tests** (Chapter 15), scored separately: looser on size and record, strict on
  price (under 120% of net tangible assets), with a side-by-side comparison of the two sets.
- **A plain verdict**: undervalued, fairly valued or overvalued, comparing the price with the Graham Number
  (within 15% either side counts as fair).
- **Honest about missing history.** If a test needs 10 years and only 5 exist, it still runs on the 5 and
  says so on the card.
- **Margin of safety**, the Chapter 11 growth formula, the net-net test and a recent-IPO flag (Chapter 6).
- **Charts** of EPS, P/E history, revenue and free cash flow, debt, current ratio, dividends and price.
- **Smart search.** Type a company name, ticker or ISIN and pick the listing: US companies from SEC's own list
  (searched on your computer), European ones from the official ESMA and GLEIF registers. Each is analysed in
  its own currency (€, £, DKK, SEK, CHF, ...).
- **Add older years yourself** from a company's annual report when the free sources stop short; your
  entries are saved locally and take priority.

**Watchlist**
- Add a company from its analysis (☆ Add to watchlist) or with the search box on the Watchlist page.
- See every company's verdict, price, defensive and enterprising scores and your own note in one table.
- When a verdict changes, say from fairly valued to undervalued, the change is flagged for two weeks.
- Saved in `data/watchlist.csv` on your computer only.

**My portfolio**
- Reads your `Consolidated_Portfolio_Positions.csv` (read only, never copied into this project).
- Shows every holding with its value, gain, defensive and enterprising scores and verdict, plus value by verdict and by sector.
- Select a row to open that company's full analysis.
- US and European stocks are scored; real estate, bonds, funds and anything without an ISIN are listed but
  not scored, with the reason shown.

![Portfolio page with a fictional demo portfolio](docs/screenshot-portfolio.png)

![Smart search showing Novo Nordisk's US and Copenhagen listings](docs/screenshot-search.png)

![Enterprising investor tests next to a comparison with the defensive tests](docs/screenshot-enterprising.png)

![Watchlist with three fictional companies and a flagged verdict change](docs/screenshot-watchlist.png)

Every page has a **demo mode** with fictional data, so the app works without internet. Light and dark
themes are in the ⋮ menu at the top right.

## Run it locally

You need Python 3.10 or newer and Git.

```bash
git clone https://github.com/ShyamSundarVijayakumar/value-lens.git
cd value-lens
python -m venv .venv
# Windows:      .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # Windows: copy .env.example .env
# open .env: put your name and email in SEC_USER_AGENT,
# and optionally the path to your portfolio CSV in PORTFOLIO_CSV
streamlit run app.py
```

The app opens at http://localhost:8501. Type a name such as *Coca-Cola* or *Novo Nordisk*, a ticker such as
`JNJ`, or an ISIN such as `DE0007164600` (SAP), or switch on demo mode.

Run the tests with `pytest`.

## Portfolio file

Expected columns (comma, semicolon or tab separated; `1234.56` and `1.234,56` both work):

`ISIN, Security Name, Last Bought Date, Current Quantity, Average Buy Price (EUR), Current Price (EUR),
Native Currency, Sector, Industry, Country, Unrealized PnL (EUR)`

Rows whose Sector is `real_estate`, `bonds`, `cash`, `commodities` or `crypto` are treated as non-stocks
(edit `NOT_STOCK_SECTORS` in `value_lens/portfolio/positions.py` to change this). ISINs are turned into
tickers with Yahoo Finance search; if one comes out wrong, fix it under **Fix tickers** on the portfolio page.
Your corrections are saved in `data/isin_tickers.csv`, which Git ignores.

## Where the data comes from

| Data | Source | Notes |
|---|---|---|
| Annual financial statements; US company list | [SEC EDGAR](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) | Free and official. SEC asks for a name and email in each request. History starts around 2009. |
| European annual reports (ESEF) | [filings.xbrl.org](https://filings.xbrl.org) | Free. Official digital reports from EU/EEA-listed companies, from about 2020. |
| European shares by name | [ESMA FIRDS](https://registers.esma.europa.eu) | Free, official register of every share traded in the EU. |
| Company names and IDs (LEI) | [GLEIF](https://www.gleif.org) | Free, official, public domain. |
| Exchange rates | [ECB](https://data.ecb.europa.eu) | Free, official euro reference rates (Source: ECB statistics). |
| Prices, dividends, splits, ISIN to ticker, recent statements | Yahoo Finance via [yfinance](https://github.com/ranaroussi/yfinance) | Unofficial. Yahoo's data is for personal use, so each user downloads it on their own machine. |
| Prices in strict-terms mode (optional) | [Tiingo](https://www.tiingo.com) (US), [Alpha Vantage](https://www.alphavantage.co) (Europe) | Official APIs with your own free keys; Yahoo is then never contacted. European prices are month-end, and Alpha Vantage's free key allows 25 requests a day. |

For each year and figure the app uses, in order: your own entries, SEC filings, EU annual reports, then
Yahoo. The Data tab shows where each year came from.

Downloaded data is cached in `.cache/` (ignored by Git) and never committed. [DATA_SOURCES.md](DATA_SOURCES.md)
lists each source's terms and exactly what the app sends to it.

**Strict-terms mode.** To stay strictly within each provider's published terms, add free keys from
[Tiingo](https://www.tiingo.com) and [Alpha Vantage](https://www.alphavantage.co/support/#api-key) to `.env`
(see `.env.example`) and switch on **Strict terms** under Settings. [DATA_SOURCES.md](DATA_SOURCES.md#strict-terms-mode)
explains what changes.

**Watching the sources.** If a source starts refusing requests or changes its data format, a banner appears in
the app, and **Data sources** in the sidebar shows each source's status. Once a week the *Terms watch* workflow
checks every source's terms page and opens a GitHub issue if one changed, so you get an email.

## Limits

- European history is short in free data: about 5-7 years from EU reports (more for companies that also
  report to the SEC, such as SAP or Novo Nordisk), and 4-5 years from Yahoo for Swiss and UK companies.
  Add older years by hand for the full 10-year tests.
- When a company reports in a different currency from its share price, figures are converted at the latest
  ECB reference rate, so older years are approximate.
- The Graham Number is strict: many good modern companies come out as overvalued by it.
- Banks and insurers don't report current assets, so the financial-condition test shows "Can't judge".
- XBRL tags vary between companies. The Data tab lists which tag fed each figure; check anything surprising
  against the 10-K itself.

## Roadmap

1. Market valuation page: CAPE against each market's own history
2. India real estate: inflation-adjusted return calculator using CPI-IW

## Licence

Personal use by invitation only; see [LICENSE](LICENSE). Not financial advice.
