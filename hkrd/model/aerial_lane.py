"""Where each runner should be ACROSS the track, learned from HKJC's aerial stills.

The shape model's expected lane learns from the Comments on Running, which state a lane when it
was notable; it bunches near one off, and at 400 m out -- where half the field is three wide or
wider on the stills -- it is 1.29 lanes off a runner. Two small models learn the lane from the
stills instead (derive/aerial: every runner, not only the notable ones):

    settle   the 800 m-out panel, which is where a field has settled at every trip but 1000 m
    turn     the 400 m-out panel (410 m at Happy Valley), the home turn

Each reads what every card already holds before the off: the shape model's scores (expected
lane, settle position and its rank in the field, chance to lead, chance of no cover), the draw as
a share of the field, the field size, the venue and the trip. The horse's lane habits added
nothing (walk-forward 0.774 lanes off with them, 0.772 without, at the settled mark).

Walk-forward by meeting on 2026/27 (claude/tools/aerial-lab/lane_walkforward.py, each meeting
from the eighth predicted from the meetings before it):

    frame     lanes off: comment-trained  aerial-trained   right row of three: comment  aerial
    settled   0.848                       0.772            49.2%                        51.7%
    turn      1.294                       0.939            49.8%                        59.7%

Pure: pandas, numpy and LightGBM. The fit is a job's (jobs/scrape_aerial); a request only predicts.
"""
from __future__ import annotations

from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd

__all__ = ["VERSION", "FRAMES", "FEATURES", "CAP", "ROWS", "MIN_MEETINGS", "MIN_RUNS", "features", "fit", "booster",
           "predict", "walk_forward", "lane_row"]

VERSION = "aerial-lane-1.0"
FRAMES = ("settle", "turn")
FEATURES = ["exp_lane", "ndraw", "settle_rank_share", "p_lead", "field_n", "hv", "dist_k", "p_nocover"]
CAP = 6                   # lanes: six wide or wider is learned as six
ROWS = 5                  # the map draws rail, one off, three, four, five wide or wider
MIN_MEETINGS = 8          # a frame is fitted only on this many meetings of stills
MIN_RUNS = 600
PARAMS = dict(objective="regression_l1", learning_rate=0.05, num_leaves=7, min_data_in_leaf=60,
              feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, verbose=-1, seed=7)
ROUNDS = 250


def features(rows: pd.DataFrame) -> pd.DataFrame:
    """The model's inputs from one race's or many races' runners: pred_early, p_lead, exp_lane,
    p_nocover, draw, venue, distance, and race_date + race_no to group by."""
    d = rows.copy()
    g = d.groupby(["race_date", "race_no"])
    d["field_n"] = g.horse_no.transform("size").astype(float)
    d["ndraw"] = (d.draw.astype(float) - 1) / (d.field_n - 1).clip(lower=1)
    d["settle_rank_share"] = g.pred_early.rank(pct=True)
    d["hv"] = (d.venue == "HV").astype(float)
    d["dist_k"] = d.distance.astype(float) / 1000.0
    return d


def fit(train: pd.DataFrame, target: str) -> lgb.Booster:
    x = train.dropna(subset=[target])
    return lgb.train(PARAMS, lgb.Dataset(x[FEATURES], label=x[target].clip(upper=CAP)), num_boost_round=ROUNDS)


def booster(model_text: str) -> lgb.Booster:
    """A stored fit, read back (callers keep it: reading it is the slow part)."""
    return lgb.Booster(model_str=model_text)


def predict(model: lgb.Booster, rows: pd.DataFrame) -> np.ndarray:
    """Expected lane (1 the rail) for each row, between 1 and CAP."""
    return np.clip(model.predict(rows[FEATURES]), 1, CAP)


def lane_row(lane: float | None) -> int | None:
    """A lane drawn on the map: 1 the rail ... 5 five wide or wider."""
    if lane is None or (isinstance(lane, float) and np.isnan(lane)):
        return None
    return int(np.clip(np.round(lane), 1, ROWS))


def walk_forward(train: pd.DataFrame, target: str, *, first: int = MIN_MEETINGS - 1) -> dict[str, Any] | None:
    """Each meeting from the eighth predicted by a fit on the meetings before it, against the
    comment-trained expected lane: the record the map's lanes are shown on."""
    x = train.dropna(subset=[target])
    dates = sorted(x.race_date.unique())
    if len(dates) <= first:
        return None
    out = []
    for d in dates[first:]:
        tr, te = x[x.race_date < d], x[x.race_date == d].copy()
        te["pred"] = np.clip(fit(tr, target).predict(te[FEATURES]), 1, CAP)
        out.append(te)
    t = pd.concat(out)
    y = t[target].clip(upper=CAP)
    row3 = lambda v: np.clip(np.round(v), 1, 3)
    return {"runners": int(len(t)), "meetings": int(t.race_date.nunique()),
            "lanes_off": round(float(np.abs(y - t.pred).mean()), 3),
            "lanes_off_comment_model": round(float(np.abs(y - np.clip(t.exp_lane, 1, CAP)).mean()), 3),
            "right_row": round(float((row3(y) == row3(t.pred)).mean()), 3),
            "right_row_comment_model": round(float((row3(y) == row3(t.exp_lane)).mean()), 3)}
