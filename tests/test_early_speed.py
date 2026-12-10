"""The runner's early speed (derive/features.EARLY_SPEED, recipe gbm-1.4).

Five inputs from the horse's own earlier runs, defined as the race-pace study
(10 Dec 2026, claude/tools/pace-lab/frame.py) built and measured them. The
study looped run by run; the build is vectorised, and must give its numbers.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from test_gbm import HORSES, NO_TRIALS, _archive, _scoring_db, _with_card

from hkrd.derive import features as F
from hkrd.jobs import score_gbm
from hkrd.model import gbm
from hkrd.query import gbm as gbm_q
from hkrd.store import gbm as store
from hkrd.store.connect import get_conn, transaction

KEY = ["race_date", "race_no", "horse_no"]


def _gappy(seed: int = 5) -> pd.DataFrame:
    """test_gbm's archive with holes, as the real one has: a fifth of the runs
    carry no early sectional and some no running positions."""
    arc = _archive(seed=seed, meetings=20)
    rng = np.random.default_rng(seed)
    arc.loc[rng.random(len(arc)) < 0.2, "early_dev"] = np.nan
    arc.loc[rng.random(len(arc)) < 0.15, "running_positions"] = None
    return arc


def _study(arc: pd.DataFrame) -> pd.DataFrame:
    """The study's loop: each horse's earlier runs newest first, those without
    the value passed over, then today's field."""
    r = arc.sort_values(["horse_name", "race_date", "race_no"]).reset_index(drop=True)
    dev = r["early_dev"].to_numpy(dtype=float)
    first = r["running_positions"].map(
        lambda s: float(s.split()[0]) if isinstance(s, str) else np.nan).to_numpy(dtype=float)
    out = {c: np.full(len(r), np.nan) for c in ("esz5", "front_rate", "lead_rate")}
    for idx in r.groupby("horse_name").indices.values():
        for i, row in enumerate(idx):
            before = idx[:i][::-1]
            ed = [v for v in dev[before] if not np.isnan(v)][:5]
            fc = [v for v in first[before] if not np.isnan(v)][:10]
            if ed:
                out["esz5"][row] = np.mean(ed)
            if fc:
                out["front_rate"][row] = np.mean([x <= 2 for x in fc])
                out["lead_rate"][row] = np.mean([x <= 1 for x in fc])
    r = r.assign(**out)
    race = r.groupby(["race_date", "race_no"])
    r["esz_rank_frac"] = race["esz5"].rank(method="average") / race["horse_no"].transform("size")
    r["esz_gap_to_best"] = r["esz5"] - race["esz5"].transform("min")
    return r[KEY + F.EARLY_SPEED].sort_values(KEY).reset_index(drop=True)


def test_they_come_last_and_speak_as_pace() -> None:
    """After the trial inputs, so every earlier column keeps its place (LightGBM
    samples columns by position), and in the page's pace & sectionals group."""
    assert F.FEATURES[-len(F.EARLY_SPEED):] == F.EARLY_SPEED
    assert gbm.INPUTS == F.FEATURES + F.CATEGORICAL
    assert set(F.EARLY_SPEED) <= set(F.GROUPS["pace & sectionals"])
    assert F.DERIVE_VERSION == "feat-1.2" and gbm.RECIPE == "gbm-1.4"


def test_each_input_is_the_studys_run_by_run() -> None:
    arc = _gappy()
    got = F.build(arc, trials=NO_TRIALS)[KEY + F.EARLY_SPEED]
    want = _study(arc)
    pd.testing.assert_frame_equal(got, want, check_exact=False, rtol=0, atol=1e-12)
    # the holes were there to pass over, and the first runs have nothing before them
    assert arc["early_dev"].isna().any() and arc["running_positions"].isna().any()
    assert got["esz5"].isna().any() and got["esz5"].notna().mean() > 0.8


