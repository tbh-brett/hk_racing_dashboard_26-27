"""A trial's margins, what its winner won by, and its first four home.

Asked for on 8 Dec 2026: a trial winner read 0.0L in the Form Guide -- its
margin behind itself -- and a trial line said where a horse finished but not
whom it finished among. And HKJC's own margin was there to be read all along.
"""
from __future__ import annotations

import pytest

from hkrd.jobs import scrape_trials
from hkrd.query import trials as trials_q
from hkrd.query.types import format_race_time
from hkrd.store.connect import get_conn, init_db, transaction


def _batch(conn, date, no, venue, rows):
    conn.executemany(
        "INSERT INTO trials (trial_date, trial_no, horse_name, place, finish_time, "
        "lengths_behind, venue, surface) VALUES (?,?,?,?,?,?,?,?)",
        [(date, no, name, place, time, lbw, venue, "Turf")
         for name, place, time, lbw in rows])


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "t.db"
    conn = get_conn(path)
    init_db(conn)
    with transaction(conn):
        # 2026-12-04 Conghua batch 1, as HKJC published it: blank, Neck,
        # 1-1/4L, 2L, 3L.
        _batch(conn, "2026-12-04", 1, "CH", [
            ("KA YING LIGHTNING", 1, 57.33, None), ("FIERY STEED", 2, 57.38, 0.3),
            ("ENLIGHTENED MOMENT", 3, 57.54, 1.25), ("DYNAMIC GOLF", 4, 57.64, 2.0),
            ("INFINITE RESOLVE", 5, 57.99, 3.0)])
        # The same number at Sha Tin that morning, from the archive before the
        # fix: no margin stored, so the times give it.
        _batch(conn, "2026-12-04", 1, "ST", [
            ("ARCHIVE WINNER", 1, 60.00, 0.0), ("ARCHIVE SECOND", 2, 60.32, None),
            ("ARCHIVE THIRD", 3, 60.48, None)])
        # A dead heat for first.
        _batch(conn, "2026-12-03", 2, "ST", [
            ("LEFT", 1, 61.00, None), ("RIGHT", 1, 61.00, None), ("BEHIND", 3, 61.40, 2.5)])
    conn.close()
    return path


def test_hkjc_s_margin_is_read_where_the_row_has_one(db):
    conn = get_conn(db)
    b = trials_q.batch("2026-12-04", 1, venue="CH", conn=conn)
    conn.close()
    by = {r["horse_name"]: r for r in b["runners"]}
    assert by["FIERY STEED"]["margin"] == 0.3            # not 0.3 from 0.05s / 0.16
    assert by["FIERY STEED"]["margin_source"] == "hkjc"
    assert by["ENLIGHTENED MOMENT"]["margin_display"] == "1.25L"


def test_a_winner_says_what_it_won_by_not_0_0L(db):
    conn = get_conn(db)
    b = trials_q.batch("2026-12-04", 1, venue="CH", conn=conn)
    conn.close()
    winner = b["runners"][0]
    assert winner["place"] == 1
    assert winner["margin_display"] is None
    assert winner["won_by"] == 0.3 and winner["won_by_display"] == "0.30L"
    assert b["won_by_display"] == "0.30L"


def test_without_hkjc_s_margin_the_time_gap_says_so(db):
    conn = get_conn(db)
    b = trials_q.batch("2026-12-04", 1, venue="ST", conn=conn)
    conn.close()
    winner, second = b["runners"][0], b["runners"][1]
    assert second["margin"] == 2.0 and second["margin_source"] == "time"
    assert second["margin_display"] == "2.0L"            # one place: a clock's precision
    assert winner["won_by_display"] == "2.0L" and winner["won_by_source"] == "time"


def test_a_dead_heat_won_by_nothing_and_says_so(db):
    conn = get_conn(db)
    b = trials_q.batch("2026-12-03", 2, conn=conn)
    conn.close()
    assert {r["won_by_display"] for r in b["runners"] if r["place"] == 1} == {"DH"}


def test_the_form_guide_line_carries_the_first_four_of_its_own_batch(db):
    """Of ITS batch: Sha Tin's batch 1 the same morning is a different trial."""
    conn = get_conn(db)
    got = trials_q.for_horses(["DYNAMIC GOLF", "KA YING LIGHTNING"], conn=conn)
    conn.close()
    top = got["DYNAMIC GOLF"][0]["top"]
    assert [(o["place"], o["horse_name"]) for o in top] == [
        (1, "KA YING LIGHTNING"), (2, "FIERY STEED"), (3, "ENLIGHTENED MOMENT"),
        (4, "DYNAMIC GOLF")]
    assert [o["margin_display"] for o in top] == [None, "0.30L", "1.25L", "2.00L"]
    winner = got["KA YING LIGHTNING"][0]
    assert winner["won_by_display"] == "0.30L"


def test_a_trial_time_under_a_minute_keeps_its_minutes():
    """m:ss.xx for every finish, as HKJC writes it: 57.33 among 1:09.53s
    read as a different kind of number."""
    assert format_race_time(57.33) == "0:57.33"
    assert format_race_time(69.53) == "1:09.53"
    assert format_race_time(None) is None


def test_the_batch_header_time_is_written_the_same_way(db):
    conn = get_conn(db)
    b = trials_q.batch("2026-12-04", 1, venue="CH", conn=conn)
    conn.close()
    assert b["winning_time_display"] == "0:57.33"
    assert b["runners"][0]["finish_time_display"] == "0:57.33"


