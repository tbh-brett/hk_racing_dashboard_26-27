"""The Form Guide's pace map: derive/pace_profile, model/pace_view, jobs/fit_pace_view,
query/pace_view and /api/pacemap.

The map shows three different claims and these tests keep them apart: where a runner should
settle (the shape model, else its habit), how likely each pace is (the projection, weak and said
to be), and what each third of the field has done under each pace (measured after the fact).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from hkrd.derive import pace_profile
from hkrd.model import pace_view as pv
from hkrd.query import pace_view as pace_view_q
from hkrd.store import pace_view as store
from hkrd.store import upsert
from hkrd.store.connect import get_conn, init_db, transaction

DATE = "2026-12-09"


# ── the profile ──────────────────────────────────────────────────────────────────────────────
def test_a_profile_reads_how_a_horse_begins_and_finishes() -> None:
    runs = [  # newest first
        {"first_call": 1, "field": 12, "early_dev": -0.6, "late_dev": 0.3},
        {"first_call": 2, "field": 12, "early_dev": -0.4, "late_dev": 0.4},
        {"first_call": 4, "field": 9, "early_dev": -0.2, "late_dev": None},   # pulled up: no finish
        {"first_call": 10, "field": 14, "early_dev": 0.3, "late_dev": -0.2},
    ]
    p = pace_profile.profile(runs)
    assert p["early_share"] == pytest.approx(np.mean([0 / 11, 1 / 11, 3 / 8]), abs=1e-4)  # last three
    assert p["front_rate"] == 0.5 and p["lead_rate"] == 0.25
    assert p["esz"] == pytest.approx(np.mean([-0.6, -0.4, -0.2, 0.3]), abs=1e-4)
    assert p["late"] == pytest.approx(np.mean([0.3, 0.4, -0.2]), abs=1e-4)
    assert p["finish"] == "holds" and p["runs"] == 4


def test_a_horse_with_no_record_has_no_profile_rather_than_an_invented_one() -> None:
    p = pace_profile.profile([])
    assert {k: p[k] for k in ("early_share", "front_rate", "esz", "late", "finish")} == dict.fromkeys(
        ("early_share", "front_rate", "esz", "late", "finish"))
    assert [pace_profile.finishing_habit(x) for x in (-0.3, 0.0, 0.4, None)] == [
        "quickens", "holds", "fades", None]


# ── the model's pure parts ───────────────────────────────────────────────────────────────────
def test_the_three_paces_are_the_five_bands_joined() -> None:
    assert [pv.scenario_of(b) for b in ("Very Fast", "Fast", "Neutral", "Slow", "Very Slow", None)] == [
        "Fast", "Fast", "Even", "Slow", "Slow", None]
    assert [pv.third_of(x) for x in (0.0, 0.33, 0.5, 0.67, 1.0, None)] == [
        "front", "front", "mid", "back", "back", None]


def test_a_runner_with_no_profile_counts_in_the_field_and_nowhere_else() -> None:
    profiles = [{"early_share": 0.05, "front_rate": 0.8, "lead_rate": 0.6, "esz": -0.5},
                {"early_share": 0.10, "front_rate": 0.6, "lead_rate": 0.2, "esz": -0.3},
                {"early_share": 0.70, "front_rate": 0.0, "lead_rate": 0.0, "esz": 0.4},
                None]
    f = pv.race_features(profiles, {"distance": 1200, "going": "GY", "venue": "HV", "surface": "Turf"})
    assert f["field"] == 4 and f["n_unknown"] == 1
    assert f["n_leaders"] == 2 and f["n_front"] == 2
    assert f["esz_1"] == -0.5 and f["early_1"] == 0.05 and f["early_3"] == 0.7
    assert f["wet"] == 1.0 and f["hv"] == 1.0 and f["awt"] == 0.0


def _projection(beta0: float = 0.0, slope: float = 0.0) -> dict:
    """A projection whose reading is beta0 + slope x n_leaders, missing by a flat spread."""
    beta = [beta0] + [slope if c == "n_leaders" else 0.0 for c in pv.FEATURES]
    return {"features": pv.FEATURES, "beta": beta, "medians": dict.fromkeys(pv.FEATURES, 0.0),
            "shift": 0.0, "misses": list(np.linspace(-0.5, 0.5, 101)),
            "cut_fast": pv.CUT_FAST, "cut_slow": pv.CUT_SLOW}


def test_the_odds_of_each_pace_add_to_one_and_move_with_the_field() -> None:
    quiet = pv.scenario_odds(_projection(slope=-0.1), {"n_leaders": 0.0})
    busy = pv.scenario_odds(_projection(slope=-0.1), {"n_leaders": 4.0})
    for o in (quiet, busy):
        assert o["Fast"] + o["Even"] + o["Slow"] == pytest.approx(1.0, abs=1e-6)
    assert busy["Fast"] > quiet["Fast"] and busy["Slow"] < quiet["Slow"]
    # A missing input reads the archive's median, not zero and not an error.
    assert pv.scenario_odds(_projection(slope=-0.1), {"n_leaders": float("nan")}) == quiet


def test_a_cell_is_wins_over_what_the_price_expected() -> None:
    runs = pd.DataFrame({"third": ["front"] * 4, "finish": ["fades"] * 4, "scenario": ["Slow"] * 4,
                         "won": [1, 1, 0, 0], "top3": [1, 1, 1, 0],
                         "p_win": [0.25] * 4, "p_place": [0.5] * 4, "season": [2020, 2021, 2024, 2025]})
    got = {(c["third"], c["finish"]): c for c in pv.cells(runs)}
    cell = got[("front", None)]
    assert cell["n"] == 4 and cell["win"]["ae"] == 2.0 and cell["place"]["ae"] == 1.5
    assert got[("front", "fades")]["n"] == 4


def test_the_projection_finds_which_way_a_field_pushes_the_pace() -> None:
    rng = np.random.default_rng(7)
    n = 3000
    races = pd.DataFrame({c: rng.normal(size=n) for c in pv.FEATURES})
    races["season"] = rng.integers(2019, 2026, size=n)
    races["tempo"] = 0.05 - 0.15 * races.n_leaders + rng.normal(scale=0.2, size=n)
    proj = pv.fit_projection(races)
    # each season back counts half, so the sample is smaller than it looks
    assert proj["beta"][1 + pv.FEATURES.index("n_leaders")] == pytest.approx(-0.15, abs=0.03)
    assert len(proj["misses"]) == 101


# ── the query and the route ──────────────────────────────────────────────────────────────────
def _record() -> dict:
    cells = []
    for t, place in (("front", 1.09), ("mid", 0.99), ("back", 0.91)):
        for s in pv.SCENARIOS:
            ae = place if s == "Slow" else 1.0
            cells.append({"third": t, "scenario": s, "finish": None, "n": 5000, "won": 500, "placed": 1500,
                          "win": {"ae": ae, "lo": ae - 0.1, "hi": ae + 0.1},
                          "place": {"ae": ae, "lo": ae - 0.05, "hi": ae + 0.05},
                          "halves": [ae, ae], "halves_place": [ae, ae]})
    strong = {"races": 600, "came_true": 0.49}
    return {"version": pv.VERSION, "cells": cells, "projection": _projection(),
            "projection_record": {"races": 4400, "from_season": 2021, "called_right": 0.42, "chance": 0.34,
                                  **{s: {"said": 0.33, "was": 0.33, "strong": strong, "fifths": []}
                                     for s in pv.SCENARIOS}},
            "runs": 70000, "races": 6000}


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "p.db"
    conn = get_conn(path)
    init_db(conn)
    with transaction(conn):
        # Each horse's history: three earlier races where it sat where its name says.
        history = {"LEADER": 1, "PRESSER": 3, "MIDDLE": 6, "CLOSER": 10}
        for i, d in enumerate(("2026-11-01", "2026-11-08", "2026-11-15")):
            upsert.upsert_races(conn, [{"race_date": d, "race_no": 1, "venue": "HV", "surface": "Turf",
                                        "course": "A", "distance": 1200, "race_class": "4"}])
            upsert.upsert_runners(conn, [{"race_date": d, "race_no": 1, "horse_no": n, "horse_name": name,
                                          "place": str(n), "finish_time": "1:10.00", "win_odds": "5.0",
                                          "running_positions": f"{pos} {pos} {pos}"}
                                         for n, (name, pos) in enumerate(history.items(), start=1)]
                                 + [{"race_date": d, "race_no": 1, "horse_no": n, "horse_name": f"FILL{n}",
                                     "place": str(n), "finish_time": "1:11.00", "win_odds": "20.0",
                                     "running_positions": f"{n} {n} {n}"} for n in range(5, 13)])
        upsert.upsert_races(conn, [{"race_date": DATE, "race_no": 1, "venue": "HV", "surface": "Turf",
                                    "course": "A", "distance": 1200, "race_class": "4"}])
        upsert.upsert_runners(conn, [{"race_date": DATE, "race_no": 1, "horse_no": n, "horse_name": name,
                                      "draw": n} for n, name in enumerate(
                                          ["LEADER", "PRESSER", "MIDDLE", "CLOSER", "DEBUTANT"], start=1)])
        # The shape model scored three of them and a debutant; MIDDLE falls back to its habit.
        for no, early, lead in ((1, 0.05, 0.6), (2, 0.20, 0.2), (4, 0.80, 0.0), (5, 0.95, 0.0)):
            conn.execute("INSERT INTO runner_shape (race_date, race_no, horse_no, pred_early, p_lead, "
                         "model_version, inputs_key, scored_at) VALUES (?, 1, ?, ?, ?, 'shape-t', 'k', 't')",
                         (DATE, no, early, lead))
        store.save_record(conn, fitted_at="2026-12-08T00:00:00+00:00", through="2026-12-06", record=_record())
    conn.close()
    return path


def test_the_map_places_each_runner_and_reads_its_third_under_each_pace(db) -> None:
    conn = get_conn(db)
    try:
        view = pace_view_q.race_view(DATE, 1, conn=conn)
    finally:
        conn.close()
    by = {r["horse_name"]: r for r in view["runners"]}
    assert [by[n]["settle_rank"] for n in ("LEADER", "PRESSER", "MIDDLE", "CLOSER", "DEBUTANT")] == [1, 2, 3, 4, 5]
    assert by["LEADER"]["source"] == "shape" and by["MIDDLE"]["source"] == "habit"
    # placed by the shape model, but no running habit, so no figures read onto it
    assert view["unplaced"] == [] and by["DEBUTANT"]["source"] == "shape" and by["DEBUTANT"]["fit"] is None
    assert by["LEADER"]["third"] == "front" and by["CLOSER"]["third"] == "back"
    assert by["LEADER"]["fit"]["Slow"]["place"] == 1.09 and by["CLOSER"]["fit"]["Slow"]["place"] == 0.91
    # weighted by the field's own odds, a 9% swing in one pace of three is diluted
    assert 1.0 < by["LEADER"]["fit"]["projected"]["place"] < 1.09
    assert sum(view["odds"][s] for s in pv.SCENARIOS) == pytest.approx(1.0, abs=1e-6)
    assert view["measured"] is None and view["record"]["called_right"] == 0.42
    assert by["LEADER"]["profile"]["early_share"] == 0.0


def test_the_endpoint_answers_and_names_a_missing_race(db, monkeypatch) -> None:
    monkeypatch.setenv("HKRD_DB", str(db))
    from fastapi.testclient import TestClient
    from hkrd.api.app import app
    client = TestClient(app)
    got = client.get(f"/api/pacemap/{DATE}/1")
    assert got.status_code == 200, got.text
    assert len(got.json()["runners"]) == 5
    missing = client.get(f"/api/pacemap/{DATE}/9")
    assert missing.status_code == 404 and "no race 9" in missing.json()["detail"]
