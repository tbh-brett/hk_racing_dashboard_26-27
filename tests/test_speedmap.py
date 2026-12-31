"""query/speedmap — the gate ladder as the page receives it.

The contract this pins is mostly about absence. A speed map is read as a
complete picture of a race, so a runner the model will not place has to arrive
NAMED, with the reason, rather than dropped or defaulted. Dropping it makes a
14-runner field look like an 11-runner one; defaulting it draws a bar that says
"breaks at field average" about a horse with no runs at all.

And on there being ONE answer (31 Dec 2026): where a runner settles and whether
it leads are the pace model's, whatever the old formula left in the table.
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from hkrd.query import speedmap as sm
from hkrd.store.connect import get_conn, init_db, transaction

DATE = "2026-09-06"


# The pace model's answer for FULL: it has #3 in front, and the old formula has #1.
PACE = {1: (0.30, 0.2519), 2: (0.45, 0.1046), 3: (0.10, 0.60), 4: (0.90, 0.0548), 5: (0.95, 0.01)}


def _db(tmp_path, rows, *, field_size=4, pace=PACE):
    """rows: (horse_no, draw, esz, esz_rank, the old settle, its band, style, n_prior).
    pace: the pace model's (expected position, chance to lead) by horse number."""
    path = tmp_path / "s.db"
    conn = get_conn(path)
    init_db(conn)
    with transaction(conn):
        conn.execute(
            "INSERT INTO races (race_date, race_no, venue, surface, going, distance)"
            " VALUES (?, 1, 'ST', 'Turf', 'G', 1200)", (DATE,))
        for (no, draw, esz, rank, settle, band, style, n_prior) in rows:
            conn.execute(
                "INSERT INTO runners (race_date, race_no, horse_no, horse_name,"
                " draw, jockey, trainer) VALUES (?, 1, ?, ?, ?, 'J Moreira', 'C Fownes')",
                (DATE, no, f"HORSE {no}", draw))
            conn.execute(
                "INSERT INTO runner_projection (race_date, race_no, horse_no, esz,"
                " esz_rank, ndraw, draw_score, settle, settle_band, style, n_prior,"
                " field_size, derive_version)"
                " VALUES (?, 1, ?, ?, ?, ?, 0.0, ?, ?, ?, ?, ?, 'settle-1.0')",
                (DATE, no, esz, rank,
                 None if draw is None else (draw - 1) / (field_size - 1),
                 settle, band, style, n_prior, field_size))
            if no in pace:
                conn.execute(
                    "INSERT INTO runner_shape (race_date, race_no, horse_no, pred_early, p_lead,"
                    " model_version, inputs_key, scored_at) VALUES (?, 1, ?, ?, ?, 'shape-t', 'k', 't')",
                    (DATE, no, *pace[no]))
    conn.close()
    return path


FULL = [(1, 1, -0.4, 0.0, 0.20, "LEAD", "Leader", 8),
        (2, 2, -0.1, 0.33, 0.35, "PACE", "On-Pace", 6),
        (3, 3, 0.1, 0.66, 0.50, "MID", "Midfield", 9),
        (4, 4, 0.4, 1.0, 0.72, "BACK", "Closer", 5)]


def _map(path, race_no=1):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        return sm.speed_map(DATE, race_no, conn=conn)
    finally:
        conn.close()


# ── the ladder ───────────────────────────────────────────────────────────────

def test_the_ladder_is_ordered_by_gate(tmp_path):
    """The gate is the one thing on the page that is not a projection, so it is
    the axis everything else is read against."""
    path = _db(tmp_path, list(reversed(FULL)))
    out = _map(path)
    assert [r["draw"] for r in out["runners"]] == [1, 2, 3, 4]


def test_it_carries_the_bar_and_the_band_as_separate_readings(tmp_path):
    """A horse can be quick away and still settle midfield from a wide gate.
    Collapsing the two into one number is the thing the page is against."""
    out = _map(_db(tmp_path, FULL))
    first = out["runners"][0]
    assert first["esz_rank"] == 0.0          # quickest away
    assert (first["settle_rank"], first["third"]) == (2, "mid")
    assert first["style"] == "Leader"        # what it usually does, beside it


def test_the_pace_model_is_the_answer_and_the_old_formula_is_not(tmp_path):
    """The table still carries the formula's settle, and it has #1 in front."""
    out = _map(_db(tmp_path, FULL))
    assert {r["horse_no"]: r["settle_rank"] for r in out["runners"]} == {3: 1, 1: 2, 2: 3, 4: 4}
    assert {r["horse_no"]: r["lead_pct"] for r in out["runners"]} == {1: 25, 2: 10, 3: 60, 4: 5}
    assert out["likely"][0] == {"horse_no": 3, "horse_name": "HORSE 3", "pct": 60}
    assert out["clear"] == out["likely"][0]
    assert not [k for r in out["runners"] for k in r if "band" in k]


