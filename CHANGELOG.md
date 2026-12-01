# Changelog

## 0.8.0
- Enterprising tab on Stock analysis: Graham's five Chapter 15 tests (financial condition, five years without a
  loss, a current dividend, earnings above five years ago, price under 120% of net tangible assets), with
  their own score and a side-by-side comparison with the defensive tests.
- Watchlist and My portfolio show a defensive and an enterprising score for each company.
- The top scorecard is now called "Defensive scorecard". The verdict is unchanged.

## 0.7.0
- Strict-terms mode (Settings): prices from official APIs with your own free keys, and Yahoo Finance is never
  contacted. US prices, dividends and splits from Tiingo; European month-end prices and dividends from Alpha
  Vantage.
- Alpha Vantage's 25 free requests a day are counted and spaced out. When they run out, saved prices are shown
  and the rest load the next day. Today's count is under Data sources.
- If Alpha Vantage can't find a share's home listing, the analysis page asks for its symbol and remembers it.
- ISINs identified without Yahoo: ESMA's register says what an ISIN is; GLEIF and SEC's list give US tickers.
- A company's fiscal year-end is now read from its EU filings when Yahoo's statements aren't available.
- Tiingo and Alpha Vantage added to the source health check, the weekly terms watch and DATA_SOURCES.md.
- New tools/probe_prices.py to check both services with your keys.
- Valuation chart: when the median P/E is close to Graham's limit of 15, the two labels no longer overlap.

## 0.6.0
- Watchlist page: every company you follow with its verdict, price, Graham score and your note. Select a row to
  open the full analysis.
- Add companies with ☆ Add to watchlist on the analysis page, or with the search box on the Watchlist page.
- Verdict changes (e.g. fairly valued to undervalued) are flagged for two weeks.
- Notes and removals in an editor under the table. The list is saved in data/watchlist.csv, which Git ignores.
- Demo watchlist with the three fictional companies.

## 0.5.0
- Smart search: type a company name, ticker or ISIN and pick the listing. US companies come from SEC's
  company list, searched on your computer; European shares from the ESMA FIRDS and GLEIF registers.
- Exchange rates now come from the European Central Bank (official reference rates) instead of Yahoo.
- Data-source health: a banner appears if a source refuses requests, keeps throttling, or changes its data
  format; **Data sources** in the sidebar shows each source's status and links to its terms.
- Weekly terms watch on GitHub Actions: opens an issue when a source's terms page changes.
- New DATA_SOURCES.md: every source, its terms, and what the app sends to it.
- Clearer message when Yahoo Finance can't be reached; demo mode text says three companies.

## 0.4.0
- European stocks: enter an ISIN (or open a holding from My portfolio) to analyse any European company in
  its own currency.
- New data sources: EU annual reports (ESEF) from filings.xbrl.org, GLEIF for company IDs, SEC 20-F reports
  for European companies that also report in the US, and Yahoo Finance's recent statements.
- Add or correct years by hand from an annual report (Data tab); saved locally, and they take priority.
- The Data tab shows where each year's figures came from.
- Size test compares with Graham's dollar threshold at today's exchange rate.
- Fictional European demo company (Nordwerk Maschinenbau, EUR).
- The share price stays to the right of long company names; demo mode explains how to look up real companies.

## 0.3.1
- Fix duplicate fiscal-year labels for companies whose year ends in early January (e.g. Johnson & Johnson).

## 0.3.0
- Light and dark themes, loading screens, clearer settings; fix the ticker search box losing entries.

## 0.2.0
- Renamed to Value Lens. My portfolio page with verdicts and click-through to each holding.

## 0.1.0
- First version: Graham's seven defensive tests for US stocks.
