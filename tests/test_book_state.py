"""What a book horse has done since it was booked: its state and class ladder.

The owner's decisions of 7 Dec 2026 under test: four states read off the runs
replace STALE and WON OUT; ASLEEP is three starts since booking with no place,
woken by a class drop, first-time gear, gear taken off or the owner's trial
note; a horse that has won stays on watch, marked up in class while it races
above the class it won in; and the class ladder reads the ET figure in the
Form Guide's own words.
"""
from __future__ import annotations

from hkrd.query import blackbook_band, book_state as bs
from hkrd.store.connect import get_conn, init_db, transaction

ENTRY = {"id": "bb_1", "horse_name": "RISING PHOENIX", "added_date": "2026-04-11",
         "renewed_date": None, "source_date": "2026-04-12", "source_race_no": 8}


def _run(date, no, place, cls, gear=None):
    return (date, no, place, cls, gear)


def test_fewer_than_three_starts_without_a_place_is_new():
    assert bs.classify(ENTRY, [], "2026-05-01")["state"] == "NEW"
    two = [_run("2026-04-26", 10, 8, "3"), _run("2026-05-09", 10, 7, "3")]
    got = bs.classify(ENTRY, two, "2026-06-01")
    assert (got["state"], got["starts"]) == ("NEW", 2)


def test_the_run_it_was_booked_off_is_not_a_start():
    past = [_run("2026-04-12", 8, 4, "3"), _run("2026-04-26", 10, 8, "3")]
    assert bs.classify(ENTRY, past, "2026-05-01")["starts"] == 1


def test_a_place_since_booking_is_ran_well():
    past = [_run("2026-04-26", 10, 8, "3"), _run("2026-05-09", 10, 2, "3")]
    got = bs.classify(ENTRY, past, "2026-06-01")
    assert got["state"] == "RAN_WELL"
    assert got["text"] == "placed since booked: 2nd 9 May"


def test_rising_phoenix_won_in_class_4_and_is_up_in_class_3():
    # Booked off a Class 3 fourth, won a Class 4 on 12 Jul, then back in
    # Class 3: still on watch (it ran 2nd at 66/1 there), marked up in class.
    past = [_run("2026-04-26", 10, 8, "3"), _run("2026-05-09", 10, 7, "3"),
            _run("2026-07-12", 4, 1, "4"), _run("2026-09-13", 10, 13, "3")]
    up = bs.classify(ENTRY, past, "2026-10-07", today_class="3")
    assert up["state"] == "WON_UP"
    assert up["won"] == {"race_date": "2026-07-12", "race_no": 4, "race_class": "4"}
    assert up["text"] == "won Class 4 12 Jul since booked; up in class today (Class 3)"
    assert bs.classify(ENTRY, past, "2026-10-07", today_class="4")["state"] == "WON"
    assert bs.classify(ENTRY, past, "2026-10-07", today_class="5")["state"] == "WON"
    # A race with no class never reads as a harder one.
    assert bs.classify(ENTRY, past, "2026-10-07", today_class=None)["state"] == "WON"


def test_three_starts_without_a_place_is_asleep_until_something_changes():
    past = [_run("2026-04-26", 10, 8, "3"), _run("2026-05-09", 10, 7, "3"),
            _run("2026-06-01", 9, 5, "3")]
    asleep = bs.classify(ENTRY, past, "2026-07-01", today_class="3", last_class="3",
                         gear="B/TT")
    assert (asleep["state"], asleep["starts"], asleep["wake"]) == ("ASLEEP", 3, [])
    for kw, why in [({"today_class": "4"}, "down to Class 4"),
                    ({"gear": "B-/TT-"}, "all gear off"),
                    ({"gear": "B-/TT"}, "blinkers off"),
                    ({"gear": "B1"}, "blinkers first time"),
                    ({"note": True}, "your trial note")]:
        args = {"today_class": "3", "last_class": "3", "gear": "B/TT", **kw}
        got = bs.classify(ENTRY, past, "2026-07-01", **args)
        assert got["state"] == "WOKEN", kw
        assert why in got["wake"], (kw, got["wake"])


def test_renewing_counts_the_starts_again():
    past = [_run("2026-04-26", 10, 8, "3"), _run("2026-05-09", 10, 7, "3"),
            _run("2026-06-01", 9, 5, "3"), _run("2026-06-20", 9, 6, "3")]
    renewed = dict(ENTRY, renewed_date="2026-06-01")
    got = bs.classify(renewed, past, "2026-07-01")
    assert (got["state"], got["starts"]) == ("NEW", 1)


def test_the_ladder_reads_the_figure_by_class_hardest_first(tmp_path):
    conn = get_conn(tmp_path / "hkrd.db")
    init_db(conn)
    with transaction(conn):
        for i, (cls, place, fig) in enumerate([("4", 1, 104.0), ("4", 2, 102.0),
                                               ("3", 8, 99.0), ("3", 2, 101.0),
                                               ("5", 9, 96.0)], start=1):
            date = f"2026-0{i}-10"
            conn.execute("INSERT INTO races (race_date, race_no, venue, distance, race_class) "
                         "VALUES (?, 1, 'ST', 1200, ?)", (date, cls))
            conn.execute("INSERT INTO runners (race_date, race_no, horse_no, horse_name, place) "
                         "VALUES (?, 1, 1, 'RISING PHOENIX', ?)", (date, place))
            conn.execute("INSERT INTO runner_et (race_date, race_no, horse_no, figure, "
                         "derive_version) VALUES (?, 1, 1, ?, 'et-v6.0')", (date, fig))
    rungs = bs.ladder(conn, ["RISING PHOENIX"], before="2026-12-01")["RISING PHOENIX"]
    assert [g["label"] for g in rungs] == ["Class 3", "Class 4", "Class 5"]
    c3, c4, c5 = rungs
    assert (c3["runs"], c3["won"], c3["placed"], c3["figure"], c3["reading"]) == \
        (2, 0, 1, 100.0, "mid-field")
    assert (c4["won"], c4["placed"], c4["figure"], c4["reading"]) == \
        (1, 2, 103.0, "runs like a placed horse")
    assert c5["reading"] == "behind"
    # Two years back and no further.
    assert bs.ladder(conn, ["RISING PHOENIX"], before="2029-01-01") == {}


def test_the_band_carries_each_entrys_state_as_at_the_race(tmp_path):
    conn = get_conn(tmp_path / "hkrd.db")
    init_db(conn)
    with transaction(conn):
        for date, place in [("2026-09-06", 6), ("2026-09-13", 2), ("2026-10-01", None)]:
            conn.execute("INSERT INTO races (race_date, race_no, venue, distance, race_class) "
                         "VALUES (?, 3, 'ST', 1200, '4')", (date,))
            conn.execute("INSERT INTO runners (race_date, race_no, horse_no, horse_name, place) "
                         "VALUES (?, 3, 5, 'BOOKED', ?)", (date, place))
        conn.execute("INSERT INTO blackbook (id, horse_name, added_date, status, origin) "
                     "VALUES ('bb_0001', 'BOOKED', '2026-09-01', 'active', 'owner')")
    row = blackbook_band.declared_on("2026-10-01", conn=conn)[0]
    assert row["state"]["state"] == "RAN_WELL"
    assert row["state"]["starts"] == 2
    # Over the archived card of 13 Sep it had not placed yet.
    early = blackbook_band.for_race("2026-09-13", 3, conn=conn)[0]
    assert early["state"]["state"] == "NEW" and early["state"]["starts"] == 1
