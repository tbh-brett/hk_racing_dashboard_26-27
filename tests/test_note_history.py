"""A note keeps what it said before each race, whatever is written over it later.

New words are a new date, by design: a note rewritten after the race is hindsight
(docs/book-tiers.md). But the words that were there before the race were not, and
until 31 Dec 2026 correcting a note after the horse had run again took them away:
the text was replaced, the date moved past the race, and the race lost its note.

Under test:

  * saving a run note again with the same words does not move its date, as a trial
    note's never did;
  * new words after the next race leave that race the words it had, and the races
    after it read the new ones -- for a run note and a trial note alike;
  * the system's reading is never the owner's, even once he has written over it;
  * of several versions, a race reads the last one written before its own off;
  * deleting a note deletes what it said before.
"""
from __future__ import annotations

import datetime as dt

import pytest

from hkrd.jobs import clock, write_notes
from hkrd.query import book_tier as bt
from hkrd.query.banker_facts import evidence
from hkrd.store.connect import get_conn, init_db, transaction

FIRST, SECOND = "2026-10-01", "2026-10-15"        # the horse's next two races, off 16:10 HKT


@pytest.fixture()
def book(tmp_path, monkeypatch):
    path = tmp_path / "notes.db"
    monkeypatch.setenv("HKRD_DB", str(path))
    conn = get_conn(path)
    init_db(conn)
    with transaction(conn):
        for date, no, place in (("2026-09-20", 3, 5), (FIRST, 7, 4), (SECOND, 2, None)):
            conn.execute("INSERT INTO races (race_date, race_no, venue, distance, off_time) "
                         "VALUES (?, ?, 'ST', 1200, '16:10')", (date, no))
            conn.execute("INSERT INTO runners (race_date, race_no, horse_no, horse_name, place) "
                         "VALUES (?, ?, 1, 'STEADY', ?)", (date, no, place))
    yield conn
    conn.close()


@pytest.fixture()
def at(monkeypatch):
    def stop(when: str) -> None:
        moment = dt.datetime.fromisoformat(when).replace(
            tzinfo=dt.timezone(dt.timedelta(hours=8))).astimezone(dt.timezone.utc)
        monkeypatch.setattr(clock, "_clock", lambda: moment)
    return stop


def _tier(conn, date: str) -> dict | None:
    got = bt.for_meeting(date, conn=conn, with_record=False)
    return next(iter(got.values()), None)


def test_the_same_words_saved_again_do_not_move_the_date(book, at):
    at("2026-09-21 10:00")
    first = write_notes.save_note("STEADY", "2026-09-20", 3, "ran on late, unlucky")
    at("2026-10-02 10:00")
    again = write_notes.save_note("STEADY", "2026-09-20", 3, "ran on late, unlucky ")
    assert again["written_at"] == first["written_at"] == "2026-09-21T02:00:00+00:00"
    assert book.execute("SELECT count(*) FROM note_history").fetchone()[0] == 0


def test_a_run_note_reworded_after_the_next_race_still_stands_for_that_race(book, at):
    at("2026-09-21 10:00")
    write_notes.save_note("STEADY", "2026-09-20", 3, "ran on late, unluky")
    before = _tier(book, FIRST)
    assert before["tier"] == "RUN_NOTE" and evidence(before)["noted"]
    at("2026-10-02 10:00")                                 # it has run again since
    new = write_notes.save_note("STEADY", "2026-09-20", 3, "ran on late, unlucky")
    assert new["written_at"] == "2026-10-02T02:00:00+00:00"          # new words, new date
    after = _tier(book, FIRST)
    assert after["tier"] == "RUN_NOTE" and evidence(after)["noted"]
    assert after["run_note"]["note"] == "ran on late, unluky"        # as it stood that day


def test_a_note_first_written_after_the_race_is_still_hindsight(book, at):
    at("2026-10-02 10:00")
    write_notes.save_note("STEADY", "2026-09-20", 3, "knew it would win")
    at("2026-10-03 10:00")
    write_notes.save_note("STEADY", "2026-09-20", 3, "knew it would win!")
    assert _tier(book, FIRST) is None


def test_a_trial_note_reworded_after_the_race_still_stands_for_it(book, at):
    at("2026-09-28 10:00")
    write_notes.save_trial_note("STEADY", "2026-09-26", 1, "asked, found plenty",
                                asked=1, response="strong")
    at("2026-10-02 10:00")
    write_notes.save_trial_note("STEADY", "2026-09-26", 1, "asked, found nothing", asked=1,
                                response="none")
    got = _tier(book, FIRST)
    assert got["tier"] == "NOTE"
    assert (got["note"]["note"], got["note"]["response"]) == ("asked, found plenty", "strong")


def test_each_race_reads_the_last_words_written_before_it(book, at):
    """Three versions, the horse's last start the September run for the first race; a
    note counts from its own off, so the third version is nobody's yet."""
    for when, words in (("2026-09-21 10:00", "one"), ("2026-10-01 09:00", "two"),
                        ("2026-10-01 18:00", "three")):
        at(when)
        write_notes.save_note("STEADY", "2026-09-20", 3, words)
    assert _tier(book, FIRST)["run_note"]["note"] == "two"
    kept = [r[0] for r in book.execute("SELECT note FROM note_history ORDER BY written_at")]
    assert kept == ["one", "two"]
    # The second race reads the note on the horse's last start before it, 1 October's.
    at("2026-10-02 10:00")
    write_notes.save_note("STEADY", FIRST, 7, "held up twice")
    assert _tier(book, SECOND)["run_note"]["note"] == "held up twice"


def test_the_system_s_words_never_become_the_owner_s(book, at):
    at("2026-09-21 10:00")
    with transaction(book):
        write_notes.add_system_note(book, "STEADY", "2026-09-20", 3, "held up")
    assert _tier(book, FIRST) is None
    at("2026-10-02 10:00")
    write_notes.save_note("STEADY", "2026-09-20", 3, "held up, my words")
    assert _tier(book, FIRST) is None                      # his were written after it


def test_deleting_a_note_deletes_what_it_said_before(book, at):
    at("2026-09-21 10:00")
    write_notes.save_note("STEADY", "2026-09-20", 3, "one")
    write_notes.save_trial_note("STEADY", "2026-09-26", 1, "one")
    at("2026-10-02 10:00")
    write_notes.save_note("STEADY", "2026-09-20", 3, "two")
    write_notes.save_trial_note("STEADY", "2026-09-26", 1, "two")
    assert _tier(book, FIRST)["tier"] == "NOTE"
    assert write_notes.delete_note("STEADY", "2026-09-20", 3)
    assert write_notes.delete_trial_note("STEADY", "2026-09-26", 1)
    assert book.execute("SELECT count(*) FROM note_history").fetchone()[0] == 0
    assert _tier(book, FIRST) is None
