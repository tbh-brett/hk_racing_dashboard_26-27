"""Where each runner should be ACROSS the track, learned from HKJC's aerial stills.

The shape model's expected lane learns from the Comments on Running, which state a lane when it
was notable, and bunches near one off. The stills show every runner (derive/aerial), so two small
models learn from them:

    settle  P(lane at the 800 m-out panel = 1..5+), where a field has settled at every trip but
            1000 m -- from what every card holds before the off: the shape model's scores (expected
            lane, settle position and its rank, chance to lead, chance of no cover), the draw as a
            share of the field, field size, venue and trip.
    move    P(lane at 400 m out | lane at 800 m out, place in the field, venue, trip, field size):
            how horses actually move between the two panels, learned on the stills' own pairs.

The home turn is the chain: where the horse is drawn settled, carried through the measured moves.
Lanes are sticky (Brett, 11 Dec: a horse that settled on the rail looks to improve from within,
usually with no way out). On the stills, of back-third horses on the rail at 800 m, 43% are still
on it at 400 m and 72% within one lane. A turn model that ignored the settled lane drew 7% of the
field on the rail at 400 m out where 23% are, and moved every rail settler out. Weighting every
possible settled lane by its chance instead (tried) spreads the settled lane's doubt into the turn
and sends back-markers wide again -- inside lanes split the inside chance between them, so the
single likeliest lane lands outside. The turn is therefore drawn GIVEN the settled lane drawn: the
two frames tell one story, and its chances say "if it settles there, then...".

What keeps it in is real on the stills: a back-half horse on the rail at 800 m with two horses
alongside and wider was still on the rail at 400 m 52% of the time (255 runs), with nobody outside
it 24% (33). Counted from the card's predicted lanes and places, though, it added nothing to the
move model (right lane 35.6% against 36.6%) -- who will be alongside whom is not known before the
off -- so it is not an input.

Each frame draws its MOST LIKELY lane, not the median: the median of a horse that will either
stay on the rail or swing wide is one off, where it seldom is. Walk-forward by meeting on 2026/27
(claude/tools/aerial-lab), each meeting from the eighth predicted from those before it:

    settled   most likely: right lane 44.0%, drawn 31/43/18/3/6% (rail .. 5+ wide); actual 31/34/21/8/7
              the median it replaces: 43.9%, drawn 15/65/17/3/0 -- nearly all one off
    turn      given the settled lane drawn: right lane 36.6%, lanes off 1.104, drawn 25/26/20/8/20;
              actual 23/23/21/13/19; back-half horses drawn settled on the rail stay on it 59%, one
              off 35%. The independent turn model before it: 34.7%, 0.963 lanes off, 7% on the rail.
              The chain is further out when wrong (it commits inside or out rather than splitting
              the difference) and right more often.

Pure: pandas, numpy and LightGBM. The fit is a job's (jobs/scrape_aerial), and so is the scoring
(jobs/score_lanes -> runner_lane): no page loads LightGBM.
"""
from __future__ import annotations

from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd

__all__ = ["VERSION", "FRAMES", "FEATURES", "MOVE_FEATURES", "LANES", "MIN_MEETINGS", "MIN_RUNS", "features", "fit_settle",
           "fit_move", "booster", "settle_probs", "turn_probs", "most_likely", "walk_forward"]

VERSION = "aerial-lane-2.0"
FRAMES = ("settle", "turn")          # stored as: settle = the settle model, turn = the move model
FEATURES = ["exp_lane", "ndraw", "settle_rank_share", "p_lead", "field_n", "hv", "dist_k", "p_nocover"]
MOVE_FEATURES = ["s_lane", "s_pos", "hv", "dist_k", "field_n"]
LANES = 5                            # rail, one off, three, four, five wide or wider
MIN_MEETINGS = 8
MIN_RUNS = 600
PARAMS = dict(objective="multiclass", num_class=LANES, metric="multi_logloss", learning_rate=0.05, num_leaves=7,
              min_data_in_leaf=60, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, verbose=-1, seed=7)
ROUNDS = 200


