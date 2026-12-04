"""The freshness strip, and what "stale" means for each source.

The strip was reading `/api/status` — the MODEL status endpoint — and rendering
its `tables` key, so it showed how much of the archive had been DERIVED rather
than how current the data is. `/api/ops/status` had the real answer and nothing
called it.

The rule these tests pin is that each source is judged against its OWN normal.
Odds go stale in minutes; barrier trials are published weekly. One shared
threshold calls odds fine and trials broken, or the reverse.
"""
from __future__ import annotations

import datetime as dt

import pytest

from hkrd.query import freshness as fq
from hkrd.store.connect import get_conn, init_db, transaction

NOW = dt.datetime(2026, 7, 15, 16, 22, tzinfo=dt.timezone.utc)


def _ago(minutes: int) -> str:
    return (NOW - dt.timedelta(minutes=minutes)).isoformat()


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "f.db"
    conn = get_conn(path)
    init_db(conn)
    with transaction(conn):
        for job, mins in (("scrape_meeting:card", 122),
                          ("scrape_odds", 47),
                          ("scrape_trials", 4320),
                          ("scrape_meeting:vet", 118)):
            conn.execute(
                "INSERT INTO job_runs (job, started_at, finished_at, ok, detail) "
                "VALUES (?, ?, ?, 1, ?)",
                (job, _ago(mins + 1), _ago(mins), f"{job} wrote rows"))
    conn.close()
    return path


def _by_key(path):
    conn = get_conn(path)
    try:
        return {s["key"]: s for s in fq.strip(conn=conn, now=NOW)["sources"]}
    finally:
        conn.close()


def test_each_source_is_judged_against_its_own_normal(db):
    """47 minutes is stale for odds and current for everything else."""
    s = _by_key(db)
    assert s["odds"]["stale"] is True        # normal 15m
    assert s["card"]["stale"] is False       # normal 12h, age 2h
    assert s["vet"]["stale"] is False        # normal 12h, age ~2h


def test_three_days_is_current_for_trials(db):
    """Trials are published weekly. A shared threshold would call this broken."""
    s = _by_key(db)
    assert s["trials"]["age"] == "3d"
    assert s["trials"]["stale"] is False


def test_a_source_that_never_ran_reads_as_neither_fresh_nor_stale(db):
    """Never-run and overdue need different answers: the fix differs."""
    s = _by_key(db)
    assert s["results"]["minutes"] is None
    assert s["results"]["mark"] == "—"
    assert s["results"]["stale"] is False


def test_the_mark_carries_what_the_run_wrote(db):
    """A job that ran and stored nothing is the failure this strip is for."""
    assert _by_key(db)["card"]["detail"]


def test_age_reads_in_the_coarsest_honest_unit():
    assert fq.age_label(47) == "47m"
    assert fq.age_label(122) == "2h"
    assert fq.age_label(4320) == "3d"
    assert fq.age_label(None) == "—"


def test_odds_prefer_their_own_capture_time(db):
    """Odds rows carry a capture stamp, which beats "when the job ran"."""
    conn = get_conn(db)
    with transaction(conn):
        conn.execute(
            "INSERT INTO odds_snapshots (race_date, race_no, horse_no, "
            "captured_at, win_odds) VALUES ('2026-07-15', 1, 1, ?, 3.0)",
            (_ago(5),))
    conn.close()
    s = _by_key(db)
    assert s["odds"]["age"] == "5m"
    assert s["odds"]["stale"] is False


def test_a_tz_naive_job_row_does_not_crash_the_strip(db):
    """job_log writes UTC; a row without an offset must still subtract."""
    conn = get_conn(db)
    with transaction(conn):
        conn.execute(
            "INSERT INTO job_runs (job, started_at, finished_at, ok, detail) "
            "VALUES ('scrape_meeting:results', '2026-07-15T14:00:00', "
            "'2026-07-15T14:02:00', 1, '9 races')")
    conn.close()
    assert _by_key(db)["results"]["minutes"] == 140


# ── a failed run is not a fresh one, and must not read as one ────────────────
#
# The strip's timestamp comes from `_last_success`, which reads ok=1 rows only.
# That is the right rule and these pin it — but it is also what made a working
# scraper unreadable. `scrape_meeting` logged the card source ok=0 whenever the
# card ended below the walk limit, because HKJC answers the race after the last
# one with an error panel and the parser filed that as an unreadable header.
# Every 10-race meeting therefore rendered "Card —" on a scrape that had just
# stored 120 declared runners, which trains the eye to ignore the strip.

