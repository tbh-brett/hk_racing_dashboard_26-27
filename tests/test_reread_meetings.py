"""jobs/reread_meetings — the Results button, run on Monday and Thursday mornings.

What matters is which meetings it picks, and that it reads them the way the
button does. A re-read that quietly picks no meeting looks exactly like one
that read the right one.
"""
from __future__ import annotations

import datetime as dt

import pytest

from hkrd.jobs import derive_all, reread_meetings
from hkrd.jobs import scrape_meeting as scrape_job
from hkrd.store import job_log, upsert
from hkrd.store.connect import get_conn, init_db, transaction

MONDAY = dt.date(2026, 11, 16)


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "reread.db"
    monkeypatch.setenv("HKRD_DB", str(path))
    conn = get_conn(path)
    init_db(conn)
    conn.close()
    return path


def _meeting(db, date: str, venue: str, *, results: bool = True) -> None:
    conn = get_conn(db)
    with transaction(conn):
        upsert.upsert_races(conn, [
            {"race_date": date, "race_no": n, "venue": venue, "distance": 1200,
             "course": "A", "surface": "Turf", "going": "G", "race_class": "4"}
            for n in (1, 2)])
        upsert.upsert_runners(conn, [
            {"race_date": date, "race_no": n, "horse_no": h,
             "horse_name": f"HORSE {n}{h}",
             "place": str(h) if results else None}
            for n in (1, 2) for h in (1, 2)])
    conn.close()


def _scrapes(monkeypatch, races: int = 2) -> list[tuple]:
    """Record every call to `scrape_meeting`, answering as a meeting that was run."""
    calls: list[tuple] = []

    def fake(date, venue, **kw):
        calls.append((date, venue, kw.get("post_race")))
        return scrape_job.ScrapeReport(date=date, venue=venue, races=races,
                                       runners=races * 2, comments=races * 2,
                                       dividends=races)
    monkeypatch.setattr(scrape_job, "scrape_meeting", fake)
    return calls


# ── which meetings ───────────────────────────────────────────────────────────

def test_monday_reads_thursday_to_sunday(db):
    """--back 4 on a Monday: the Sunday meeting and anything since Thursday."""
    _meeting(db, "2026-11-11", "HV")          # Wednesday: Thursday's to read
    _meeting(db, "2026-11-12", "ST")          # Thursday
    _meeting(db, "2026-11-15", "ST")          # Sunday
    got = reread_meetings.recent_meetings(db, today=MONDAY, back=4)
    assert got == [("2026-11-12", "ST"), ("2026-11-15", "ST")]


def test_thursday_reads_monday_to_wednesday(db):
    """--back 3 on a Thursday: Wednesday's meeting, and not Sunday's again."""
    _meeting(db, "2026-11-15", "ST")          # Sunday: read on Monday
    _meeting(db, "2026-11-18", "HV")          # Wednesday
    got = reread_meetings.recent_meetings(
        db, today=dt.date(2026, 11, 19), back=3)
    assert got == [("2026-11-18", "HV")]


def test_today_and_upcoming_cards_are_not_read(db):
    """A meeting today is still running, and a card has no results to read.
    Both belong to `nightly`."""
    _meeting(db, MONDAY.isoformat(), "ST", results=False)
    _meeting(db, "2026-11-18", "HV", results=False)
    assert reread_meetings.recent_meetings(db, today=MONDAY, back=4) == []


def test_a_meeting_with_no_results_at_all_is_left_to_nightly(db):
    _meeting(db, "2026-11-15", "ST", results=False)
    assert reread_meetings.recent_meetings(db, today=MONDAY, back=4) == []


def test_a_dry_run_names_the_meetings_and_fetches_nothing(db, monkeypatch):
    _meeting(db, "2026-11-15", "ST")
    calls = _scrapes(monkeypatch)
    report = reread_meetings.run(db, today=MONDAY, dry_run=True)
    assert report.meetings == [("2026-11-15", "ST")]
    assert calls == []


# ── reading them ─────────────────────────────────────────────────────────────

def test_each_meeting_is_read_as_the_results_button_reads_it(db, monkeypatch):
    """post_race, as the button passes it. Without it the comments on running,
    dividends and vet records are not asked for."""
    _meeting(db, "2026-11-12", "ST")
    _meeting(db, "2026-11-15", "ST")
    calls = _scrapes(monkeypatch)
    derived: list[list[str]] = []
    monkeypatch.setattr(derive_all, "run_landed",
                        lambda db, dates: derived.append(dates)
                        or derive_all.DeriveReport())

    report = reread_meetings.run(db, today=MONDAY)
    assert report.ok, report.errors
    assert calls == [("2026-11-12", "ST", True), ("2026-11-15", "ST", True)]
    assert derived == [["2026-11-12", "2026-11-15"]]
    assert len(report.read) == 2 and "2 races" in report.read[1]


def test_a_meeting_that_comes_back_empty_is_an_error(db, monkeypatch):
    """The database says it was run. Nothing back is a failure, not a quiet
    morning, and nothing is derived from it."""
    _meeting(db, "2026-11-15", "ST")
    _scrapes(monkeypatch, races=0)
    monkeypatch.setattr(derive_all, "run_landed",
                        lambda *a, **k: pytest.fail("derived from nothing"))

    report = reread_meetings.run(db, today=MONDAY)
    assert not report.ok
    assert "2026-11-15 ST" in report.errors[0]


def test_a_morning_with_no_meeting_says_so(db, monkeypatch):
    calls = _scrapes(monkeypatch)
    report = reread_meetings.run(db, today=MONDAY)
    assert report.ok and calls == []
    assert report.one_line() == "no meeting run in the window"


def test_the_run_is_recorded(db, monkeypatch):
    yesterday = (dt.date.today() - dt.timedelta(days=1)).isoformat()
    _meeting(db, yesterday, "ST")
    _scrapes(monkeypatch)
    monkeypatch.setattr(derive_all, "run_landed",
                        lambda *a, **k: derive_all.DeriveReport())

    assert reread_meetings.main(["--db", str(db)]) == 0
    conn = get_conn(db)
    last = job_log.last_run(conn, "reread_meetings")
    conn.close()
    assert last and last["ok"] and f"{yesterday} ST" in last["detail"]
