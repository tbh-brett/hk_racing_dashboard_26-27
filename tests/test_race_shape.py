"""The race shape drawn bird's-eye on the Form Guide: model/race_shape and its block in
query/pace_view.

The picture makes three claims and these tests pin each to the method the lane check chose:
where a runner settles (the pace map's own order), which lane (the shape model's expected lane
rounded, never packed), and how far apart (real races of the course and trip under each pace).
"""
from __future__ import annotations

import gzip
import json

import pytest

from hkrd.model import race_shape as rs
from hkrd.query import pace_view as pace_view_q
from hkrd.store.connect import get_conn, transaction

from tests.test_pace_view import DATE, db  # noqa: F401  (the pace map's card, reused)


def test_the_settled_frame_is_800_m_from_home_where_hkjcs_first_aerial_view_is() -> None:
    # HKJC times every section but the first over 400 m: every trip from 1200 m has a mark 800 m out
    assert rs.marks(1200, 3) == {"settle": 0, "settle_m": 400, "turn": 1}
    assert rs.marks(1400, 4) == {"settle": 1, "settle_m": 600, "turn": 2}
    assert rs.marks(1650, 4) == {"settle": 1, "settle_m": 850, "turn": 2}
    assert rs.marks(1800, 5) == {"settle": 2, "settle_m": 1000, "turn": 3}
    assert rs.marks(2400, 6) == {"settle": 3, "settle_m": 1600, "turn": 4}
    for d, n in ((1200, 3), (1400, 4), (1600, 4), (1650, 4), (1800, 5), (2000, 5), (2200, 6), (2400, 6)):
        assert d - rs.marks(d, n)["settle_m"] == 800
    # at 1000 m the 800 m mark is 200 m from the start, too early: the next mark is used
    assert rs.marks(1000, 3) == {"settle": 1, "settle_m": 600, "turn": 1}
    assert rs.marks(1200, 2)["turn"] is None


def test_the_sha_tin_straight_has_no_home_turn() -> None:
    assert not rs.has_turn("ST", "Turf", 1000)
    assert rs.has_turn("HV", "Turf", 1000) and rs.has_turn("ST", "AWT", 1200)


def test_the_expected_lane_is_rounded_to_a_row_and_never_invented() -> None:
    assert [rs.row(x) for x in (1.01, 1.49, 1.51, 2.65, 3.9, 0.7, 7.2)] == [1, 1, 2, 3, 4, 1, 5]
    assert rs.row(None) is None


def test_only_the_back_half_goes_round_or_through_at_the_turn_and_only_when_the_sim_is_clear() -> None:
    assert rs.turn_row(1.8, 0.8, 0.45, 0.20) == 3        # sent round: wide
    assert rs.turn_row(1.8, 0.8, 0.20, 0.45) == 1        # sent through: the rail
    assert rs.turn_row(1.8, 0.8, 0.30, 0.25) == 2        # not clear by the margin: its own turn lane
    assert rs.turn_row(1.2, 0.2, 0.60, 0.00) == 1        # the front half keeps its turn lane
    assert rs.turn_row(None, 0.8, 0.6, 0.0) is None


def test_the_turn_reads_the_expected_lane_wider_than_the_settled_frame() -> None:
    # the aerial stills: half the field is wide at 400 m out, so 2.1 is wide at the turn, one off settled
    assert rs.row(2.1) == 2 and rs.turn_row(2.1, 0.2, None, None) == 3
    assert rs.row(1.55) == 2 and rs.turn_row(1.55, 0.2, None, None) == 1


def test_a_run_race_is_drawn_at_its_own_gaps_from_the_sectional_times() -> None:
    secs = {1: [23.80, 22.80, 23.50], 2: [24.10, 22.60, 23.60], 3: [24.50]}
    at400 = rs.gaps(secs, 0, 400)
    assert at400[1] == 0.0 and at400[2] == pytest.approx(0.3 * 400 / 23.8 / rs.LENGTH_M, abs=0.01)
    at800 = rs.gaps(secs, 1, 800)
    assert 3 not in at800 and at800[2] == pytest.approx(0.1 * 800 / 46.6 / rs.LENGTH_M, abs=0.01)
    assert rs.gaps({}, 0, 400) == {}


