"""The watchlist file: adding, removing, notes and verdict changes. Offline."""

from datetime import date
from types import SimpleNamespace

from value_lens import config, watchlist
from value_lens.watchlist import Item

DAY = date(2026, 12, 1)


def test_empty_until_something_is_added():
    assert watchlist.load() == []
    assert not watchlist.contains("KO")


def test_add_normalizes_and_ignores_duplicates():
    watchlist.add("brk.b", "BERKSHIRE HATHAWAY INC", today=DAY)
    watchlist.add("BRK-B", "again", today=DAY)
    watchlist.add(" dk0062498333 ", "NOVO NORDISK A/S", today=DAY)
    items = watchlist.load()
    assert [(i.id, i.name, i.added) for i in items] == [
        ("BRK-B", "BERKSHIRE HATHAWAY INC", "2026-12-01"), ("DK0062498333", "NOVO NORDISK A/S", "2026-12-01")]
    assert watchlist.contains("BRK.B") and watchlist.get("dk0062498333").name == "NOVO NORDISK A/S"


def test_remove():
    watchlist.add("KO", today=DAY)
    watchlist.add("JNJ", today=DAY)
    watchlist.remove("ko")
    assert [i.id for i in watchlist.load()] == ["JNJ"]
    watchlist.remove("NOT-THERE")
    assert [i.id for i in watchlist.load()] == ["JNJ"]


def test_notes_and_verdicts_survive_a_round_trip():
    items = [Item("KO", "COCA COLA CO", "2026-11-01", "Wait for P/E under 15, 'quoted, \"too\"'", "fair",
                  "2026-11-20", "overvalued")]
    watchlist.save(items)
    assert watchlist.load() == items
    assert "Wait for P/E" in watchlist.path().read_text(encoding="utf-8")
    assert watchlist.path().parent == config.DATA_DIR  # in data/, which Git ignores


def test_file_edited_in_excel_still_loads():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    watchlist.path().write_text("﻿id,name,note,extra column\nko,Coca-Cola,cheap?,x\n,,blank row,\nKO,dup,,\n",
                                encoding="utf-8")
    items = watchlist.load()
    assert [(i.id, i.name, i.note, i.verdict) for i in items] == [("KO", "Coca-Cola", "cheap?", "")]


def test_first_verdict_is_not_a_change():
    items = [Item("KO"), Item("JNJ")]
    changed = watchlist.update_verdicts(items, {"KO": "fair", "JNJ": None}, today=DAY)
    assert changed == []
    assert (items[0].verdict, items[0].verdict_since, items[0].previous_verdict) == ("fair", "2026-12-01", "")
    assert items[1].verdict == ""  # couldn't be loaded: nothing recorded


def test_a_new_verdict_is_flagged_for_two_weeks():
    item = Item("KO", verdict="fair", verdict_since="2026-10-01")
    changed = watchlist.update_verdicts([item], {"KO": "undervalued"}, today=DAY)
    assert changed == [item]
    assert (item.previous_verdict, item.verdict, item.verdict_since) == ("fair", "undervalued", "2026-12-01")
    assert item.changed_recently(today=date(2026, 12, 15))
    assert not item.changed_recently(today=date(2026, 12, 16))
    # Same verdict again, or a failed load: nothing changes.
    assert watchlist.update_verdicts([item], {"KO": "undervalued"}, today=date(2026, 12, 2)) == []
    assert watchlist.update_verdicts([item], {"KO": None}, today=date(2026, 12, 3)) == []
    assert item.verdict_since == "2026-12-01"


def test_watch_id_reopens_the_same_company():
    assert watchlist.watch_id(SimpleNamespace(ticker="NOVO-B.CO", isin="DK0062498333")) == "DK0062498333"
    assert watchlist.watch_id(SimpleNamespace(ticker="AAPL", isin="US0378331005")) == "AAPL"
    assert watchlist.watch_id(SimpleNamespace(ticker="brk.b", isin=None)) == "BRK-B"
