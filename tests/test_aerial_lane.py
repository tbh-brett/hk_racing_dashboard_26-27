"""The lane models learned from HKJC's aerial stills: model/aerial_lane (the settled lane, then the
measured moves from it to the home turn), the fit in jobs/scrape_aerial, the scoring in
jobs/score_lanes and their use in the Form Guide's race shape (query/pace_view)."""
from __future__ import annotations

import gzip
import json

import numpy as np
import pandas as pd
import pytest

from hkrd.jobs import score_lanes, scrape_aerial
from hkrd.model import aerial_lane
from hkrd.model import race_shape as rs
from hkrd.query import pace_view as pace_view_q
from hkrd.store import aerial as store
from hkrd.store.connect import get_conn, transaction

from tests.test_pace_view import DATE, db  # noqa: F401  (the pace map's card, reused)


def _season(meetings: int = 10, races: int = 6, field: int = 12, seed: int = 1) -> pd.DataFrame:
    """Runners whose settled lane follows their draw more than the comment-trained lane says, and
    whose turn lane sticks to the settled one -- a rail settler at the back mostly stays inside."""
    rng = np.random.default_rng(seed)
    rows = []
    for m in range(meetings):
        for r in range(1, races + 1):
            for h in range(1, field + 1):
                rows.append(dict(race_date=f"2026-10-{m + 1:02d}", race_no=r, horse_no=h, draw=h, venue="ST",
                                 surface="Turf", distance=1200, pred_early=rng.random(), p_lead=rng.random() / 5,
                                 exp_lane=1 + 1.5 * rng.random(), p_nocover=rng.random() / 3))
    d = aerial_lane.features(pd.DataFrame(rows))
    d["lane_800"] = np.clip(np.round(1 + 3 * d.ndraw + rng.normal(0, 0.5, len(d))), 1, 6)
    d["pos800"] = np.clip(d.settle_rank_share + rng.normal(0, 0.1, len(d)), 0, 1)
    wider = (rng.random(len(d)) < np.where(d.lane_800 == 1, 0.15, 0.6)).astype(float)
    d["lane_400"] = np.clip(d.lane_800 + wider * (1 + d.pos800), 1, 7).round()
    return d


def test_the_settled_lane_is_learned_and_beats_the_comment_trained_one() -> None:
    rec = aerial_lane.walk_forward(_season())
    assert rec["meetings"] == 3
    assert rec["settle"]["right_lane"] > rec["settle"]["right_lane_comment_model"] + 0.1
    assert abs(sum(rec["turn"]["drawn_mix"]) - 1) < 1e-6 and abs(sum(rec["settle"]["actual_mix"]) - 1) < 1e-6


def test_the_turn_follows_from_where_the_horse_settled() -> None:
    d = _season()
    move = aerial_lane.fit_move(d)
    back = d.iloc[[0]].assign(settle_rank_share=0.9)
    rail = aerial_lane.turn_probs(move, back, np.array([1]))[0]
    wide = aerial_lane.turn_probs(move, back, np.array([4]))[0]
    # a back-marker that settled on the rail most likely stays inside; one settled four wide does not
    assert rail[:2].sum() > 0.6 and rail.argmax() <= 1
    assert wide[:2].sum() < 0.2
    lane, p = aerial_lane.most_likely(np.vstack([rail, wide]))
    assert lane[0] <= 2 and lane[1] >= 4 and np.all((p > 0) & (p <= 1))


def test_a_lane_is_drawn_in_one_of_five_rows() -> None:
    assert [rs.row(x) for x in (0.6, 1.4, 2.6, 4.4, 8.0)] == [1, 1, 3, 4, 5] and rs.row(None) is None


def test_too_few_meetings_fit_nothing_and_say_so(db) -> None:  # noqa: F811
    conn = get_conn(db)
    try:
        rep = scrape_aerial.Report()
        scrape_aerial.fit_lanes(conn, rep)
        assert rep.lanes == ["no scored runner has an aerial lane yet"] and store.latest_lane_models(conn) == {}
    finally:
        conn.close()


def _models(d: pd.DataFrame) -> dict:
    return {"settle": {"model_text": aerial_lane.fit_settle(d).model_to_string(), "record": {"right_lane": 0.47}},
            "turn": {"model_text": aerial_lane.fit_move(d).model_to_string(), "record": {"right_lane": 0.40}}}


