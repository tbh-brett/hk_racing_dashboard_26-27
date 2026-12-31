"""A meeting's own bias: what its run races say, and whether that has ever carried over.

The question (Brett, 24 Oct): on a race day, do the races already run say anything about how the
rest will be run -- the leaders holding on, the rail being the place to be, the inside gates
doing well? Each is a conditional logit on the winner with the closing price as the offset, so a
coefficient is what that feature did BEYOND what the market already knew:

  front   1 - first-call position as a share of the field (1 led, 0 last)   HKJC running positions
  inside  1 - (draw - 1) / (field - 1) (1 gate one)                          the card
  rail    1 on the rail turning in, 0 wider; the race's mean where unknown  Brett's straight-lane
                                                                            reads on race day; the
                                                                            Comments on Running in
                                                                            the archive

THE RECORD (`record`), measured on the archive on 24 Oct over 614 meetings from 2019: a meeting's
first half does not predict its second half on any of the three (r -0.04, -0.04, +0.05) -- where
the same test, on synthetic meetings of the archive's size, reliably finds days that differ by
about 1.8 lengths between leading and racing last (a day sd of 0.6 on the log odds; z 4.2) and
can miss days that differ by 0.7 to 1.2 -- and carrying the day's read from earlier races into the
next race's chances made them WORSE than the price alone (log loss +0.0043 a race, in seven
seasons of eight). On rain-affected going (30 meetings) the rail reads r +0.24, z 1.3: a hint on
too few days to be a finding. So the day's read is shown as what happened, beside this record,
and never moves a simulation unless Brett sets it to.

THE AWT (26 Oct) is a different surface on the same night, so its races are read apart from turf
and against their own record: on the 32 meetings with six or more AWT races, a night's first AWT
races have not predicted its later ones either (leaders r +0.11) and carrying the read forward
made the next race's chances no better than the price's (log loss +0.0013 +/- 0.011 a race, better
in two seasons of seven) -- but 32 nights reliably show only a night effect of
about 8 lengths between leading and racing last, so this rules out very little. `trip_facts`
keeps what the archive says of each course and trip, which the Speed Map shows on an AWT race, and
`gate` how much the gate is counting this season beside the usual (model/gate_season).

Pure: frames in, numbers out. jobs/fit_day_bias stores the record; query/shape_day reads the day.
"""
from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from hkrd.derive.pace import classify_style
from hkrd.model import gate_season

__all__ = ["COLS", "covariates", "fit", "persistence", "prediction", "record", "trip_facts", "logit_to_lengths"]

COLS = ("front", "inside", "rail")
VERSION = "daybias-1.3"      # 1.1 (26 Oct): the AWT's own record, base rates by surface, each trip's facts;
#                              1.2 (30 Oct): every trip's facts by running profile and its halves, body weight by venue;
#                              1.3 (31 Dec): the gate this season beside the usual, by track

# The smallest day effect the persistence test finds reliably at the archive's size: a day sd of
# 0.6 on the winner's log odds, leading against racing last, in lengths on the simulator's noise
# (measured 24 Oct on synthetic meetings, 614 of ten races; 0.4 gave z 2.5, 0.25 gave z 1.4).
DETECTABLE_LENGTHS = 1.8
# The same on the AWT's full nights (32 with six or more AWT races, nine a night, the AWT's noise of
# about 5 lengths): a night sd of 2.0 found three times in four, 1.0 once in six (26 Oct).
AWT_MIN_RACES = 6
AWT_DETECTABLE_LENGTHS = 7.8
WET = ("Y", "GY", "YS", "S", "H", "WS", "SL")


def covariates(d: pd.DataFrame) -> pd.DataFrame:
    """front, inside and rail for runs with a first call; `d` has early_frac, draw, field and,
    where known, rail_obs (1 on the rail turning in, 0 wider)."""
    out = d.copy()
    out["front"] = 1 - out.early_frac
    out["inside"] = 1 - (out.draw - 1) / (out.field - 1).clip(lower=1)
    obs = out["rail_obs"] if "rail_obs" in out else pd.Series(np.nan, index=out.index)
    out["rail"] = obs.fillna(obs.groupby(out.race_id).transform("mean")).fillna(0.2)
    return out


def fit(rows: pd.DataFrame, cols: Sequence[str] = COLS, *, ridge: float = 0.0,
        iters: int = 30) -> tuple[np.ndarray, np.ndarray]:
    """Conditional logit on the winner, log p_mkt as offset (Newton). `rows`: one race's runners
    contiguous, columns race_id, won, p_mkt and `cols`. Returns (beta, standard errors); `ridge`
    shrinks towards no bias, which is what a handful of races needs."""
    rows = rows.sort_values("race_id", kind="stable")
    X = rows[list(cols)].to_numpy(float)
    off, y = np.log(rows.p_mkt.to_numpy(float)), rows.won.to_numpy(float)
    g = pd.factorize(rows.race_id)[0]
    starts = np.r_[0, np.flatnonzero(np.diff(g)) + 1]
    k = len(cols)
    b = np.zeros(k)
    H = -np.eye(k)
    for _ in range(iters):
        s = off + X @ b
        s = s - np.repeat(np.maximum.reduceat(s, starts), np.bincount(g))
        e = np.exp(s)
        p = e / np.bincount(g, e)[g]
        xbar = np.stack([np.bincount(g, p * X[:, j])[g] for j in range(k)], 1)
        dx = X - xbar
        grad = (y[:, None] * dx).sum(0) - ridge * b
        H = -(dx * p[:, None]).T @ dx - ridge * np.eye(k)
        step = np.linalg.solve(H, grad)
        b = b - step
        if np.abs(step).max() < 1e-9:
            break
    return b, np.sqrt(np.diag(np.linalg.inv(-H)))


