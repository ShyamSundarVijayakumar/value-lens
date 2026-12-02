"""tools/probe_company.py lists what each source returned, without personal details."""

import importlib.util
import json
from pathlib import Path

from tests.test_europe import FIX, NOVO, novo_offline  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("probe_company", ROOT / "tools" / "probe_company.py")
probe_company = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe_company)


def test_probe_reports_yahoo_rows_eu_reports_and_final_years(novo_offline):  # noqa: F811
    out = probe_company.probe(NOVO, "Jane Doe jane@example.com")
    income = out["yahoo"]["income_stmt"]
    assert "Diluted EPS" in income["key_rows"] and out["yahoo"]["key_rows_missing"] == []
    assert out["eu_filings_database"]["lei"] == "549300DAQ1CVT6CXN342"
    assert out["eu_filings_database"]["annual_reports_used"]
    assert out["value_lens"]["years"]["2025-12-31"]["eps"] == 23.03
    assert "jane@example.com" not in json.dumps(out, default=str)  # the SEC contact never goes in the file