def test_an_unreadable_margin_costs_one_cell_not_the_trial_day():
    report = scrape_trials.TrialScrapeReport(date="2026-12-04")
    rows = [{"trial_date": "2026-12-04", "trial_no": 1, "horse_name": "A",
             "lengths_behind": "N"},
            {"trial_date": "2026-12-04", "trial_no": 1, "horse_name": "B",
             "lengths_behind": "a furlong"}]
    scrape_trials._readable_margins(rows, report)
    assert rows[0]["lengths_behind"] == "N"
    assert rows[1]["lengths_behind"] is None
    assert len(report.errors) == 1 and "a furlong" in report.errors[0]


def test_a_stray_zero_on_a_horse_that_did_not_finish_is_no_margin(tmp_path):
    """The old parser stored 0.0 for every blank LBW cell, the non-finishers'
    as well as the winner's: 809 rows in production read 0.00L until this."""
    path = tmp_path / "z.db"
    conn = get_conn(path)
    init_db(conn)
    with transaction(conn):
        _batch(conn, "2026-12-04", 2, "CH", [
            ("WINNER", 1, 58.04, 0.0), ("RUNNER UP", 2, 58.10, 0.3),
            ("DID NOT FINISH", None, None, 0.0)])
    b = trials_q.batch("2026-12-04", 2, venue="CH", conn=conn)
    conn.close()
    dnf = next(r for r in b["runners"] if r["horse_name"] == "DID NOT FINISH")
    assert dnf["margin"] is None and dnf["margin_display"] is None


# ── what the first four did next ─────────────────────────────────────────────

@pytest.fixture()
def raced(db):
    """FIERY STEED (2nd in CH batch 1) won on 9 Dec and ran 5th on 20 Dec."""
    from hkrd.store import upsert
    conn = get_conn(db)
    with transaction(conn):
        for date, place in (("2026-12-09", "1"), ("2026-12-20", "5")):
            upsert.upsert_races(conn, [{"race_date": date, "race_no": 3, "venue": "HV",
                                        "course": "B", "surface": "Turf", "going": "G",
                                        "distance": 1000}])
            upsert.upsert_runners(conn, [
                {"race_date": date, "race_no": 3, "horse_no": 1,
                 "horse_name": "FIERY STEED", "place": place, "draw": 1, "win_odds": 4.0}]
                + [{"race_date": date, "race_no": 3, "horse_no": i,
                    "horse_name": f"OTHER {i}", "place": str(i if i < 5 else i + 1),
                    "draw": i, "win_odds": 9.0} for i in range(2, 9)])
    conn.close()
    return db


def test_each_of_the_first_four_carries_its_next_race(raced):
    conn = get_conn(raced)
    got = trials_q.for_horses(["DYNAMIC GOLF"], conn=conn)
    conn.close()
    by = {o["horse_name"]: o for o in got["DYNAMIC GOLF"][0]["top"]}
    nxt = by["FIERY STEED"]["next_start"]
    assert (nxt["race_date"], nxt["place"], nxt["field_size"]) == ("2026-12-09", 1, 8)
    assert by["ENLIGHTENED MOMENT"]["next_start"] is None


def test_a_next_race_on_or_after_the_race_on_screen_is_hindsight(raced):
    conn = get_conn(raced)
    got = trials_q.for_horses(["DYNAMIC GOLF"], before="2026-12-09", conn=conn)
    later = trials_q.for_horses(["DYNAMIC GOLF"], before="2026-12-15", conn=conn)
    conn.close()
    assert got["DYNAMIC GOLF"][0]["top"][1]["next_start"] is None
    assert later["DYNAMIC GOLF"][0]["top"][1]["next_start"]["race_date"] == "2026-12-09"


# ── the win time against the morning ────────────────────────────────────────

def test_a_batch_is_timed_against_the_morning_s_others_over_its_own_trip(tmp_path):
    path = tmp_path / "m.db"
    conn = get_conn(path)
    init_db(conn)
    with transaction(conn):
        for no, win, surface, dist in ((1, 57.0, "Turf", 1000), (2, 57.6, "Turf", 1000),
                                       (3, 57.8, "Turf", 1000), (4, 70.0, "Turf", 1200),
                                       (5, 56.0, "AWT", 1000)):
            conn.execute("INSERT INTO trials (trial_date, trial_no, horse_name, place, "
                         "finish_time, venue, surface, distance) VALUES (?,?,?,?,?,?,?,?)",
                         ("2026-12-04", no, f"WINNER {no}", 1, win, "CH", surface, dist))
    feed = {b["trial_no"]: b for b in trials_q.recent_batches(date="2026-12-04", conn=conn)}
    conn.close()
    # 57.0 against the mean of 57.6 and 57.8; the 1200m and the AWT are other clocks.
    assert feed[1]["vs_morning"] == -0.7 and feed[1]["morning_batches"] == 2
    assert "vs_morning" not in feed[4]


# ── the phone ────────────────────────────────────────────────────────────────

def test_the_phone_says_what_a_book_horse_won_or_was_beaten_by():
    from hkrd.notify import compose_brief
    text = compose_brief.trials_book({"trial_date": "2026-12-04", "rows": [
        {"horse_name": "KA YING LIGHTNING", "trial_no": 1, "venue": "CH", "place": 1,
         "field_size": 7, "won_by_display": "0.30L", "band": "STANDOUT"},
        {"horse_name": "DYNAMIC GOLF", "trial_no": 1, "venue": "CH", "place": 4,
         "field_size": 7, "margin_display": "2.00L", "band": "NEGATIVE"}]})
    assert "1/7 won by 0.30L" in text and "4/7 2.00L" in text
