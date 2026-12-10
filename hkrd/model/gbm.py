"""The fundamental model: every declared runner's chance before any price exists.

One pooled LightGBM model with a race-softmax objective (a conditional logit):
a runner's chance is exp(score) over the sum of exp(score) across its field,
so the chances in a race always add to 1 and every runner is trained against
the horses it actually met. Ported from `claude/tools/model-lab/model.py`.

WHAT IT IS, measured (gbm-SPEC §8, walk-forward 2021-22 to 2025-26): R² 0.126
against the closing price's 0.192, top pick 25.9% against the favourite's
30.6%. A calibrated form model that sits clearly behind the price. Nothing
built on it may present the gap to the price as an edge (§10).

Pure: no database. LightGBM is imported here and by the jobs that train and
score; never in a request (§6) -- pages read `runner_gbm`.

Two LightGBM facts that bit the lab and will bite again (§5):
- a custom objective and metric receive the raw score INCLUDING `init_score`;
  `Booster.predict(raw_score=True)` returns it EXCLUDING it (moot here, the
  fundamental model has no init score -- it matters to phase 2's anchored one);
- categories: the booster records the training frame's categories and maps a
  scoring frame onto them, so a venue it never saw becomes NaN, not a new level.
"""
from __future__ import annotations

import json
from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd

from hkrd.derive.features import CATEGORICAL, FEATURES, GROUPS
from hkrd.derive.probability import place_from_win, scale_place

__all__ = ["KIND", "RECIPE", "INPUTS", "PARAMS", "SEEDS", "Ensemble", "PLACE_PARAMS", "PLACE_BLEND", "FIRST_TRAIN", "Races", "prep", "fit",
           "choose_rounds", "fit_place", "choose_place_rounds", "predict_place", "predict",
           "contributions", "assume_body_weight", "place_chances",
           "evaluate",
           "recipe", "from_text"]

KIND = "fundamental"
RECIPE = "gbm-1.4"             # bump when anything below changes what a fit produces
#                                1.1: the trial inputs (derive/trial_inputs), Nov 2026
#                                1.2: a place model beside the win model, Dec 2026
#                                1.3: the win model is two seeds averaged, Dec 2026
#                                1.4: the runner's early speed (features.EARLY_SPEED), Dec 2026
INPUTS = FEATURES + CATEGORICAL
# The lab's settings, fixed: tuning them against recent meetings is fitting the
# test (§10). num_threads is part of the recipe -- LightGBM sums histograms per
# thread, and two thread counts are two slightly different models (§14.10).
PARAMS: dict[str, Any] = dict(learning_rate=0.03, num_leaves=15, min_data_in_leaf=200,
                              feature_fraction=0.7, bagging_fraction=0.8, bagging_freq=1,
                              lambda_l2=10.0, verbose=-1, seed=7, num_threads=2)
# The place model: the win model's inputs and settings, trained on placing
# itself (`features.placed`) with LightGBM's own binary objective. Measured
# walk-forward, 10 Dec 2026 (docs/gbm.md): place log loss +0.047 +/- 0.008 a
# race against Harville-Henery from the win chances, better in 4 of 4 seasons.
PLACE_PARAMS: dict[str, Any] = {**PARAMS, "objective": "binary"}
# What Race Day shows is a mix: this much of the place model, the rest
# Harville-Henery from the win chances. Alone, the place model goes a little
# too far where it disagrees most and under-calls strong favourites (a 45-55%
# winner placed 86%, it said 74%); the mix fitted on earlier seasons only, as
# the walk-forward fits every number, landed at 0.78-0.84 by season and beat
# the place model alone by +0.004 +/- 0.001 a race, in 3 of 4 seasons
# (docs/gbm.md, 10 Dec 2026). A scoring rule, not part of the fit.
PLACE_BLEND = 0.8
# The win model is the same recipe fitted with each of these seeds, its raw
# scores averaged (as the race-shape models do, model/shape.SEEDS). Measured
# walk-forward, 10 Dec 2026: +0.004 +/- 0.001 a race against seed 7 alone, in
# 5 of 5 seasons; against a typical single seed about +0.002, the rest being
# seed 7's own luck. Its other worth is steadiness: part of what a nightly
# retrain moves a card by is the seed's luck, and the average halves it.
SEEDS = (7, 8)
FIRST_TRAIN = 2020             # 2019-20 is history only: every horse in it looks first-up
MAX_ROUNDS, PATIENCE, SLACK, MIN_ROUNDS = 3000, 150, 1.1, 50