def test_the_race_shape_draws_the_learned_lanes_and_falls_back_without_them(db) -> None:  # noqa: F811
    from tests.test_race_shape import _template
    conn = get_conn(db)
    try:
        with transaction(conn):
            tables = {"templates": {"HV_Turf_1200": [_template("Fast", 9.0)] * 20 + [_template("Slow", 7.0)] * 20}}
            conn.execute("INSERT INTO sim_tables (as_of, version, trained_through, tables_gz, created_at) "
                         "VALUES ('2026-12-01', 'simtables-t', '2026-11-30', ?, 't')", (gzip.compress(json.dumps(tables).encode()),))
            for no, lane in ((1, 1.1), (2, 1.2), (4, 1.3), (5, 1.4)):
                conn.execute("UPDATE runner_shape SET exp_lane = ?, p_nocover = 0.1 WHERE race_date = ? AND horse_no = ?",
                             (lane, DATE, no))
        before = {r["horse_name"]: r["shape"] for r in pace_view_q.race_view(DATE, 1, conn=conn)["runners"]}
        models = _models(_season())
        with transaction(conn):
            store.save_lane_models(conn, fitted_at="2026-12-08T00:00:00+00:00", through="2026-12-06",
                                   version=aerial_lane.VERSION, models=models)
        # stored by the scoring job: the page reads them and never loads LightGBM
        assert score_lanes.score(conn, DATE).startswith(f"{DATE}: lanes for 4 runners")
        assert score_lanes.score(conn, DATE) is None          # nothing changed: not scored again
        view = pace_view_q.race_view(DATE, 1, conn=conn)
        with transaction(conn):                              # a refit reaches the card at the next scoring
            store.save_lane_models(conn, fitted_at="2026-12-09T00:00:00+00:00", through="2026-12-06",
                                   version=aerial_lane.VERSION, models=models)
        assert score_lanes.score(conn, DATE) is not None
    finally:
        conn.close()
    after = {r["horse_name"]: r["shape"] for r in view["runners"]}
    assert before["LEADER"]["lanes"] is None and before["LEADER"]["row"] == 1
    for name in ("LEADER", "PRESSER", "CLOSER", "DEBUTANT"):
        s = after[name]
        assert s["row"] == rs.row(s["lanes"]["settle"]) and s["turn_row"] == rs.row(s["lanes"]["turn"])
        assert len(s["lanes"]["settle_probs"]) == 5 and abs(sum(s["lanes"]["turn_probs"]) - 1) < 0.01
    # the widest draw settles wider than the innermost
    assert after["DEBUTANT"]["row"] >= after["LEADER"]["row"]
    assert after["MIDDLE"]["lanes"] is None and after["MIDDLE"]["row"] is None
    assert view["shape"]["lane_model"]["version"] == aerial_lane.VERSION


@pytest.mark.parametrize("frame", ["settle", "turn"])
def test_a_stored_fit_is_read_back_whole(db, frame) -> None:  # noqa: F811
    text = _models(_season())[frame]["model_text"]
    conn = get_conn(db)
    try:
        with transaction(conn):
            store.save_lane_models(conn, fitted_at="2026-12-08T00:00:00+00:00", through="2026-12-06",
                                   version=aerial_lane.VERSION, models={frame: {"model_text": text, "record": {"x": 1}}})
        got = store.latest_lane_models(conn)[frame]
    finally:
        conn.close()
    assert got["record"] == {"x": 1} and got["version"] == aerial_lane.VERSION and got["model_text"] == text


def test_a_fit_of_another_version_is_not_scored_from_and_says_so(db) -> None:  # noqa: F811
    conn = get_conn(db)
    try:
        with transaction(conn):
            store.save_lane_models(conn, fitted_at="2026-12-08T00:00:00+00:00", through="2026-12-06",
                                   version="aerial-lane-1.0", models=_models(_season()))
        line = score_lanes.score(conn, DATE)
        assert "aerial-lane-1.0" in line and aerial_lane.VERSION in line
        assert store.lanes(conn, DATE, 1) == {}
    finally:
        conn.close()
