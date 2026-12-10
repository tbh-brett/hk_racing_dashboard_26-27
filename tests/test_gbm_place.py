"""gbm-1.2: a place model beside the win model. The place chances Race Day shows come
from a model trained on placing itself, made to fit the field; a fit without one
goes on using Harville-Henery from its win chances."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from test_gbm import _archive, _scores, _scoring_db, _with_card

from hkrd.derive import features as F
from hkrd.derive.probability import ProbabilityError, place_from_win, scale_place
from hkrd.jobs import score_gbm
from hkrd.model import gbm
from hkrd.store import gbm as store
from hkrd.store.connect import get_conn, transaction
from hkrd.store.gbm import load_runs, load_trials

NO_TRIALS = pd.DataFrame(columns=["trial_date", "trial_no", "horse_name", "venue", "course",
                                  "distance", "finish_time", "running_positions", "comment_text"])


# ─── fitting the field ───────────────────────────────────────────────────────

def test_place_chances_add_to_the_places_paid_between_the_win_chance_and_one() -> None:
    rng = np.random.default_rng(4)
    for n in (5, 6, 7, 10, 14):
        for _ in range(40):
            win = rng.dirichlet(np.ones(n) * 0.6)
            raw = rng.uniform(0.01, 0.95, n)
            k = 3 if n >= 7 else 2
            q = scale_place(raw, win, places=k)
            assert abs(q.sum() - k) < 1e-9
            assert (q >= win - 1e-12).all() and (q <= 1).all()


def test_a_set_that_already_fits_comes_back_as_it_went() -> None:
    win = np.array([.4, .3, .2, .1])
    fits = np.array([.9, .6, .3, .2])                 # adds to 2, every one above its win
    assert np.allclose(scale_place(fits, win, places=2), fits)


def test_no_horse_is_likelier_to_win_than_to_place() -> None:
    win = np.array([.6, .1, .1, .1, .05, .05, .0])
    win[-1] = 1 - win[:-1].sum()
    raw = np.array([.3, .5, .5, .5, .5, .5, .2])      # the place model doubts the favourite
    q = scale_place(raw, win, places=3)
    assert q[0] == pytest.approx(.6) and abs(q.sum() - 3) < 1e-9


def test_a_field_no_bigger_than_the_places_all_place_and_lengths_must_agree() -> None:
    assert (scale_place([.2, .3], [.5, .5], places=2) == 1).all()
    with pytest.raises(ProbabilityError):
        scale_place([.2, .3, .4], [.5, .5], places=2)


# ─── what a place bet pays on ────────────────────────────────────────────────

def test_placed_is_three_places_or_two_in_a_field_of_six_or_fewer() -> None:
    arc, date = _with_card(_archive())
    first = arc[arc["race_date"] < date].iloc[0]
    one = (arc["race_date"] == first["race_date"]) & (arc["race_no"] == first["race_no"])
    arc = arc[~(one & (arc["horse_no"] > 6))].reset_index(drop=True)     # that race: six runners
    one = (arc["race_date"] == first["race_date"]) & (arc["race_no"] == first["race_no"])
    order = arc.loc[one, "place"].rank(method="first").astype(int)
    arc.loc[one, "place"] = order                                          # placings 1-6
    f = F.build(arc, card_dates=(date,), trials=NO_TRIALS)
    six = f[(f["race_date"] == first["race_date"]) & (f["race_no"] == first["race_no"])]
    assert len(six) == 6 and int(six["placed"].sum()) == 2 and int(six["top3"].sum()) == 3
    big = f[~f["is_card"] & (f["field"] >= 7)]
    assert (big["placed"] == big["top3"]).all()
    assert f.loc[f["is_card"], "placed"].isna().all()


# ─── scoring a card ──────────────────────────────────────────────────────────

def _with_place_model(db) -> None:
    """The live model of the scoring database, refitted as gbm-1.2 would be: the
    same win model with a place model beside it."""
    conn = get_conn(db)
    frame = F.build(load_runs(conn), trials=load_trials(conn))
    hist = frame[~frame["is_card"]].reset_index(drop=True)
    live = store.live_model(conn)
    placer = gbm.fit_place(hist, rounds=20)
    with transaction(conn):
        store.save_model(conn, {**live, "version": "test+2", "params": gbm.recipe(20, 20),
                                "place_model_text": placer.model_to_string(),
                                "created_at": "2026-02-21T00:00:00"})
        store.promote(conn, "test+2", at="2026-02-21T00:00:01")
    conn.close()


def test_a_fit_with_a_place_model_scores_place_with_it(tmp_path, monkeypatch) -> None:
    db, date = _scoring_db(tmp_path / "s.db")
    score_gbm.score(date, db)
    harville = _scores(db, date)
    _with_place_model(db)
    # what the place model says, made distinctive (the synthetic world's models are flat)
    said = np.linspace(0.05, 0.6, 12)
    monkeypatch.setattr(score_gbm.gbm, "predict_place", lambda booster, frame, rows=None: said)
    assert score_gbm.score(date, db).scored        # a new live model is a new fingerprint
    got = _scores(db, date)
    assert abs(got["p_place"].sum() - 3) < 1e-6 and (got["p_place"] >= got["p_win"] - 1e-12).all()
    win = got["p_win"].to_numpy()
    mixed = gbm.PLACE_BLEND * scale_place(said, win, places=3) + (1 - gbm.PLACE_BLEND) * place_from_win(win, places=3)
    assert np.allclose(got["p_place"], scale_place(mixed, win, places=3))
    # the win chances are the win model's alone
    assert np.allclose(got["p_win"], harville["p_win"])
    conn = get_conn(db)
    assert store.live_model(conn)["place_model_text"]
    conn.close()


def test_a_fit_without_a_place_model_keeps_harville_henery(tmp_path) -> None:
    db, date = _scoring_db(tmp_path / "s.db")
    score_gbm.score(date, db)
    got = _scores(db, date)
    assert np.allclose(got["p_place"], place_from_win(got["p_win"].to_numpy(), places=3))


def test_only_the_live_fit_keeps_a_place_model(tmp_path) -> None:
    db, date = _scoring_db(tmp_path / "s.db")
    _with_place_model(db)
    conn = get_conn(db)
    live = store.live_model(conn)
    with transaction(conn):
        store.save_model(conn, {**live, "version": "test+3", "created_at": "2026-02-22T00:00:00"})
        store.save_model(conn, {**live, "version": "test+4", "created_at": "2026-02-23T00:00:00"})
        store.promote(conn, "test+4", at="2026-02-23T00:00:01")
    gone, was_live = store.model_row(conn, "test+3"), store.model_row(conn, "test+2")
    conn.close()
    assert gone["model_text"] == "" and gone["place_model_text"] is None
    assert was_live["model_text"] and was_live["place_model_text"] is None


def test_the_shown_place_chance_lies_between_the_place_model_and_harville() -> None:
    win = np.array([.44, .23, .06, .05, .04, .04, .03, .03, .02, .02, .02, .01, .005, .005])
    raw = np.array([.68, .58, .30, .28, .24, .17, .22, .18, .21, .17, .19, .08, .05, .06])
    shown = gbm.place_chances(win, np.zeros(14, int), raw)
    model, harville = scale_place(raw, win, places=3), place_from_win(win, places=3)
    assert abs(shown.sum() - 3) < 1e-9
    lo, hi = np.minimum(model, harville), np.maximum(model, harville)
    assert ((shown >= lo - 0.02) & (shown <= hi + 0.02)).all()
    assert 0.6 < shown[0] < 0.7              # a 44% favourite: the formula's 81%, the place model's 60%