class Races:
    """Contiguous race blocks in a frame sorted by race."""

    def __init__(self, race_id: np.ndarray) -> None:
        _, starts, counts = np.unique(race_id, return_index=True, return_counts=True)
        order = np.argsort(starts)
        self.starts, self.counts = starts[order], counts[order]
        self.idx = np.repeat(np.arange(len(self.starts)), self.counts)

    def softmax(self, s: np.ndarray) -> np.ndarray:
        m = np.maximum.reduceat(s, self.starts)
        e = np.exp(s - m[self.idx])
        return e / np.add.reduceat(e, self.starts)[self.idx]

    def nll(self, p: np.ndarray, y: np.ndarray) -> np.ndarray:
        """Per race: minus the log of the chance given to the winner(s)."""
        return -np.add.reduceat(y * np.log(np.clip(p, 1e-12, 1)), self.starts)


def _objective(races: Races, y: np.ndarray):
    def fobj(preds: np.ndarray, data: lgb.Dataset) -> tuple[np.ndarray, np.ndarray]:
        p = races.softmax(preds)
        return p - y, np.maximum(p * (1 - p), 1e-6)
    return fobj


def _metric(races: Races, y: np.ndarray):
    def feval(preds: np.ndarray, data: lgb.Dataset) -> tuple[str, float, bool]:
        return "race_nll", float(races.nll(races.softmax(preds), y).mean()), False
    return feval


def prep(frame: pd.DataFrame, rows: np.ndarray | pd.Series | None = None,
         inputs: list[str] | None = None) -> pd.DataFrame:
    """The model's input matrix: one copy of the input columns (of `rows`), with
    the categories typed as the lab typed them -- from the rows at hand.

    `inputs` is a fitted model's own list (`booster.feature_name()`), which can
    be an older recipe's: the model live on the page until a new recipe passes
    the gate is scored on the inputs it was trained on, not today's."""
    cols = list(inputs) if inputs is not None else INPUTS
    X = frame.loc[rows, cols] if rows is not None else frame[cols].copy()
    for c in CATEGORICAL:
        if c in X:
            X[c] = X[c].astype("category")
    return X


def _data(frame: pd.DataFrame, rows, reference: lgb.Dataset | None = None
          ) -> tuple[lgb.Dataset, Races, np.ndarray]:
    part = frame.loc[rows, ["race_id", "y"]] if rows is not None else frame[["race_id", "y"]]
    y = part["y"].to_numpy(dtype=float)
    races = Races(part["race_id"].to_numpy())
    return lgb.Dataset(prep(frame, rows), label=y, reference=reference), races, y


class Ensemble:
    """The same recipe fitted with several seeds: one model to every caller,
    its scores (and SHAP contributions, which add) the mean of its members'."""

    def __init__(self, boosters: list[lgb.Booster]) -> None:
        self.boosters = list(boosters)

    def feature_name(self) -> list[str]:
        return self.boosters[0].feature_name()

    def predict(self, X: pd.DataFrame, **kw: Any) -> np.ndarray:
        return np.mean([b.predict(X, **kw) for b in self.boosters], axis=0)

    def num_trees(self) -> int:
        return sum(b.num_trees() for b in self.boosters)

    def model_to_string(self) -> str:
        if len(self.boosters) == 1:
            return self.boosters[0].model_to_string()
        return json.dumps({"seeds": [b.model_to_string() for b in self.boosters]})


