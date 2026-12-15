"""Where each runner should be ACROSS the track, learned from HKJC's aerial stills.

The shape model's expected lane learns from the Comments on Running, which state a lane when it
was notable, and bunches near one off. The stills show every runner (derive/aerial), so two small
models learn from them, at the settled view (800 m out, 780 m at Happy Valley) and the turn:

    settle  P(lane = 1..5+) for a horse on its own, from its draw as a share of the field, where it
            is expected to settle (the shape model's rank), field size, venue, trip and surface.
    move    P(lane at 400 m out | lane and place at 800 m out, venue, trip, field size).

THE FIELD IS DRAWN AS A FIELD (3.0, Brett 14 Dec: a horse takes the rail when it is free). Each
horse's own likeliest lane lined the middle of every field up one off: one off is the commonest lane
at 780 m (Happy Valley 1650-1800: ~42% rail, ~42% one off) and the model cannot tell which mid-field
horse finds the rail, so each had a 25-33% chance of it and none was drawn there. The chances added
up right (4.0 on the rail a race against 4.0 on the stills); the picture had holes in the rail a
real field never has. On the stills a horse with the rail free beside it is on it 69% (HV) / 82% (ST)
of the time, and a one-off horse has a horse on the rail beside it 81% / 91%: one off is mostly where
a horse is when the rail is taken. So the field is drawn front to back in the expected order: each
horse in its own likeliest lane, except that a horse drawn one off with neither of the two horses
ahead of it on the rail takes the rail if its own chance of it is RAIL_IF_FREE or more, and the
horse expected in front takes it if drawn one off (on the stills the horse in front at 780 m is on
the rail 64% of the time, one off 25%). Wide horses are never moved. Walk-forward by meeting on 2026/27 (claude/tools/aerial-lab fill_lab.py, from the
eighth meeting, the shape model's check positions for every race with a still):

                      right lane   rail / one off / 3+ a race   4+ in a row off the rail
    HV  stills                     4.0 / 4.7 / 2.7              24%
        own likeliest   50.3%      3.5 / 5.7 / 2.2              83%
        rail if free    49.0%      4.8 / 4.4 / 2.2              25%
    ST  stills                     4.2 / 4.3 / 2.9              25%
        own likeliest   49.2%      3.7 / 5.4 / 2.4              70%
        rail if free    47.8%      4.9 / 4.2 / 2.4              25%

On the races scored live before the off (603 runners): 47.6% right against 48.6%, 4+ off the rail
in 36% of races against 62% (stills 21%). Thresholds 0.15 and 0.25 either over-fill the rail or
leave the line; 0.20 is the one that matches the stills on the larger sample. A learned formation
(each lane given the two horses ahead, the most likely sequence for the race) drew the shape as well
but was right about far fewer horses where production has data (39.0% on the live races) and could
run away wide: tried and not used. The hover keeps each horse's own chances.

INPUTS (3.0). Draw, expected settle rank, field size, venue, trip and surface. The comment-trained
scores (expected lane, chance to lead, chance of no cover) made the settled lane worse walk-forward
(log loss 1.138 with them, 1.117 without); break speed (ESZ) and the horse's own earlier stills
added nothing beside them. The all-weather stills were misread until aerial-1.1 and are in now.

THE TURN is the move model given the settled lane drawn (2.0): lanes are sticky -- of back-third
horses on the rail at 800 m, 43% are still on it at 400 m and 72% within one lane -- and weighting
every possible settled lane by its chance sent back-markers wide again.

Pure: pandas, numpy and LightGBM. The fit is a job's (jobs/scrape_aerial), and so is the scoring
(jobs/score_lanes -> runner_lane): no page loads LightGBM.
"""
from __future__ import annotations

from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd

__all__ = ["VERSION", "FRAMES", "FEATURES", "MOVE_FEATURES", "LANES", "RAIL_IF_FREE", "MIN_MEETINGS", "MIN_RUNS",
           "features", "fit_settle", "fit_move", "booster", "settle_probs", "draw_field", "turn_probs",
           "most_likely", "walk_forward"]

VERSION = "aerial-lane-3.0"
FRAMES = ("settle", "turn")                  # stored as: settle = a horse's own chances, turn = the move
FEATURES = ["ndraw", "settle_rank_share", "field_n", "hv", "dist_k", "aw"]
MOVE_FEATURES = ["s_lane", "s_pos", "hv", "dist_k", "field_n"]
LANES = 5                                    # rail, one off, three, four, five wide or wider
RAIL_IF_FREE = 0.20                          # a horse drawn one off with the rail free takes it at this own chance
MIN_MEETINGS = 8
MIN_RUNS = 600
PARAMS = dict(objective="multiclass", num_class=LANES, metric="multi_logloss", learning_rate=0.05, num_leaves=7,
              min_data_in_leaf=60, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, verbose=-1, seed=7)
