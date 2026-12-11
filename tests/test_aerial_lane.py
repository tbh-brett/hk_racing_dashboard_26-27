"""The lane models learned from HKJC's aerial stills: model/aerial_lane, the fit in
jobs/scrape_aerial and their use in the Form Guide's race shape (query/pace_view)."""
from __future__ import annotations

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
    """Runners whose aerial lane follows their draw and the comment-trained lane, with noise."""
    rng = np.random.default_rng(seed)
    rows = []
    for m in range(meetings):
        for r in range(1, races + 1):
            for h in range(1, field + 1):
                exp = 1 + 2 * rng.random()
                rows.append(dict(race_date=f"2026-10-{m + 1:02d}", race_no=r, horse_no=h, draw=h, venue="ST",
                                 surface="Turf", distance=1200, pred_early=rng.random(), p_lead=rng.random() / 5,
                                 exp_lane=exp, p_nocover=rng.random() / 3))
    d = aerial_lane.features(pd.DataFrame(rows))
    # wide draws sit wider than the comment-trained lane says: the bias the stills correct
    d["lane_400"] = np.clip(np.round(d.exp_lane + 2.5 * d.ndraw + rng.normal(0, 0.4, len(d))), 1, 9)
    d["lane_800"] = np.clip(np.round(d.exp_lane + 1.5 * d.ndraw + rng.normal(0, 0.4, len(d))), 1, 9)
    return d


def test_the_model_learns_what_the_comment_trained_lane_misses() -> None:
    d = _season()
    rec = aerial_lane.walk_forward(d, "lane_400")
    assert rec["meetings"] == 3 and rec["lanes_off"] < rec["lanes_off_comment_model"] - 0.5
    m = aerial_lane.fit(d, "lane_400")
    inner, outer = d.iloc[[0]].copy(), d.iloc[[0]].copy()
    inner["ndraw"], outer["ndraw"] = 0.0, 1.0
    assert aerial_lane.predict(m, outer)[0] > aerial_lane.predict(m, inner)[0] + 1.5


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


def test_the_race_shape_draws_the_learned_lanes_and_falls_back_without_them(db) -> None:  # noqa: F811
    import gzip
    import json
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
        d = _season()
        models = {f: {"model_text": aerial_lane.fit(d, t).model_to_string(), "record": {"lanes_off": 0.8}}
                  for f, t in (("settle", "lane_800"), ("turn", "lane_400"))}
        with transaction(conn):
            store.save_lane_models(conn, fitted_at="2026-12-08T00:00:00+00:00", through="2026-12-06",
                                   version=aerial_lane.VERSION, models=models)
        # stored by the scoring job: the page reads them and never loads LightGBM
        assert score_lanes.score(conn, DATE).startswith(f"{DATE}: lanes for 4 runners")
        assert score_lanes.score(conn, DATE) is None          # nothing changed: not scored again
        view = pace_view_q.race_view(DATE, 1, conn=conn)
        # a refit reaches the card at the next scoring
        with transaction(conn):
            store.save_lane_models(conn, fitted_at="2026-12-09T00:00:00+00:00", through="2026-12-06",
                                   version=aerial_lane.VERSION, models=models)
        assert score_lanes.score(conn, DATE) is not None
    finally:
        conn.close()
    after = {r["horse_name"]: r["shape"] for r in view["runners"]}
    # without a model: the comment-trained lane rounded, and no learned lanes
    assert before["LEADER"]["lanes"] is None and before["LEADER"]["row"] == 1
    # with one: every scored runner has both lanes and is drawn where they put it
    for name in ("LEADER", "PRESSER", "CLOSER", "DEBUTANT"):
        s = after[name]
        assert s["lanes"]["settle"] is not None and s["lanes"]["turn"] is not None
        assert s["row"] == rs.row(s["lanes"]["settle"]) and s["turn_row"] == rs.row(s["lanes"]["turn"])
    # the widest draw sits wider than the innermost at the turn, as the stills taught it
    assert after["DEBUTANT"]["lanes"]["turn"] > after["LEADER"]["lanes"]["turn"]
    # MIDDLE has no shape score: no lane is claimed for it
    assert after["MIDDLE"]["lanes"] is None and after["MIDDLE"]["row"] is None
    assert view["shape"]["lane_model"]["version"] == aerial_lane.VERSION


@pytest.mark.parametrize("frame", ["settle", "turn"])
def test_a_stored_fit_is_read_back_whole(db, frame) -> None:  # noqa: F811
    d = _season()
    text = aerial_lane.fit(d, "lane_400").model_to_string()
    conn = get_conn(db)
    try:
        with transaction(conn):
            store.save_lane_models(conn, fitted_at="2026-12-08T00:00:00+00:00", through="2026-12-06",
                                   version=aerial_lane.VERSION, models={frame: {"model_text": text, "record": {"x": 1}}})
        got = store.latest_lane_models(conn)[frame]
    finally:
        conn.close()
    assert got["record"] == {"x": 1} and got["version"] == aerial_lane.VERSION
    assert np.allclose(aerial_lane.predict(aerial_lane.booster(got["model_text"]), d.head(5)),
                       aerial_lane.predict(aerial_lane.booster(text), d.head(5)))