def _template(band: str, last: float, field: int = 12) -> dict:
    # gaps behind the leader by rank at three marks; the field `last` lengths long at each
    gaps = [round(last * i / (field - 1), 2) for i in range(field)]
    return {"id": band, "band": band, "gaps": [gaps, gaps, gaps], "n": field}


def test_a_fast_pace_strings_the_field_out_and_a_thin_pace_borrows_the_course() -> None:
    tps = [_template("Very Fast", 10.0)] * 20 + [_template("Slow", 6.0)] * 20 + [_template("Neutral", 8.0)] * 3
    cv = rs.curves(tps, 1200)
    settle = cv["lengths"]["settle"]
    assert settle["Fast"][0] == 0 and settle["Fast"][-1] == 10.0 and settle["Slow"][-1] == 6.0
    assert all(b >= a for a, b in zip(settle["Fast"], settle["Fast"][1:]))
    # three even-run races are too few to stand alone: the course's races of every pace stand in
    assert cv["races"]["Even"] == 3 and settle["Even"][-1] == 8.0
    assert rs.lengths_at(settle["Fast"], 0.5) == 5.0 and rs.lengths_at(settle["Fast"], 1.7) == 10.0
    assert rs.curves([], 1200) is None


def test_the_map_draws_each_runner_where_it_settles_and_where_it_ran(db) -> None:  # noqa: F811
    conn = get_conn(db)
    try:
        with transaction(conn):
            tables = {"templates": {"HV_Turf_1200": [_template("Fast", 9.0)] * 20 + [_template("Slow", 7.0)] * 20}}
            conn.execute("INSERT INTO sim_tables (as_of, version, trained_through, tables_gz, created_at) "
                         "VALUES ('2026-12-01', 'simtables-t', '2026-11-30', ?, 't')",
                         (gzip.compress(json.dumps(tables).encode()),))
            for no, lane in ((1, 1.2), (2, 2.6), (4, 1.9), (5, 2.2)):
                conn.execute("UPDATE runner_shape SET exp_lane = ? WHERE race_date = ? AND horse_no = ?",
                             (lane, DATE, no))
            # the race has been run: its calls, and one lane HKJC's comment stated
            for no, calls in ((1, "2 1 1"), (2, "1 2 2"), (3, "3 3 3"), (4, "5 4 4"), (5, "4 5 5")):
                conn.execute("UPDATE runners SET running_positions = ?, place = ? WHERE race_date = ? AND horse_no = ?",
                             (calls, calls[-1], DATE, no))
            # two of them timed: PRESSER leads at 400 m by 0.2 s, LEADER is in front 400 m out by 0.1 s
            for no, secs in ((1, "24.00; 22.60; 23.50"), (2, "23.80; 22.90; 23.60")):
                conn.execute("UPDATE runners SET section_times = ? WHERE race_date = ? AND horse_no = ?", (secs, DATE, no))
            conn.execute("INSERT INTO runner_trip (race_date, race_no, horse_no, has_comment, lane_settle, lane_turn, "
                         "phases_json, derive_version) VALUES (?, 1, 2, 1, 3, 3, '{}', 't')", (DATE,))
            # the newest simulation sends CLOSER round and leaves DEBUTANT undecided
            conn.execute("INSERT INTO race_sim (race_date, race_no, fingerprint, simulated_at, engine_version, tables_as_of, "
                         "tables_version, v2_version, shape_version, settings_json, inputs_gz, result_gz, cpu_seconds) "
                         "VALUES (?, 1, 'f', '2026-12-08T00:00', 'e', '2026-12-01', 'simtables-t', 'v', 's', '{}', x'00', x'00', 1)",
                         (DATE,))
            for no, rnd, thr in ((1, 0.6, 0.0), (4, 0.5, 0.2), (5, 0.35, 0.4)):
                conn.execute("INSERT INTO runner_sim (race_date, race_no, fingerprint, horse_no, round_share, through_share) "
                             "VALUES (?, 1, 'f', ?, ?, ?)", (DATE, no, rnd, thr))
            # HKJC's aerial still at 800 m out -- 400 m from the start of a 1200, the settled mark
            conn.execute("INSERT INTO aerial_position (race_date, race_no, horse_no, panel, to_finish_m, disc, lane, "
                         "lateral_px, by_number, cost, derive_version) VALUES (?, 1, 3, 1, 800, 3, 3, 98.0, 1, 0.0, 't')",
                         (DATE,))
        view = pace_view_q.race_view(DATE, 1, conn=conn)
    finally:
        conn.close()
    s = view["shape"]
    assert s["key"] == "HV_Turf_1200" and [f["name"] for f in s["frames"]] == ["settle", "turn"]
    assert s["frames"][0]["label"] == "800 m from home" and s["lengths"]["settle"]["Fast"][-1] == 9.0
    by = {r["horse_name"]: r["shape"] for r in view["runners"]}
    # the pace map's own order, as a share of the way back; the lane rounded to a row
    assert by["LEADER"]["share"] == 0.0 and by["DEBUTANT"]["share"] == 1.0
    assert by["LEADER"]["row"] == 1 and by["PRESSER"]["row"] == 3
    # MIDDLE has no shape score: placed by its habit, no lane claimed for it
    assert by["MIDDLE"]["row"] is None and by["MIDDLE"]["share"] == 0.5
    # as run: the official call at each mark, HKJC's lane where stated and nothing where not
    assert by["PRESSER"]["run"]["settle"] == {"share": 0.0, "lengths": 0.0, "row": 3, "lane_from": "comment"}
    assert by["LEADER"]["run"]["turn"] == {"share": 0.0, "lengths": 0.0, "row": None, "lane_from": None}
    # the race's own gaps from the sectional times: 0.2 s at 400/23.8 m/s is 1.4 L; untimed, none
    assert by["LEADER"]["run"]["settle"]["lengths"] == 1.4 and by["PRESSER"]["run"]["turn"]["lengths"] == 0.72
    assert by["CLOSER"]["run"]["settle"]["lengths"] is None
    # at the turn the back half goes as the simulation sends it; the front keeps its lane
    assert by["CLOSER"]["row"] == 2 and by["CLOSER"]["turn_row"] == 3
    assert by["DEBUTANT"]["turn_row"] == 3 and by["LEADER"]["turn_row"] == 1   # 2.2 reads wide at the turn
    assert by["CLOSER"]["way"] == {"round": 0.5, "through": 0.2}
    # the aerial lane where a still covers the mark, before any comment
    assert by["MIDDLE"]["run"]["settle"]["row"] == 3 and by["MIDDLE"]["run"]["settle"]["lane_from"] == "aerial"


def test_a_course_the_simulation_has_no_tables_for_falls_back_to_the_thirds(db) -> None:  # noqa: F811
    conn = get_conn(db)
    try:
        view = pace_view_q.race_view(DATE, 1, conn=conn)
    finally:
        conn.close()
    assert view["shape"] is None and all(r["shape"] is None for r in view["runners"])
    assert {r["third"] for r in view["runners"]} == {"front", "mid", "back"}


@pytest.mark.parametrize("share", [0.0, 0.25, 1.0])
def test_lengths_are_read_between_the_grid_points(share: float) -> None:
    curve = [round(10 * i / (rs.GRID - 1), 2) for i in range(rs.GRID)]
    assert rs.lengths_at(curve, share) == pytest.approx(10 * share)
