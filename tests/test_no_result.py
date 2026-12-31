"""A race HKJC declared void or abandoned says so, and nothing waits for it.

Race 6 of 14 November 2026 was abandoned. HKJC said so in a sentence on the race's own
page; nothing read it, so the race had runners, no placings and no reason, and every
reader took that for "not run yet": the Results page said it had not been run, the
Briefing would have called it RUNNING for the rest of the afternoon, and the phone's
night summary, which waits for every race, would never have been sent.

Under test:

  * the sentence is read from the page of the race asked about, never from another
    race's (which is what HKJC serves for one still to come) nor from a comment in its
    source, for both of its forms;
  * one such race no longer stops the evening's scrape of the whole meeting;
  * the minute job stores it and does not ask again;
  * Results, the Briefing, the night summary, the freshness strip and the nightly plan
    all read the one stored word, and a result, if one is ever stored, outranks it;
  * a strike on it is money back: not placed, not beaten, and not counted.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from hkrd.ingest import results as ingest
from hkrd.jobs import fetch_run_races, scrape_meeting
from hkrd.notify import compose_race
from hkrd.query import briefing, freshness, race_calls, results as results_q
from hkrd.store import no_result
from hkrd.store.connect import get_conn, init_db, transaction

FIXTURES = Path(__file__).parent / "fixtures"
DAY = "2026-11-14"
ABANDONED = (FIXTURES / "results_20261114_st_r6.html").read_text(encoding="utf-8")
VOID = (FIXTURES / "results_20251115_st_r8.html").read_text(encoding="utf-8")


@pytest.fixture()
def db(tmp_path, monkeypatch):
    """Three races: the first run, the second with no placings, the third run."""
    path = tmp_path / "off.db"
    monkeypatch.setenv("HKRD_DB", str(path))
    conn = get_conn(path)
    init_db(conn)
    with transaction(conn):
        for n, off in ((1, "12:30"), (2, "13:00"), (3, "13:30")):
            conn.execute("INSERT INTO races (race_date, race_no, venue, course, surface, going, "
                         "distance, race_class, off_time) VALUES (?, ?, 'ST', 'A', 'Turf', 'G', "
                         "1200, '4', ?)", (DAY, n, off))
            conn.execute("INSERT INTO market_close VALUES (?, ?, ?, 'STOP_SELL')",
                         (DAY, n, f"{DAY}T{off}:00"))
            for h in range(1, 9):
                conn.execute("INSERT INTO runners (race_date, race_no, horse_no, horse_name, place, "
                             "win_odds) VALUES (?, ?, ?, ?, ?, 5.0)",
                             (DAY, n, h, f"R{n}H{h}", None if n == 2 else h))
    yield conn
    conn.close()


def _declare(conn, race_no: int = 2, word: str = "abandoned") -> None:
    with transaction(conn):
        no_result.declare(conn, DAY, race_no, word)


# ── reading it ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize("html,date,race_no,word", [(ABANDONED, DAY, 6, "abandoned"),
                                                    (VOID, "2025-11-15", 8, "void")])
def test_hkjc_s_sentence_is_read_in_both_its_forms(html, date, race_no, word):
    assert ingest.declared_off(html, date, race_no) == word
    assert ingest.declared_off(html, date.replace("-", "/"), race_no) == word


def test_a_page_of_another_race_says_nothing_about_this_one():
    """Another meeting's, or race 6's served for a race 7 still to come."""
    assert ingest.declared_off(ABANDONED, "2027-01-01", 6) is None
    assert ingest.declared_off(ABANDONED, DAY, 7) is None
    assert ingest.declared_off(ABANDONED, DAY, 1) is None


@pytest.mark.parametrize("page,race_no", [(ABANDONED, 2), (VOID, 2)])
def test_such_a_page_leaves_the_race_waiting(db, monkeypatch, page, race_no):
    """Both forms, and the second has a table of runners marked VOID."""
    monkeypatch.setattr(ingest, "fetch_html", lambda url, params, session=None: page)
    got = fetch_run_races.fetch(DAY)
    assert got.off == [] and len(got.waiting) == 1 and got.waiting[0].startswith(f"R{race_no}")
    assert no_result.declared(db, DAY) == {}


def test_a_comment_in_the_source_is_not_a_declaration():
    page = ABANDONED.replace("<div>This race is declared", "<!-- This race is declared").replace(
        "refunded.</div>", "refunded. -->")
    assert "This race is declared" in page and ingest.declared_off(page, DAY, 6) is None


def test_one_such_race_does_not_stop_the_meeting(monkeypatch):
    """The November 2025 form raised out of the walk, and the evening stored nothing
    at all of a meeting whose other nine races had run."""
    good = (FIXTURES / "results_race.html").read_text(encoding="utf-8")
    monkeypatch.setattr(ingest, "fetch_html", lambda url, params, session=None:
                        VOID if params.get("RaceNo") == "8" else good)
    races = ingest.fetch_meeting("2025-11-15", "ST", max_races=9)
    assert [r["race_no"] for r in races if r["runners"]] == [1, 2, 3, 4, 5, 6, 7, 9]
    assert [(r["race_no"], r["no_result"]) for r in races if not r["runners"]] == [(8, "void")]


# ── storing it ───────────────────────────────────────────────────────────────
def test_the_minute_job_stores_it_and_does_not_ask_again(db, monkeypatch):
    asked = []

    def page(date, venue, no, session=None):
        asked.append(no)
        raise ingest.VoidRace("declared abandoned", "abandoned")

    monkeypatch.setattr(fetch_run_races.results_ingest, "fetch_race", page)
    first = fetch_run_races.fetch(DAY)
    assert asked == [2] and first.off == ["R2: declared abandoned, no result"]
    assert "declared abandoned" in first.render()
    assert no_result.declared(db, DAY) == {2: "abandoned"}
    fetch_run_races.fetch(DAY)
    assert asked == [2]


def test_the_evening_scrape_stores_it_and_the_races_beside_it(db, monkeypatch):
    good = {"race_date": DAY, "race_no": 1, "venue": "ST", "distance": 1200, "runners": [
        {"horse_no": "1", "horse_name": "R1H1", "place": "1", "win_odds": "5.0"}]}
    monkeypatch.setattr(scrape_meeting.racecard_ingest, "fetch_meeting",
                        lambda *a, **k: {"races": [], "errors": []})
    monkeypatch.setattr(scrape_meeting.results_ingest, "fetch_meeting", lambda *a, **k: [
        good, {"race_date": DAY, "race_no": 2, "venue": "ST", "runners": [],
               "no_result": "abandoned"}])
    report = scrape_meeting.scrape_meeting(DAY, "ST")
    assert no_result.declared(db, DAY) == {2: "abandoned"} and report.races == 1
    assert any("R2" in w and "declared abandoned" in w for w in report.warnings)
    assert not any(e.startswith("results") for e in report.errors)


def test_a_result_outranks_the_word_and_a_wrong_word_is_refused(db):
    _declare(db, 1)
    assert no_result.declared(db, DAY) == {}              # race 1 has its placings
    with pytest.raises(ValueError):
        no_result.declare(db, DAY, 2, "postponed")


def test_an_older_database_gains_the_column(tmp_path):
    path = tmp_path / "old.db"
    conn = get_conn(path)
    init_db(conn)
    conn.execute("ALTER TABLE races DROP COLUMN no_result")
    init_db(conn)
    assert "no_result" in {r["name"] for r in conn.execute("PRAGMA table_info(races)")}
    conn.close()


# ── what reads it ────────────────────────────────────────────────────────────
def test_the_results_page_is_told_which(db):
    before = results_q.race_result(DAY, 2, conn=db)
    assert before["run"] is False and before["no_result"] is None
    _declare(db)
    after = results_q.race_result(DAY, 2, conn=db)
    assert after["run"] is False and after["no_result"] == "abandoned"
    got = results_q.meeting_results(DAY, conn=db)
    assert [(r["race_no"], r["run"], r["no_result"]) for r in got["races"]] == [
        (1, True, None), (2, False, "abandoned"), (3, True, None)]
    assert (got["run"], got["total"]) == (2, 3)


def test_a_race_that_does_not_exist_is_not_on_the_results_page(db):
    """Races 10 and 11 of 15 July 2026, a nine-race night: rows with nobody in them,
    each a chip that said "has not been run" and led to a 404."""
    db.execute("INSERT INTO races (race_date, race_no, venue) VALUES (?, 4, 'ST')", (DAY,))
    assert [r["race_no"] for r in results_q.meeting_results(DAY, conn=db)["races"]] == [1, 2, 3]


def test_the_briefing_does_not_wait_for_it(db):
    races = [{"race_no": 1, "run": True}, {"race_no": 2, "run": False}]
    now = dt.datetime(2026, 11, 14, 18, 0)
    assert briefing._stage(DAY, now, [], races) != "settled"
    _declare(db)
    got = briefing.meeting(DAY, conn=db, now=now)
    assert [(r["race_no"], r["run"], r["no_result"]) for r in got["races"]] == [
        (1, True, None), (2, True, "abandoned"), (3, True, None)]
    assert got["stage"] == "settled" and got["races"][1]["reasons"] == []


def test_the_night_summary_does_not_wait_for_it(db):
    now = dt.datetime(2026, 11, 14, 18, 0, tzinfo=race_calls.HK)
    kinds = lambda: [c["kind"] for c in race_calls.due(db, now=now)]
    assert "night" not in kinds()
    _declare(db)
    assert kinds().count("night") == 1 and kinds().count("result") == 2


def test_the_night_summary_says_so():
    group = {"runs": 0, "won": 0, "placed": 0, "exp_won": 0.0, "exp_placed": 0.0}
    night = {"race_date": DAY, "venue": "ST", "races": 10, "winners": [], "to_review": [],
             "groups": {k: group for k in ("book", "screen", "top")}, "off": {6: "abandoned"},
             "yes": [{"race_no": 6, "horse_no": 3, "horse_name": "SIX", "place": None,
                      "placed": False, "bet": True, "off": "abandoned"}]}
    text = compose_race.night(night)
    assert "10 races run · R6 abandoned" in text
    assert "R6 #3 SIX: race abandoned · a bet" in text


def test_a_last_race_that_was_called_off_is_not_a_result_owed(db):
    now = dt.datetime(2026, 11, 14, 20, 0, tzinfo=race_calls.HK)
    db.execute("UPDATE runners SET place = NULL WHERE race_date = ? AND race_no = 3", (DAY,))
    assert freshness._results_owed(db, now=now) == [DAY]
    _declare(db, 3)
    _declare(db, 2)
    assert freshness._results_owed(db, now=now) == []
