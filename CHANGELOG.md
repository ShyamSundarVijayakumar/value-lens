# Changelog

## 0.10.0
- India property: the tax is now what the sale adds to your whole income tax for the year (tax with the gain
  minus tax without it), from 2004-05 to 2026-27 in both regimes. So the details you enter all count:
  - the tax-free limit by year, regime and age (senior citizens 60+, 65+ before 2011-12; 80+ from 2011-12;
    women from 2005-06 to 2011-12). The part your other income leaves unused comes off a long-term gain, as the
    law allows;
  - your real slab rates on a short-term gain, on top of your other income (replaces the single slab-rate box);
  - the section 87A rebate (88D in 2004-05), never on equity gains under section 112A, and in the new regime
    from 2025-26 only on tax at slab rates;
  - surcharge by total income, capped at 15% on capital gains and 25% in the new regime, now also on the tax on
    your other income when the sale pushes you over a threshold, with marginal relief;
  - when the law offers two ways (20% with indexation or 12.5% without), the one that's cheaper after all of
    this.
- New **Tax regime** and **age** inputs (and "I'm a woman" for 2005-06 to 2011-12 sales). Under Tax details,
  a short list says how each detail counted for your sale (for example "not used: a long-term gain has its own
  flat rate", or "15%, the cap for capital gains") and what the other regime would have cost.
- The tax working shows each step: the unused tax-free limit taken off the gain, the taxable gain and its tax,
  then rebate, surcharge, cess and the tax the sale causes.
- Notes for the Income-tax Act, 2025 (from 2026-27) and the disputed new-regime rebate on special-rate gains in
  2023-24 and 2024-25.
- The CAPE page is dropped from the roadmap: free sites show CAPE, and no free source may be used in an app
  for markets other than the US.

## 0.9.1
- Verdicts are back for companies whose Yahoo statements no longer include EPS. Yahoo moved to a new
  Morningstar dataset in 2026, and for some companies (Mercedes-Benz and Volkswagen, for example) EPS and
  average shares stopped coming through. EPS is now worked out as profit for shareholders divided by the
  shares for that year (the balance sheet's count when the average is missing; today's count for the latest
  year only), for any source, and marked "EPS worked out" in the Data tab with a note.
- Errors while reading Yahoo's statements are now recorded in Data sources instead of being skipped silently.
- Clearer message when EPS is short: it counts years with EPS, and says why there's no verdict when there's none.
- Strict-terms mode is now a setting of the Stock analysis page only; the portfolio and watchlist always use
  Yahoo Finance.
- New tools/probe_company.py: shows what Yahoo, the EU filings database and SEC returned for a company, and the
  yearly figures Value Lens ends up with.

## 0.9.0
- India property page: what a plot, flat or house in India earned after costs and Indian capital gains tax,
  next to the same rupees put into Indian shares, world shares and gold on the same days and sold on the same
  day, each with its own costs and tax.
- Indian tax engine for sales from April 2004: holding periods, both Cost Inflation Index series (to 2026-27),
  the 1 April 2001 (or 1981) value for older assets, section 50C, surcharge with its caps, cess, the equity
  rules (exempt to March 2018, then 10% and 12.5% above the yearly exemption with the 31 Jan 2018 value), and
  the Budget 2024 option for property bought before 23 July 2024. Every step is shown.
- Optional cost estimates (stamp duty and registration, brokerage, legal fees, yearly upkeep), money paid
  outside the deed (counted as spent, never as a tax cost, and never guessed), improvements, and editable
  costs for the alternatives (dividends, fund fees, currency conversion each way, gold dealer margins and GST).
- Break-even sale prices, yearly returns after tax and after inflation, and two charts.
- New data sources, all free for personal use: OECD (Indian share prices), Kenneth R. French Data Library
  (world shares), World Bank (gold and inflation) with the RBI's Mumbai gold prices built in, and BIS (rupees
  per dollar). Added to the source health check, DATA_SOURCES.md and the weekly watch, which now also follows
  the official Cost Inflation Index page. New tools/probe_india.py.
- Needs openpyxl: run `pip install -r requirements.txt` after updating.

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