def logit_to_lengths(beta: float, sigma: float) -> float:
    """A coefficient on the winner's log odds, in lengths at the post: with the finishing noise sd
    `sigma` (the simulator's, ~4 lengths) the winning margin's spread is about 0.78 sigma (the
    extreme-value scale), so a length is worth beta / (0.78 sigma) on the log odds."""
    return float(beta * 0.78 * sigma)


def _halves(d: pd.DataFrame, cols: Sequence[str], min_races: int) -> np.ndarray:
    rows = []
    for _, m in d.groupby("race_date"):
        nos = sorted(m.race_no.unique())
        if len(nos) < min_races:
            continue
        h = len(nos) // 2
        try:
            ba, sa = fit(m[m.race_no.isin(nos[:h])], cols, ridge=0.5)
            bb, sb = fit(m[m.race_no.isin(nos[h:])], cols, ridge=0.5)
        except np.linalg.LinAlgError:
            continue
        rows.append(np.r_[ba, bb, sa, sb])
    return np.array(rows)


def persistence(d: pd.DataFrame, cols: Sequence[str] = COLS, *, min_races: int = 8) -> dict:
    """Each meeting's first half against its second: the correlation across meetings, its z, and
    the spread of the day's own bias -- the COVARIANCE of the two halves, because a day's bias is
    shared by both halves and their sampling noise is not (0 = no day bias to find). On the halves'
    shrunk scale, so it is a test of whether there is one, not a size."""
    R = _halves(d, cols, min_races)
    k, n = len(cols), len(R)
    out = {"meetings": n}
    for i, c in enumerate(cols):
        a, b = R[:, i], R[:, k + i]
        r = float(np.corrcoef(a, b)[0, 1])
        cov = float(np.cov(a, b)[0, 1])
        out[c] = dict(r=round(r, 3), z=round(float(np.arctanh(r) * np.sqrt(n - 3)), 2),
                      day_sd=round(float(np.sqrt(max(cov, 0.0))), 3))
    return out


def prediction(d: pd.DataFrame, *, first: int = 4, ridge: float = 2.0) -> dict:
    """From race `first` on, the day's bias fitted on the races before it, used on the next race
    with what is known before it (the expected front from habitual early speed, front_exp; the
    draw): the winner's log loss against the price alone, clustered by meeting."""
    gains, dates, seasons = [], [], []
    for date, m in d.groupby("race_date"):
        nos = sorted(m.race_no.unique())
        for i, no in enumerate(nos):
            if i < first - 1:
                continue
            try:
                b, _ = fit(m[m.race_no.isin(nos[:i])], ("front", "inside"), ridge=ridge)
            except np.linalg.LinAlgError:
                continue
            now = m[m.race_no == no]
            x = now[["front_exp", "inside"]].to_numpy(float)
            s = np.log(now.p_mkt.to_numpy(float)) + x @ b
            p = np.exp(s - s.max())
            p /= p.sum()
            w = now.won.to_numpy() == 1
            price = now.p_mkt.to_numpy(float) / now.p_mkt.sum()
            gains.append(float(np.log(p[w][0]) - np.log(price[w][0])))
            dates.append(date)
            seasons.append(int(now.season.iloc[0]))
    g = pd.Series(gains)
    by_meeting = g.groupby(pd.Series(dates)).sum()
    G = len(by_meeting)
    se = float(np.sqrt(G / (G - 1) * (by_meeting ** 2).sum()) / len(g)) if G > 1 else None
    per_season = g.groupby(pd.Series(seasons)).mean()
    return dict(races=len(g), gain_per_race=round(float(g.mean()), 4), se=round(se, 4) if se else None,
                seasons_better=int((per_season > 0).sum()), seasons=int(len(per_season)))


def _ae(e: pd.DataFrame) -> float | None:
    return round(float(e.won.sum() / e.p_mkt.sum()), 2) if len(e) else None


HALF = 2022                  # a cell's two halves: seasons to 2022/23, and since


def _cell(e: pd.DataFrame) -> dict | None:
    """A/E over every season, and in each half: a figure that is the same side of 1.00 in both has
    held; one that flips is the price's to have and the noise's to show."""
    if not len(e):
        return None
    a, b = e[e.season <= HALF], e[e.season > HALF]
    return dict(ae=_ae(e), early=_ae(a), late=_ae(b), wins=int(e.won.sum()))