def _fail(path, job, minutes):
    conn = get_conn(path)
    with transaction(conn):
        conn.execute(
            "INSERT INTO job_runs (job, started_at, finished_at, ok, detail) "
            "VALUES (?, ?, ?, 0, 'racecard: race header unreadable')",
            (job, _ago(minutes + 1), _ago(minutes)))
    conn.close()


def test_a_newer_failed_run_does_not_freshen_a_source(db):
    """A run that failed says nothing about how current the data is. The age
    stays the last one that actually landed rows."""
    _fail(db, "scrape_meeting:card", 5)
    s = _by_key(db)
    assert s["card"]["age"] == "2h"
    assert s["card"]["mark"] == "✓"


def test_a_source_whose_only_run_failed_reads_as_never_run(db):
    """What the header actually showed: "Card —". No age, no tick, on a card
    scrape that worked. Never-run and failed look the same from here, so
    logging a success as a failure hides it completely."""
    _fail(db, "scrape_meeting:results", 5)
    s = _by_key(db)
    assert s["results"]["minutes"] is None
    assert s["results"]["mark"] == "—"


# ── results: overdue only while a meeting that has run is missing them ───────
#
# Aged on the clock alone, Results read ⚠ four hours after every meeting until
# the next one, and the click it asked for re-read results already stored
# (23 and 26 Nov 2026). The tags it seemed to promise come from HKJC's comments
# on running, which are posted four to five days after a meeting.

def _meeting(path, date, *, off="20:15", results=True, comments=True):
    conn = get_conn(path)
    with transaction(conn):
        for n in (1, 2):
            conn.execute(
                "INSERT INTO races (race_date, race_no, venue, off_time) "
                "VALUES (?, ?, 'HV', ?)", (date, n, off))
            conn.execute(
                "INSERT INTO runners (race_date, race_no, horse_no, horse_name,"
                " place) VALUES (?, ?, 1, ?, ?)",
                (date, n, f"HORSE {n}", "1" if results else None))
            conn.execute(
                "INSERT INTO runner_comments (race_date, race_no, horse_no,"
                " comment_text, source) VALUES (?, ?, 1, ?, 'corunning')",
                (date, n, "Kept on well." if comments else
                 "No Comments on Running information for this horse."))
        conn.execute(
            "INSERT INTO job_runs (job, started_at, finished_at, ok, detail) "
            "VALUES ('scrape_meeting:results', ?, ?, 1, '2 races')",
            (_ago(2 * 1440 + 1), _ago(2 * 1440)))
    conn.close()


def test_old_results_are_not_overdue_when_no_meeting_is_owed(db):
    _meeting(db, "2026-07-13")
    s = _by_key(db)["results"]
    assert s["age"] == "2d" and s["stale"] is False and s["mark"] == "✓"
    assert "every meeting" in s["note"]


def test_a_meeting_run_without_results_is_overdue(db):
    """NOW is 00:22 on 16 Jul in Hong Kong: 15 Jul's last race went off at
    20:15 and has no result."""
    _meeting(db, "2026-07-15", results=False)
    s = _by_key(db)["results"]
    assert s["stale"] is True and "2026-07-15" in s["note"]


def test_a_meeting_still_to_run_is_not_owed(db):
    _meeting(db, "2026-07-16", off="13:00", results=False)
    assert _by_key(db)["results"]["stale"] is False


def test_comments_still_to_come_are_said_not_flagged(db):
    _meeting(db, "2026-07-13", comments=False)
    s = _by_key(db)["results"]
    assert s["stale"] is False
    assert "pending for 2026-07-13" in s["note"]


def test_the_card_counts_as_checked_when_the_scheduled_run_looked(db):
    """No new card is not a stale card: the nightly looked four days ahead."""
    conn = get_conn(db)
    with transaction(conn):
        conn.execute("UPDATE job_runs SET finished_at = ? WHERE job = "
                     "'scrape_meeting:card'", (_ago(3 * 1440),))
        conn.execute(
            "INSERT INTO job_runs (job, started_at, finished_at, ok, detail) "
            "VALUES ('nightly', ?, ?, 1, 'nothing outstanding')",
            (_ago(61), _ago(60)))
    conn.close()
    s = _by_key(db)["card"]
    assert s["age"] == "1h" and s["stale"] is False and s["note"]