def features(rows: pd.DataFrame) -> pd.DataFrame:
    """The inputs from one or many races' runners: pred_early, p_lead, exp_lane, p_nocover, draw,
    venue, distance, race_date + race_no to group by."""
    d = rows.copy()
    g = d.groupby(["race_date", "race_no"])
    d["field_n"] = g.horse_no.transform("size").astype(float)
    d["ndraw"] = (d.draw.astype(float) - 1) / (d.field_n - 1).clip(lower=1)
    d["settle_rank_share"] = g.pred_early.rank(pct=True)
    d["hv"] = (d.venue == "HV").astype(float)
    d["dist_k"] = d.distance.astype(float) / 1000.0
    return d


def _label(lane: pd.Series) -> np.ndarray:
    return lane.clip(upper=LANES).astype(int).to_numpy() - 1


def fit_settle(train: pd.DataFrame) -> lgb.Booster:
    """P(lane at 800 m out) from the pre-race inputs; `train` has lane_800."""
    x = train.dropna(subset=["lane_800"])
    return lgb.train(PARAMS, lgb.Dataset(x[FEATURES], label=_label(x.lane_800)), num_boost_round=ROUNDS)


def fit_move(train: pd.DataFrame) -> lgb.Booster:
    """P(lane at 400 m out | lane and place at 800 m out); `train` has lane_800, pos800, lane_400."""
    x = train.dropna(subset=["lane_800", "pos800", "lane_400"])
    x = x.assign(s_lane=x.lane_800.clip(upper=LANES), s_pos=x.pos800)
    return lgb.train(PARAMS, lgb.Dataset(x[MOVE_FEATURES], label=_label(x.lane_400)), num_boost_round=ROUNDS)


def booster(model_text: str) -> lgb.Booster:
    return lgb.Booster(model_str=model_text)


def settle_probs(settle: lgb.Booster, rows: pd.DataFrame) -> np.ndarray:
    """n x 5: the chance of each settled lane."""
    return settle.predict(rows[FEATURES])


def turn_probs(move: lgb.Booster, rows: pd.DataFrame, settled_lane: np.ndarray) -> np.ndarray:
    """n x 5: the chance of each lane at the home turn GIVEN the horse settled in `settled_lane`
    (the one drawn), through the measured moves; its place in the field is the predicted settle rank."""
    x = rows.assign(s_lane=np.asarray(settled_lane, dtype=float), s_pos=rows.settle_rank_share)
    return move.predict(x[MOVE_FEATURES])


def most_likely(probs: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The lane drawn (1 the rail .. 5 five wide or wider) and its chance."""
    return probs.argmax(axis=1) + 1, probs.max(axis=1)


def walk_forward(train: pd.DataFrame, *, first: int = MIN_MEETINGS - 1) -> dict[str, Any] | None:
    """Each meeting from the eighth predicted by fits on the meetings before it: the record the
    map's lanes are shown on. `train` has the features, lane_800, pos800 and lane_400."""
    dates = sorted(train.race_date.unique())
    if len(dates) <= first:
        return None
    out = []
    for d in dates[first:]:
        tr, te = train[train.race_date < d], train[train.race_date == d].copy()
        te["s_lane"], _ = most_likely(settle_probs(fit_settle(tr), te))
        te["t_lane"], _ = most_likely(turn_probs(fit_move(tr), te, te.s_lane.to_numpy()))
        out.append(te)
    t = pd.concat(out)
    rec: dict[str, Any] = {"meetings": int(t.race_date.nunique())}
    for frame, col, target in (("settle", "s_lane", "lane_800"), ("turn", "t_lane", "lane_400")):
        m = t[target].notna()
        y = t.loc[m, target].clip(upper=LANES).astype(int)
        p, base = t.loc[m, col], np.clip(np.round(t.loc[m, "exp_lane"]), 1, LANES)
        rec[frame] = {"runners": int(m.sum()), "right_lane": round(float((y == p).mean()), 3),
                      "right_lane_comment_model": round(float((y == base).mean()), 3),
                      "lanes_off": round(float(np.abs(y - p).mean()), 3),
                      "drawn_mix": [round(float((p == k).mean()), 3) for k in range(1, LANES + 1)],
                      "actual_mix": [round(float((y == k).mean()), 3) for k in range(1, LANES + 1)]}
    return rec