def trip_facts(d: pd.DataFrame, *, min_races: int = 30) -> dict[str, dict]:
    """What the archive says of each course and trip (`venue_surface_distance`, the simulator's
    template key) with `min_races` or more, every figure against the price (A/E, wins over the wins
    the price expected) with its two halves (`_cell`): by running profile -- the thirds of the field
    by habitual early position, known before the race -- by where they raced early (led: the first
    two at the first call; closers; `derive.pace.classify_style`), by the draw, and the margins.
    '_body' is body weight by venue (thirds of the declared weight there, and where they start);
    '_turf' the range of the margins over the turf trips with 100 races or more.

    Measured 30 Oct: by profile, a few hold in both halves (AWT 1650+ front third 1.31 then 1.22,
    back 0.87 then 0.78; Sha Tin 1600-1800 front 1.10 / 1.13, back 0.81 / 0.85; HV 1000 and 1200
    back third under the price), the draw holds nowhere, and the heaviest Sha Tin horses 1.06 / 1.08.
    Used as adjustments on later seasons they improved neither the price nor v2 (log loss within
    0.0005 a race of both): context for reading a race, not a rating of it."""
    fc = (d.early_frac * (d.field - 1)).round().astype(int) + 1
    style = pd.Series([classify_style([p], int(n)) for p, n in zip(fc, d.field)], index=d.index)
    d = d.assign(style=style, key=d.venue + "_" + d.surface + "_" + d.distance.astype(int).astype(str),
                 third=pd.cut(d.early_rank, [0, 1 / 3, 2 / 3, 1.01], labels=["front", "middle", "back"]))
    out = {}
    for k, g in d.groupby("key"):
        nr = g.race_id.nunique()
        if nr < min_races:
            continue
        second = g[g.place == 2].lengths_behind.dropna()
        last = g[g.place == g.field].lengths_behind.dropna()
        inside, wide = g[g.draw <= 3], g[g.draw >= 10]
        out[k] = dict(races=int(nr), profile={t: _cell(g[g.third == t]) for t in ("front", "middle", "back")},
                      led=_cell(g[g["style"] == "Leader"]), closer=_cell(g[g["style"] == "Closer"]),
                      inside_win=round(float(inside.won.mean()), 3) if len(inside) else None, inside=_cell(inside),
                      wide_win=round(float(wide.won.mean()), 3) if len(wide) else None, wide=_cell(wide),
                      won_by_2=round(float((second >= 2).mean()), 3) if len(second) else None,
                      margin_median=float(second.median()) if len(second) else None,
                      last_median=float(last.median()) if len(last) else None)
    turf = [v for k, v in out.items() if "_Turf_" in k and v["races"] >= 100]
    span = lambda f: [min(v[f] for v in turf), max(v[f] for v in turf)] if turf else None   # noqa: E731
    out["_turf"] = dict(won_by_2=span("won_by_2"), last_median=span("last_median"))
    body = {}
    if "declared_weight" in d:
        for v, g in d[d.declared_weight.notna()].groupby("venue"):
            cut = [float(x) for x in g.declared_weight.quantile([1 / 3, 2 / 3])]
            third = pd.cut(g.declared_weight, [-np.inf, cut[0], cut[1], np.inf], labels=["light", "middle", "heavy"])
            body[v] = dict(cuts=[round(c) for c in cut], **{t: _cell(g[third == t]) for t in ("light", "middle", "heavy")})
    out["_body"] = body
    return out


def record(d: pd.DataFrame) -> dict:
    """The whole record: persistence on all going and on rain-affected going, the prediction test,
    the AWT's own (`by_surface`, its full nights' AWT races alone), the base rates the day's read is
    set against (winners from the front third, placegetters on the rail turning in) by venue and
    surface, each trip's facts, and the gate this season."""
    wet = d.going.fillna("G").str.upper().str.strip().isin(WET)
    win = d[d.won == 1]
    placed = d[d.place.between(1, 3) & d.rail_obs.notna()]
    where = d.venue + " " + d.surface
    base = {v: dict(winner_front_third=round(float((g.early_frac < 1 / 3).mean()), 3),
                    placed_on_rail=round(float(placed[where[placed.index] == v].rail_obs.mean()), 3))
            for v, g in win.groupby(where[win.index])}
    awt = d[d.surface == "AWT"]
    per = awt.groupby("race_date").race_no.nunique()
    full = awt[awt.race_date.isin(per[per >= AWT_MIN_RACES].index)]
    by_surface = {"AWT": dict(persistence=persistence(full, min_races=AWT_MIN_RACES), prediction=prediction(full),
                              detectable_lengths=AWT_DETECTABLE_LENGTHS, min_races=AWT_MIN_RACES)} if len(full) else {}
    return dict(version=VERSION, seasons=[int(d.season.min()), int(d.season.max())], persistence=persistence(d),
                persistence_wet=persistence(d[wet], min_races=6), prediction=prediction(d), base_rates=base,
                detectable_lengths=DETECTABLE_LENGTHS, by_surface=by_surface, trips=trip_facts(d),
                gate=gate_season.facts(d))
