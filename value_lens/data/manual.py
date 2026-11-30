"""Years you type in yourself, from a company's annual report.

Free digital filings only go back so far (about 2009 at the SEC, 2020 for EU
reports, 4-5 years at Yahoo). Graham wants 10 years, so you can add older
years by hand. They are saved in data/manual/<ISIN or ticker>.csv on your
computer only (data/ is in .gitignore) and take priority over every other
source for the years you fill in.
"""

from __future__ import annotations

import re

import pandas as pd

from .. import config

# (column, label shown in the editor, multiplier from what you type to full units)
FIELDS: list[tuple[str, str, float]] = [
    ("revenue", "Revenue (millions)", 1e6),
    ("net_income", "Net income to shareholders (millions)", 1e6),
    ("eps", "Diluted EPS (per share)", 1.0),
    ("shares", "Diluted shares (millions)", 1e6),
    ("current_assets", "Current assets (millions)", 1e6),
    ("current_liabilities", "Current liabilities (millions)", 1e6),
    ("lt_debt", "Long-term debt (millions)", 1e6),
    ("equity", "Shareholders' equity (millions)", 1e6),
    ("total_liabilities", "Total liabilities (millions)", 1e6),
    ("op_cash_flow", "Operating cash flow (millions)", 1e6),
    ("capex", "Capital spending (millions)", 1e6),
    ("dividends_paid", "Dividends paid (millions)", 1e6),
]
COLUMNS = ["Year"] + [label for _, label, _ in FIELDS]


def _path(key: str):
    safe = re.sub(r"[^A-Z0-9_-]", "_", key.upper())
    return config.DATA_DIR / "manual" / f"{safe}.csv"


def read_table(key: str) -> pd.DataFrame:
    """Your entries as typed (for the editor)."""
    path = _path(key)
    if not path.exists():
        return pd.DataFrame(columns=COLUMNS)
    df = pd.read_csv(path)
    for c in COLUMNS:
        if c not in df.columns:
            df[c] = None
    return df[COLUMNS]


def write_table(key: str, table: pd.DataFrame) -> None:
    df = table.copy()
    df = df[pd.to_numeric(df["Year"], errors="coerce").notna()]
    df["Year"] = df["Year"].astype(int)
    df = df.drop_duplicates("Year", keep="last").sort_values("Year")
    path = _path(key)
    if df.empty:
        if path.exists():
            path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    df[COLUMNS].to_csv(path, index=False)


def year_end_date(year: int, mmdd: str) -> pd.Timestamp:
    month, day = (int(x) for x in mmdd.split("-"))
    return pd.Timestamp(year=year, month=month, day=min(day, 28 if month == 2 else day))


def as_frames(key: str, mmdd: str = "12-31") -> tuple[pd.DataFrame, pd.DataFrame]:
    """(values in full units, filed dates) indexed by fiscal year-end, like the other sources.

    Per-share figures you type are as printed in that year's report, so they
    get the same split adjustment as filings (published ~4 months after year-end).
    """
    table = read_table(key)
    if table.empty:
        return pd.DataFrame(), pd.DataFrame()
    values, filed = {}, {}
    for _, row in table.iterrows():
        end = year_end_date(int(row["Year"]), mmdd)
        rec = {}
        for col, label, mult in FIELDS:
            v = pd.to_numeric(row.get(label), errors="coerce")
            if pd.notna(v):
                rec[col] = float(v) * mult
        if rec:
            values[end] = rec
            filed[end] = {c: (end + pd.Timedelta(days=120)).strftime("%Y-%m-%d") for c in rec}
    v = pd.DataFrame.from_dict(values, orient="index").sort_index()
    f = pd.DataFrame.from_dict(filed, orient="index").sort_index()
    return v, f
