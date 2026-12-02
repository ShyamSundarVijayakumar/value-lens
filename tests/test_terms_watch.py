"""The weekly terms watch (tools/terms_watch.py). Offline: pages come from a fake fetcher."""

import importlib.util
import json
from pathlib import Path

import pytest

from value_lens.health import SOURCES

spec = importlib.util.spec_from_file_location("terms_watch", Path(__file__).parent.parent / "tools" / "terms_watch.py")
tw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tw)

PAGE = """<html><head><title>Terms</title><script>var t = Date.now();</script><style>p{}</style></head>
<body><nav><a>Home</a><a>About us</a></nav>
<h1>Terms of use for our data</h1>
<p>The data may be reused free of charge if the source is quoted.</p>
<p>Automated access must stay below ten requests per second.</p>
<!-- build 8f3a2 -->
<footer>&copy; 2026 Example. All rights reserved here.</footer></body></html>"""


def pages(text_by_url=None, fail=()):
    def fetch(url):
        if url in fail:
            raise ConnectionError("blocked")
        return (text_by_url or {}).get(url, PAGE)
    return fetch


def test_page_text_keeps_only_readable_sentences():
    lines = tw.page_text(PAGE)
    assert lines == ["Terms of use for our data",
                     "The data may be reused free of charge if the source is quoted.",
                     "Automated access must stay below ten requests per second."]
    assert tw.page_text("<p>Copyright 2027 Example. All rights reserved.</p>") == []


def test_first_run_saves_a_baseline_without_alerting():
    state, alerts = tw.check({}, pages(), today="2026-12-07")
    assert alerts == [] and set(state) == {p.key for p in tw.watched()}
    assert "page:cii" in state and "kenfrench" not in state  # a tax page is followed; a data page isn't
    assert all(v["since"] == "2026-12-07" and len(v["lines"]) == 3 for v in state.values())
    assert "free of charge" not in json.dumps(state)  # only hashes are kept, never the terms themselves


def test_unchanged_pages_stay_quiet_and_scripts_dont_count():
    state, _ = tw.check({}, pages(), today="2026-12-07")
    noisy = PAGE.replace("Date.now()", "Math.random()").replace("8f3a2", "9c1d0")
    state2, alerts = tw.check(state, pages({p.url: noisy for p in tw.watched()}),
                              today="2026-12-14")
    assert alerts == [] and state2["sec"]["since"] == "2026-12-07"


def test_a_changed_page_alerts_once():
    state, _ = tw.check({}, pages(), today="2026-12-07")
    url = SOURCES["yahoo"].terms_url
    changed = PAGE.replace("free of charge", "for paying subscribers only")
    state2, alerts = tw.check(state, pages({url: changed}), today="2026-12-14")
    assert len(alerts) == 1 and "Yahoo Finance" in alerts[0] and "1 lines added, 1 removed" in alerts[0]
    _, again = tw.check(state2, pages({url: changed}), today="2026-12-21")
    assert again == []  # remembered: no second issue for the same change


def test_unreadable_page_alerts_on_the_third_week_only():
    state, _ = tw.check({}, pages(), today="2026-12-07")
    url = SOURCES["sec"].terms_url
    alerts_by_week = []
    for day in ("2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04"):
        state, alerts = tw.check(state, pages(fail={url}), today=day)
        alerts_by_week.append(len(alerts))
    assert alerts_by_week == [0, 0, 1, 0]
    assert state["sec"]["sha256"]  # the last good fingerprint is kept
    state, _ = tw.check(state, pages(), today="2027-01-11")
    assert state["sec"]["failures"] == 0


def test_main_writes_state_report_and_github_outputs(tmp_path, monkeypatch):
    state_file, report_file = tmp_path / "fp.json", tmp_path / "report.md"
    out, summary = tmp_path / "out", tmp_path / "summary"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(tw, "fetch", lambda url, agent: PAGE)
    assert tw.main(["--state", str(state_file), "--report", str(report_file)]) == 0
    assert "alert=false" in out.read_text() and not report_file.exists()

    monkeypatch.setattr(tw, "fetch", lambda url, agent: PAGE.replace("ten requests", "one request"))
    tw.main(["--state", str(state_file), "--report", str(report_file)])
    assert out.read_text().strip().endswith("alert=true")
    text = report_file.read_text()
    assert "DATA_SOURCES.md" in text and text.count("lines added") == len(tw.watched())
    assert "add it to CII_2001" in text  # the tax page says what to do


@pytest.mark.parametrize("key", list(SOURCES))
def test_every_source_has_an_https_terms_page(key):
    assert SOURCES[key].terms_url.startswith("https://")