ROUNDS = 200
RACE = ["race_date", "race_no"]


def features(rows: pd.DataFrame) -> pd.DataFrame:
    """The inputs from one or many races' runners: pred_early, draw, venue, surface, distance,
    race_date + race_no to group by."""
    d = rows.copy()
    g = d.groupby(RACE)
    d["field_n"] = g.horse_no.transform("size").astype(float)
    d["ndraw"] = (d.draw.astype(float) - 1) / (d.field_n - 1).clip(lower=1)
    d["settle_rank_share"] = g.pred_early.rank(pct=True)
    d["hv"] = (d.venue == "HV").astype(float)
    d["dist_k"] = d.distance.astype(float) / 1000.0
    d["aw"] = (d.surface != "Turf").astype(float)
    return d


def _label(lane: pd.Series) -> np.ndarray:
    return lane.clip(upper=LANES).astype(int).to_numpy() - 1


def fit_settle(train: pd.DataFrame) -> lgb.Booster:
    """A horse's own P(lane at 800 m out); `train` has lane_800."""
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
    """n x 5: a horse's own chance of each settled lane."""
    return settle.predict(rows[FEATURES])


def draw_field(probs: np.ndarray, rows: pd.DataFrame) -> np.ndarray:
    """Each race's settled lanes drawn as a field, front to back in the expected order
    (settle_rank_share): each horse in its own likeliest lane (`probs`, n x 5, aligned with `rows`),
    except that one drawn one off with neither of the two horses ahead on the rail takes the rail
    when its own chance of it is RAIL_IF_FREE or more -- the horse expected in front whatever its
    chance. Returns the lanes aligned with `rows`."""
    own = probs.argmax(axis=1) + 1
    out = own.copy()
    at = {ix: k for k, ix in enumerate(rows.index)}
    for _, g in rows.groupby(RACE):
        drawn: list[int] = []
        for ix in g.sort_values(["settle_rank_share", "horse_no"]).index:
            k = at[ix]
            lane = int(own[k])
            # the horse expected in front takes the rail if drawn one off: on the stills the horse in
            # front at 780 m is on the rail 64% of the time, one off 25%
            if lane == 2 and 1 not in drawn[-2:] and (not drawn or probs[k, 0] >= RAIL_IF_FREE):
                lane = 1
            out[k] = lane
            drawn.append(lane)
    return out


def turn_probs(move: lgb.Booster, rows: pd.DataFrame, settled_lane: np.ndarray) -> np.ndarray:
    """n x 5: the chance of each lane at the home turn GIVEN the horse settled in `settled_lane`
    (the one drawn), through the measured moves; its place in the field is the predicted settle rank."""
    x = rows.assign(s_lane=np.asarray(settled_lane, dtype=float), s_pos=rows.settle_rank_share)
    return move.predict(x[MOVE_FEATURES])


def most_likely(probs: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The lane (1 the rail .. 5 five wide or wider) and its chance."""
    return probs.argmax(axis=1) + 1, probs.max(axis=1)


def _off_rail_runs(lanes: np.ndarray) -> int:
    """The longest run of consecutive horses none of them on the rail."""
    best = cur = 0
    for v in lanes:
        cur = cur + 1 if v > 1 else 0
        best = max(best, cur)
    return best


def walk_forward(train: pd.DataFrame, *, first: int = MIN_MEETINGS - 1) -> dict[str, Any] | None:
    """Each meeting from the eighth predicted by fits on the meetings before it: the record the
    map's lanes are shown on. `train` has the features, lane_800, pos800 and lane_400."""
    dates = sorted(train.race_date.unique())
    if len(dates) <= first:
        return None
    out = []
    for d in dates[first:]:
        tr, te = train[train.race_date < d], train[train.race_date == d].copy()
        ps = settle_probs(fit_settle(tr), te)
        te["own"], _ = most_likely(ps)
        te["s_lane"] = draw_field(ps, te)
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
    s = t[t.lane_800.notna() & t.pos800.notna()]
    races = s.groupby(RACE)
    rec["settle"].update(
        right_lane_own=round(float((s.lane_800.clip(upper=LANES) == s.own).mean()), 3),
        off_rail_4_stills=round(float(races.apply(lambda g: _off_rail_runs(g.sort_values("pos800").lane_800.to_numpy()) >= 4).mean()), 3),
        off_rail_4_drawn=round(float(races.apply(lambda g: _off_rail_runs(g.sort_values("settle_rank_share").s_lane.to_numpy()) >= 4).mean()), 3),
        off_rail_4_own=round(float(races.apply(lambda g: _off_rail_runs(g.sort_values("settle_rank_share").own.to_numpy()) >= 4).mean()), 3))
    return rec