def test_the_likeliest_leader_settles_first(tmp_path):
    """The model fits the leader and the positions apart. #1 has the shorter expected
    position here and #3 the better chance: a page saying both would be two answers."""
    out = _map(_db(tmp_path, FULL, pace={**PACE, 1: (0.09, 0.38), 3: (0.10, 0.42)}))
    assert {r["horse_no"]: r["settle_rank"] for r in out["runners"]} == {3: 1, 1: 2, 2: 3, 4: 4}
    assert out["likely"][0]["horse_no"] == 3


def test_a_leader_is_clear_only_at_an_even_chance(tmp_path):
    out = _map(_db(tmp_path, FULL, pace={**PACE, 3: (0.10, 0.49)}))
    assert out["clear"] is None and out["likely"][0]["horse_no"] == 3


def test_a_horse_without_a_run_is_placed_where_the_formula_left_a_blank(tmp_path):
    rows = FULL + [(5, 5, None, None, None, None, None, 0)]
    out = _map(_db(tmp_path, rows, field_size=5))
    new = next(r for r in out["runners"] if r["horse_no"] == 5)
    assert new["settle_rank"] == 5 and new["reason"] is None
    assert new["esz_rank"] is None and new["away_reason"].startswith("fewer than")
    assert out["unprojected"] == []


def test_a_card_older_than_the_pace_model_is_not_given_the_formulas_answer(tmp_path):
    out = _map(_db(tmp_path, FULL, pace={}))
    assert out["scored"] is False and out["likely"] == [] and out["unprojected"] == []
    assert all(r["settle_rank"] is None and r["lead_pct"] is None for r in out["runners"])
    assert out["runners"][0]["esz_rank"] == 0.0              # its early speed is still there


def test_a_scratched_horse_leaves_the_order(tmp_path):
    path = _db(tmp_path, FULL)
    conn = get_conn(path)
    conn.execute("UPDATE runners SET place_code = 'WV' WHERE horse_no = 3")
    conn.close()
    out = _map(path)
    assert out["likely"][0]["horse_no"] == 1 and out["clear"] is None
    assert out["unprojected"] == [{"horse_no": 3, "horse_name": "HORSE 3", "draw": 3,
                                   "reason": "scratched"}]
    assert next(r for r in out["runners"] if r["horse_no"] == 1)["settle_rank"] == 1


def test_a_runner_with_no_gate_sorts_last_rather_than_first(tmp_path):
    """NULL sorts before every number in SQLite, so an ungated horse would head
    the ladder unless the ordering says otherwise."""
    rows = FULL + [(5, None, None, None, None, None, None, 3)]
    out = _map(_db(tmp_path, rows, field_size=5))
    assert [r["draw"] for r in out["runners"]] == [1, 2, 3, 4, None]


# ── what it will not hide ────────────────────────────────────────────────────

UNSCORED = {k: v for k, v in PACE.items() if k != 5}


def test_an_unscored_runner_is_returned_and_named(tmp_path):
    """Dropping it makes a five-runner field look like a four-runner one."""
    rows = FULL + [(5, 5, None, None, None, None, None, 1)]
    out = _map(_db(tmp_path, rows, field_size=5, pace=UNSCORED))
    assert len(out["runners"]) == 5 and out["projected"] == 4
    assert [(u["horse_name"], u["reason"]) for u in out["unprojected"]] == [
        ("HORSE 5", "not scored yet")]


def test_the_short_history_reason_quotes_the_threshold_that_caused_it(tmp_path):
    """The sentence and the NULL it explains are decided in two files. Written
    as a literal here it was a second opinion: with the model's minimum at
    three, a two-run horse gets no early speed from `jobs/project_card` and this
    would have blamed a missing sectional -- a scrape gap -- for a horse whose
    history is simply short. At the minimum itself it IS the sectional."""
    from hkrd.model import sarr
    for prior, reason in ((sarr.MIN_PRIOR - 1, f"fewer than {sarr.MIN_PRIOR} prior runs"),
                          (sarr.MIN_PRIOR, "no early-sectional history")):
        (tmp_path / str(prior)).mkdir()
        rows = FULL + [(5, 5, None, None, None, None, None, prior)]
        out = _map(_db(tmp_path / str(prior), rows, field_size=5))
        assert out["runners"][4]["away_reason"] == reason
        assert all(r["away_reason"] is None for r in out["runners"][:4])


