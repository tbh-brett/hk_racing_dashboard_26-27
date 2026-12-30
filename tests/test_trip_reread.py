"""A meeting's trips are read again when its Comments on Running land after them
(`jobs/derive_all.reread_trips`, run by `jobs/nightly`).

HKJC writes the comments up five to eight days after a meeting, so its trips are
first read on results night, from the placeholder. Until 13 Nov 2026 the night
the comments landed rebuilt the tags and nothing else, and 21 Oct to 4 Nov sat
with `has_comment` 0 on all 577 runs and their comments stored: the Speed Map's
shape models read every one as a run with no lane, cover or traffic stated.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from hkrd.ingest import racecard
from hkrd.ingest._client import NotFound
from hkrd.jobs import derive_all, nightly, rebuild_trip, scrape_standards
from hkrd.store import upsert
from hkrd.store.connect import get_conn, init_db, transaction

DATE = "2026-10-25"
PLACEHOLDER = "No Comments on Running information for this horse."
REAL = "Began only fairly, raced three wide without cover, held up early in the straight."


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "trip.db"
    monkeypatch.setenv("HKRD_DB", str(path))
    conn = get_conn(path)
    init_db(conn)
    with transaction(conn):
        upsert.upsert_races(conn, [{"race_date": DATE, "race_no": n, "venue": "ST", "distance": 1200,
                                    "course": "A", "surface": "Turf", "going": "G", "race_class": "4"}
                                   for n in (1, 2)])
        upsert.upsert_runners(conn, [{"race_date": DATE, "race_no": n, "horse_no": h, "horse_name": f"HORSE {n}{h}",
                                      "place": str(h), "win_odds": 3.0 * h, "running_positions": f"{h} {h} {h}",
                                      "section_times": "24.13; 22.33; 22.13"}
                                     for n in (1, 2) for h in (1, 2, 3)])
        upsert.upsert_dividends(conn, [{"race_date": DATE, "race_no": n, "pool": pool, "combination": combo,
                                        "dividend": 25.0} for n in (1, 2)
                                       for pool, combo in (("WIN", "1"), ("TRIO", "1,2,3"))])
    conn.close()
    _comments(path, PLACEHOLDER)
    rebuild_trip.rebuild(path, date=DATE)          # results night: the trips read from the placeholder
    return path


def _comments(db: Path, text: str) -> None:
    conn = get_conn(db)
    with transaction(conn):
        upsert.upsert_comments(conn, [{"race_date": DATE, "race_no": n, "horse_no": h, "comment_text": text,
                                       "source": "corunning"} for n in (1, 2) for h in (1, 2, 3)])
    conn.close()


def _read(db: Path) -> tuple[int, int, int]:
    """(runs, runs read with a comment, runs read as no cover before the straight)."""
    conn = get_conn(db)
    try:
        r = conn.execute("SELECT count(*), sum(has_comment), sum(nocover_pre) FROM runner_trip "
                         "WHERE race_date = ?", (DATE,)).fetchone()
        return int(r[0]), int(r[1] or 0), int(r[2] or 0)
    finally:
        conn.close()


def test_a_placeholder_is_no_comment_and_is_not_read_again(db: Path) -> None:
    assert _read(db) == (6, 0, 0)
    dates, out = derive_all.reread_trips(db)
    assert dates == [] and not out.errors


def test_comments_that_land_after_the_trips_are_read_into_them_once(db: Path) -> None:
    _comments(db, REAL)
    dates, out = derive_all.reread_trips(db)
    assert dates == [DATE] and not out.errors
    assert out.written["runner_trip"] == 6
    runs, commented, nocover = _read(db)
    assert (runs, commented) == (6, 6) and nocover == 6
    assert derive_all.reread_trips(db)[0] == []             # read; nothing left to do


def test_a_meeting_still_unread_after_its_rebuild_is_an_error_not_a_quiet_loop(
        db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _comments(db, REAL)
    monkeypatch.setattr(derive_all, "run", lambda *a, **k: derive_all.DeriveReport())
    dates, out = derive_all.reread_trips(db)
    assert dates == [DATE]
    assert len(out.errors) == 1 and DATE in out.errors[0] and "still read none" in out.errors[0]


def test_the_night_the_comments_land_reads_the_trips_and_says_so(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The nightly path end to end: a settled meeting waiting only on its comments,
    whose comments arrive tonight."""
    today = dt.date.fromisoformat(DATE) + dt.timedelta(days=6)
    plans = {p.date: p for p in nightly.plan_window(db, today=today)}
    assert plans[DATE].comments_only

    def land(report, date, *, db, session):
        _comments(db, REAL)
        report.scraped.append(f"{date}: comments on running, 6 runners")
        return True

    monkeypatch.setattr(nightly, "_comments", land)
    monkeypatch.setattr(racecard, "fetch_race", lambda *a, **k: (_ for _ in ()).throw(NotFound("404")))
    monkeypatch.setattr(scrape_standards, "refresh", lambda *a, **k: None)
    monkeypatch.setattr(nightly, "_model", lambda *a, **k: None)
    monkeypatch.setattr(nightly, "_record_screen", lambda *a, **k: None)

    report = nightly.run(db, today=today)
    assert report.ok, report.errors
    assert _read(db)[1] == 6
    assert report.trips_read and DATE in report.trips_read[0]
    assert "trips read from comments on running" in report.one_line()
    assert "trips re-read" in report.render()

    # the next night has nothing to read again, and says nothing about it
    again = nightly.run(db, today=today)
    assert again.ok and not again.trips_read