def test_a_run_without_the_value_is_passed_over_not_counted() -> None:
    arc = _archive(meetings=14)
    mine = arc.index[arc["horse_name"] == HORSES[0]]          # oldest first
    assert len(mine) >= 9
    dev = [-0.6, np.nan, -0.2, 0.4, np.nan, 0.1, -0.3, 0.5, np.nan]
    pos = ["1 1 2", None, "2 3 3", "5 4 4", "1 1 1", "9 8 6", None, "2 2 1", "3 3 3"]
    arc.loc[mine[:9], "early_dev"] = dev
    arc.loc[mine[:9], "running_positions"] = pos
    out = F.build(arc, trials=NO_TRIALS)
    out = out[out["horse_name"] == HORSES[0]].reset_index(drop=True)
    assert out.loc[0, F.EARLY_SPEED].isna().all()             # a first start has none
    assert out.loc[2, "esz5"] == -0.6                          # run 2 had no sectional
    # before run 8: six runs with a sectional, the last five of them read
    assert np.isclose(out.loc[8, "esz5"], np.mean([-0.2, 0.4, 0.1, -0.3, 0.5]))
    # before run 8: six runs with a first call (1, 2, 5, 1, 9, 2); two led, four in the first two
    assert np.isclose(out.loc[8, "front_rate"], 4 / 6)
    assert np.isclose(out.loc[8, "lead_rate"], 2 / 6)


def test_todays_field_is_its_starters_and_the_quickest_away_is_the_mark() -> None:
    arc, date = _with_card(_archive())
    today = arc["race_date"] == date
    arc.loc[today & arc["horse_no"].eq(3), "place_code"] = "WV"          # scratched
    arc.loc[today & arc["horse_no"].eq(12), "horse_name"] = "NEWCOMER"  # no runs yet
    card = F.build(arc, card_dates=(date,), trials=NO_TRIALS)
    card = card[card["race_date"] == date].set_index("horse_no")
    assert 3 not in card.index and (card["field"] == 11).all()
    assert card.loc[12, F.EARLY_SPEED].isna().all()
    known = card.drop(index=12)
    assert known["esz5"].notna().all()
    best = known["esz5"].idxmin()
    assert known.loc[best, "esz_gap_to_best"] == 0 and known.loc[best, "esz_rank_frac"] == 1 / 11
    assert (known["esz_gap_to_best"] > 0).sum() == len(known) - 1
    # ranked among the ten that have a figure, counted over the eleven that start
    assert np.allclose(known["esz_rank_frac"], known["esz5"].rank() / 11)


def test_a_model_fitted_before_early_speed_scores_on_its_own_inputs(tmp_path) -> None:
    """Until a gbm-1.4 fit passes the gate the live model is an older recipe's,
    and the card is built with the new inputs: the old model reads its own."""
    db, date = _scoring_db(tmp_path / "s.db")
    conn = get_conn(db)
    frame = F.build(store.load_runs(conn), trials=store.load_trials(conn))
    hist = frame[~frame["is_card"]].reset_index(drop=True)
    saved = gbm.INPUTS
    try:
        gbm.INPUTS = [c for c in saved if c not in F.EARLY_SPEED]
        old = gbm.fit(hist, rounds=20)
    finally:
        gbm.INPUTS = saved
    assert not set(F.EARLY_SPEED) & set(old.feature_name())
    assert np.array_equal(gbm.predict(old, hist),
                          gbm.predict(old, hist.drop(columns=F.EARLY_SPEED)))
    with transaction(conn):
        conn.execute("UPDATE gbm_models SET model_text = ?, features_version = 'feat-1.1', "
                     "record_json = record_json || ' '", (old.model_to_string(),))
    conn.close()
    got = score_gbm.score(date, db)
    assert got.scored and not got.errors


def test_the_model_view_names_the_time_inputs_its_live_model_reads(tmp_path) -> None:
    db, _ = _scoring_db(tmp_path / "s.db")
    conn = get_conn(db)
    try:
        assert gbm_q.record(conn=conn)["time_inputs"] == F.TIME
        assert set(F.EARLY_SPEED) - {"front_rate", "lead_rate"} <= set(F.TIME)
        with transaction(conn):        # a fit from before gbm-1.4 is live
            conn.execute("UPDATE gbm_models SET features_version = 'feat-1.1', "
                         "record_json = record_json || ' '")
        older = gbm_q.record(conn=conn)["time_inputs"]
    finally:
        conn.close()
    assert older == [c for c in F.TIME if c not in F.EARLY_SPEED] and len(older) == 10