def fit(frame: pd.DataFrame, rows=None, *, rounds: int | None = None,
        valid_rows=None, params: dict[str, Any] | None = None) -> lgb.Booster | Ensemble:
    """Train on `rows` of `frame` (sorted by race). With `valid_rows`, stop
    early on them: one booster, whose `best_iteration` is the answer.
    Otherwise grow exactly `rounds` trees with every seed in SEEDS, averaged;
    `params` (another recipe's) replaces PARAMS and fits its own one seed."""
    train, races, y = _data(frame, rows)
    base = {**(params or PARAMS), "objective": _objective(races, y)}
    if valid_rows is not None:
        valid, vraces, vy = _data(frame, valid_rows, reference=train)
        return lgb.train(base, train, num_boost_round=rounds or MAX_ROUNDS, valid_sets=[valid],
                         feval=_metric(vraces, vy),
                         callbacks=[lgb.early_stopping(PATIENCE, verbose=False)])
    seeds = SEEDS if params is None else (base.get("seed", PARAMS["seed"]),)
    return Ensemble([lgb.train({**base, "seed": s}, train, num_boost_round=rounds or MAX_ROUNDS)
                     for s in seeds])


def choose_rounds(frame: pd.DataFrame, train_rows, valid_rows) -> int:
    """How many trees: early stopping on the most recent season held out,
    plus a tenth for the refit on more data (the lab's rule)."""
    best = fit(frame, train_rows, valid_rows=valid_rows).best_iteration
    return max(MIN_ROUNDS, int(best * SLACK))


def fit_place(frame: pd.DataFrame, rows=None, *, rounds: int | None = None,
              valid_rows=None) -> lgb.Booster:
    """The place model on `rows`: early stopping on `valid_rows`, or exactly
    `rounds` trees."""
    part = frame.loc[rows, "placed"] if rows is not None else frame["placed"]
    train = lgb.Dataset(prep(frame, rows), label=part.to_numpy(dtype=float))
    kw: dict[str, Any] = {}
    if valid_rows is not None:
        valid = lgb.Dataset(prep(frame, valid_rows), reference=train,
                            label=frame.loc[valid_rows, "placed"].to_numpy(dtype=float))
        kw = dict(valid_sets=[valid], callbacks=[lgb.early_stopping(PATIENCE, verbose=False)])
    return lgb.train(PLACE_PARAMS, train, num_boost_round=rounds or MAX_ROUNDS, **kw)


def choose_place_rounds(frame: pd.DataFrame, train_rows, valid_rows) -> int:
    """The win model's rule for the place model: early stopping on the most
    recent season held out, plus a tenth."""
    best = fit_place(frame, train_rows, valid_rows=valid_rows).best_iteration
    return max(MIN_ROUNDS, int(best * SLACK))


def predict_place(booster: lgb.Booster, frame: pd.DataFrame, rows=None) -> np.ndarray:
    """Each runner's raw chance to place, before it is made to fit its field
    (`place_chances` does that)."""
    return booster.predict(prep(frame, rows, booster.feature_name()))


def predict(booster: lgb.Booster | Ensemble, frame: pd.DataFrame, rows=None) -> np.ndarray:
    """Win chances, each race's summing to 1 over the rows given."""
    ids = (frame.loc[rows, "race_id"] if rows is not None else frame["race_id"]).to_numpy()
    s = booster.predict(prep(frame, rows, booster.feature_name()), raw_score=True)
    return Races(ids).softmax(s)


def contributions(booster: lgb.Booster | Ensemble, frame: pd.DataFrame) -> pd.DataFrame:
    """Per runner and factor group: its log-contribution against this field's
    mean, so exp(value) reads as "x vs this field" (§5). SHAP accounting: the
    groups add back to the score exactly; they are not causes."""
    names = booster.feature_name()
    raw = booster.predict(prep(frame, inputs=names), pred_contrib=True)[:, :-1]
    C = pd.DataFrame(raw, columns=names, index=frame.index)
    # an older recipe has no column for a newer group: it is not shown, not 0
    G = pd.DataFrame({k: C[[c for c in v if c in C]].sum(axis=1)
                      for k, v in GROUPS.items() if any(c in C for c in v)})
    return G - G.groupby(frame["race_id"].to_numpy()).transform("mean")