def test_a_missing_gate_is_reported_as_the_reason_it_is(tmp_path):
    rows = FULL + [(5, None, None, None, None, None, None, 9)]
    out = _map(_db(tmp_path, rows, field_size=5, pace=UNSCORED))
    assert out["unprojected"][0]["reason"] == "no gate declared"


def test_it_never_substitutes_a_zero_for_a_missing_answer(tmp_path):
    """A zero settle would read as "leads", and a zero bar as "breaks at field
    average". Both are claims about a horse we know nothing about."""
    rows = FULL + [(5, 5, None, None, None, None, None, 0)]
    out = _map(_db(tmp_path, rows, field_size=5, pace=UNSCORED))
    absent = next(r for r in out["runners"] if r["horse_no"] == 5)
    assert absent["settle"] is None and absent["lead_pct"] is None
    assert absent["esz_rank"] is None and absent["third"] is None


# ── the meeting, and the precision statement ─────────────────────────────────

def test_the_meeting_view_returns_every_race(tmp_path):
    path = _db(tmp_path, FULL)
    conn = get_conn(path)
    with transaction(conn):
        conn.execute("INSERT INTO races (race_date, race_no, venue, surface,"
                     " going, distance) VALUES (?, 2, 'ST', 'Turf', 'G', 1400)", (DATE,))
        conn.execute("INSERT INTO runners (race_date, race_no, horse_no,"
                     " horse_name, draw) VALUES (?, 2, 1, 'OTHER', 1)", (DATE,))
        conn.execute("INSERT INTO runner_projection (race_date, race_no, horse_no,"
                     " esz_rank, ndraw, settle, settle_band, n_prior, field_size,"
                     " derive_version) VALUES (?, 2, 1, 0.0, 0.0, 0.3, 'PACE', 4, 1,"
                     " 'settle-1.0')", (DATE,))
    conn.close()
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        out = sm.meeting_speed_map(DATE, conn=conn)
    finally:
        conn.close()
    assert [r["race_no"] for r in out["races"]] == [1, 2]


def test_the_error_bar_travels_with_the_map(tmp_path):
    """A speed map that does not say how wrong it can be is lying, so the
    figure is the pace model's own nightly check and not one the page holds."""
    path = _db(tmp_path, FULL)
    conn = get_conn(path)
    assert sm.meeting_speed_map(DATE, conn=conn)["record"] is None     # before its first check
    for version, at, off in (("shape-t+1", "2026-12-26", 0.21), ("shape-t+2", "2026-12-29", 0.18),
                             ("shape-t+check-2026", "2026-12-30", 0.5)):
        conn.execute("INSERT INTO shape_models (version, kind, trained_through, params_json,"
                     " model_gz, record_json, created_at) VALUES (?, 'early', ?, '{}', x'00', ?, ?)",
                     (version, at, json.dumps({"races": 324, "mae_frac": off,
                                               "top_pick_led": {"model": 0.404}}), at))
    out = sm.meeting_speed_map(DATE, conn=conn)
    conn.close()
    assert out["record"] == {"off_share": 0.18, "races": 324, "first_choice_led": 0.404}
    assert out["pace_model"] == "shape-t"


@pytest.mark.parametrize("pace", [PACE, {**PACE, 1: (0.09, 0.38), 3: (0.10, 0.42)}])
def test_every_page_names_the_same_leader(tmp_path, pace):
    """The Speed Map, the Form Guide's pace map and the Desk read one table; the
    order and the chance each shows for a horse are the same."""
    from hkrd.query import lead, pace_view, suggest
    conn = get_conn(_db(tmp_path, FULL, pace=pace))
    try:
        ladder = {r["horse_no"]: r for r in sm.speed_map(DATE, 1, conn=conn)["runners"]}
        form = {r["horse_no"]: r for r in pace_view.race_view(DATE, 1, conn=conn)["runners"]}
        desk = suggest.form_reads(conn, DATE)["lead"]
        settle = lead.meeting(conn, DATE)[1]["settle"]
    finally:
        conn.close()
    for no, r in ladder.items():
        assert r["settle_rank"] == form[no]["settle_rank"] == settle[no]["rank"]
        assert r["third"] == form[no]["third"]
        # as each page prints it: 5.48% was 5% on one and, rounded twice, 6% on another
        shown = suggest._reads({"lead": desk, "win": {}, "place": {}, "rank": {}}, 1, no, {})
        assert r["lead_pct"] == round(100 * form[no]["p_lead"]) == round(shown["lead_pct"])


def test_a_date_with_no_projection_returns_no_races(tmp_path):
    conn = sqlite3.connect(_db(tmp_path, FULL))
    conn.row_factory = sqlite3.Row
    try:
        out = sm.meeting_speed_map("2026-01-01", conn=conn)
    finally:
        conn.close()
    assert out["races"] == []
