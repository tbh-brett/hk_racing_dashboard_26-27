"""gbm-1.3: the win model is the same recipe fitted with two seeds, its raw scores averaged."""
from __future__ import annotations

import json

import lightgbm as lgb
import numpy as np
from test_gbm import _frame

from hkrd.model import gbm


def _hist():
    """The draw world of test_gbm: big enough for trees to split, two seasons."""
    return _frame(races=900)


def test_a_fit_is_one_model_a_seed_and_scores_their_mean() -> None:
    hist = _hist()
    m = gbm.fit(hist, rounds=20)
    assert isinstance(m, gbm.Ensemble) and len(m.boosters) == len(gbm.SEEDS) == 2
    X = gbm.prep(hist, inputs=m.feature_name())
    raw = [b.predict(X, raw_score=True) for b in m.boosters]
    assert not np.allclose(raw[0], raw[1])                 # two seeds, two models
    want = gbm.Races(hist["race_id"].to_numpy()).softmax((raw[0] + raw[1]) / 2)
    assert np.allclose(gbm.predict(m, hist), want)
    # SHAP adds, so the groups of the mean are the mean of the groups
    g = gbm.contributions(m, hist)
    assert np.allclose(g.sum(axis=1).to_numpy(),
                       ((raw[0] + raw[1]) / 2) - np.repeat(
                           [((raw[0] + raw[1]) / 2)[s:s + c].mean() for s, c in
                            zip(*[getattr(gbm.Races(hist["race_id"].to_numpy()), a) for a in ("starts", "counts")])],
                           gbm.Races(hist["race_id"].to_numpy()).counts))


def test_a_stored_fit_scores_the_same_and_an_old_one_still_loads() -> None:
    hist = _hist()
    m = gbm.fit(hist, rounds=20)
    text = m.model_to_string()
    assert len(json.loads(text)["seeds"]) == 2
    assert np.allclose(gbm.predict(gbm.from_text(text), hist), gbm.predict(m, hist))
    single = m.boosters[0].model_to_string()                # a fit stored before gbm-1.3
    old = gbm.from_text(single)
    assert isinstance(old, lgb.Booster)
    assert np.allclose(gbm.predict(old, hist), gbm.predict(gbm.Ensemble([m.boosters[0]]), hist))


def test_another_recipes_params_fit_its_own_one_seed_and_early_stopping_is_one_booster() -> None:
    hist = _hist()
    one = gbm.fit(hist, rounds=20, params={**gbm.PARAMS, "seed": 7})
    assert len(one.boosters) == 1 and one.model_to_string().startswith("tree")
    season = hist["season"].to_numpy()
    b = gbm.fit(hist, season < season.max(), valid_rows=season == season.max())
    assert isinstance(b, lgb.Booster) and b.best_iteration >= 1
    assert gbm.recipe(20)["seeds"] == [7, 8]