def assume_body_weight(frame: pd.DataFrame) -> int:
    """A card runner with no body weight and no run to carry one from gets the
    median debutant's (gbm-SPEC §13.2): the model never met a missing body
    weight in training, and would read the gap as information. The median is
    of debutants' declared weights over the card's season and the two before.
    Changes `frame` in place; returns how many runners it filled."""
    card = frame["is_card"].to_numpy(dtype=bool)
    if not card.any():
        return 0
    season = frame.loc[card, "season"].max()
    deb = (~card) & (frame["n_prior"] == 0) & (frame["season"] >= season - 2)
    gap = card & frame["declared_weight"].isna().to_numpy()
    frame.loc[gap, "declared_weight"] = frame.loc[deb, "declared_weight"].median()
    return int(gap.sum())


def place_chances(p: np.ndarray, race_id: np.ndarray,
                  q: np.ndarray | None = None) -> np.ndarray:
    """Each runner's chance to place, three places paid in a field of seven or
    more and two in a smaller one: the place model's chances `q` made to fit
    the field (`probability.scale_place`, never below the win chance) and
    mixed with Harville-Henery (`PLACE_BLEND`), or, for a fit with no place
    model, Harville-Henery from the win chances alone."""
    races = Races(race_id)
    out = []
    for s, c in zip(races.starts, races.counts):
        k, w = 3 if c >= 7 else 2, p[s:s + c]
        harville = place_from_win(w, places=k)
        if q is None:
            out.append(harville)
            continue
        model = scale_place(q[s:s + c], w, places=k)
        out.append(scale_place(PLACE_BLEND * model + (1 - PLACE_BLEND) * harville, w, places=k))
    return np.concatenate(out)


def evaluate(frame: pd.DataFrame, col: str, base: str = "p_mkt") -> dict[str, float]:
    """Per-race log loss against `base`, and R² against a field of equal
    chances (0 = no better than a guess, 1 = certain of every winner)."""
    races = Races(frame["race_id"].to_numpy())
    y = frame["y"].to_numpy()
    nll, nll_b = races.nll(frame[col].to_numpy(), y), races.nll(frame[base].to_numpy(), y)
    unif = np.log(races.counts).sum()
    d = nll_b - nll
    top = frame.loc[frame.groupby("race_id")[col].idxmax(), "won"]
    fav = frame.loc[frame.groupby("race_id")[base].idxmax(), "won"]
    return dict(races=len(nll), nll=float(nll.mean()), nll_base=float(nll_b.mean()),
                gain=float(d.mean()), gain_se=float(d.std(ddof=1) / np.sqrt(len(d))),
                r2=float(1 - nll.sum() / unif), r2_base=float(1 - nll_b.sum() / unif),
                top_pick=float(top.mean()), top_pick_base=float(fav.mean()))


def recipe(rounds: int, place_rounds: int | None = None) -> dict[str, Any]:
    """Everything that decides what a fit produces, for `params_json`: two
    builds of the library are never compared as if they were one (§14.10)."""
    return {"recipe": RECIPE, "params": PARAMS, "seeds": list(SEEDS), "rounds": rounds,
            "place_params": PLACE_PARAMS, "place_rounds": place_rounds,
            "lightgbm": lgb.__version__, "first_train": FIRST_TRAIN}


def from_text(model_text: str) -> lgb.Booster | Ensemble:
    """A stored model: one LightGBM model's text (every fit before gbm-1.3, and
    the place model), or a JSON list of them, one a seed."""
    if model_text.lstrip().startswith("{"):
        return Ensemble([lgb.Booster(model_str=s) for s in json.loads(model_text)["seeds"]])
    return lgb.Booster(model_str=model_text)
