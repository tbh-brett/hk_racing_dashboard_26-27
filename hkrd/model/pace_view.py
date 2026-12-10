"""What each type of horse has done under each pace, and what a field says its pace will be.

The Form Guide's pace map reads one record, fitted by `jobs/fit_pace_view`:

  cells       win and place against the final price for each early third of the field
              (front, middle, back) under each pace (Fast, Even, Slow), and each third split
              by its finishing habit. AFTER THE FACT: the pace is the one the race was run at.
  projection  how fast the field on paper says the race will be run, as the chance of each
              pace. BEFORE THE FACT, and weak: it explains about 8% of the variation in
              measured pace (Claude outputs/2026-12-10-race-pace.md).

The two halves answer different questions. The cells say what happens to each type of horse
IF the race is run a given way; the projection says how likely that is. The page shows both,
and lets a reader presume a pace and see who it suits, because the honest projection is
seldom far from the base rates.

The three paces are the tempo-2.0 bands, joined: Fast is Very Fast and Fast, Even is Neutral,
Slow is Slow and Very Slow (31 / 38 / 31% of races).

Pure: frames in, a record out. numpy and pandas only; nothing here may load in a request
beyond `scenario_odds`, which is arithmetic on the stored record.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

from hkrd.derive.tempo import CUTS

__all__ = ["VERSION", "SCENARIOS", "THIRDS", "FEATURES", "STRONG", "scenario_of", "third_of",
           "race_features", "cells", "fit_projection", "scenario_odds", "projection_record", "record"]

VERSION = "paceview-1.0"
SCENARIOS = ("Fast", "Even", "Slow")
THIRDS = ("front", "mid", "back")
_SCENARIO = {"Very Fast": "Fast", "Fast": "Fast", "Neutral": "Even", "Slow": "Slow", "Very Slow": "Slow"}
# The tempo-2.0 cuts between Fast and Even, and Even and Slow (s/400, negative = fast).
CUT_FAST, CUT_SLOW = CUTS[1], CUTS[2]
# A call this strong or stronger is quoted with its record on the page.
STRONG = 0.45
# Each season back counts half as much in the projection's fit: the archive reads slower
# against today's standards the older it is (2021-22 +0.11 s/400, 2025-26 -0.01).
SEASON_DECAY = 0.5
RESIDUAL_SEASONS = 3
FIRST_TEST_SEASON = 2021

# The field on paper. Every input is a property of the race's runners' profiles
# (derive/pace_profile) or of the race card, all known before the off.
FEATURES = ["n_leaders", "n_front", "sum_lead_rate", "sum_front_rate", "esz_1", "esz_2", "esz_3",
            "early_1", "early_2", "early_3", "field", "n_unknown", "mean_early", "mean_esz", "sd_esz",
            "dist", "wet", "hv", "awt"]
_WET = {"GY", "Y", "YS", "S", "H", "WS", "SE"}


def scenario_of(band: str | None) -> str | None:
    return _SCENARIO.get(band) if band else None


def third_of(rank_share: float | None) -> str | None:
    """Front, middle or back third of the field, from a 0-1 position share."""
    if rank_share is None or rank_share != rank_share:
        return None
    return THIRDS[0] if rank_share <= 1 / 3 else THIRDS[1] if rank_share <= 2 / 3 else THIRDS[2]


def race_features(profiles: Sequence[Mapping[str, Any] | None], race: Mapping[str, Any]) -> dict[str, float]:
    """The field's make-up from its runners' profiles. A runner with no profile counts in
    the field and in `n_unknown`, and nowhere else."""
    known = [p for p in profiles if p and p.get("early_share") is not None]
    esz = sorted(p["esz"] for p in known if p.get("esz") is not None)
    early = sorted(p["early_share"] for p in known)

    def nth(xs: list[float], i: int) -> float:
        return xs[i] if len(xs) > i else np.nan

    return {
        "n_leaders": float(sum(p["early_share"] < 0.15 for p in known)),
        "n_front": float(sum((p.get("front_rate") or 0) >= 0.5 for p in known)),
        "sum_lead_rate": float(sum(p.get("lead_rate") or 0 for p in known)),
        "sum_front_rate": float(sum(p.get("front_rate") or 0 for p in known)),
        "esz_1": nth(esz, 0), "esz_2": nth(esz, 1), "esz_3": nth(esz, 2),
        "early_1": nth(early, 0), "early_2": nth(early, 1), "early_3": nth(early, 2),
        "field": float(len(profiles)), "n_unknown": float(len(profiles) - len(known)),
        "mean_early": float(np.mean(early)) if early else np.nan,
        "mean_esz": float(np.mean(esz)) if esz else np.nan,
        "sd_esz": float(np.std(esz, ddof=1)) if len(esz) > 1 else np.nan,
        "dist": float(race.get("distance") or np.nan),
        "wet": float((race.get("going") or "") in _WET),
        "hv": float(race.get("venue") == "HV"),
        "awt": float((race.get("surface") or "Turf") != "Turf"),
    }


# ── the cells: after the fact ──────────────────────────────────────────────────────────────
def _ae(x: pd.DataFrame, won: str, exp: str) -> dict[str, Any]:
    e = float(x[exp].sum())
    a = float(x[won].sum())
    if e <= 0:
        return {"ae": None, "lo": None, "hi": None}
    se = float(np.sqrt((x[exp] * (1 - x[exp])).sum())) / e
    return {"ae": round(a / e, 3), "lo": round(a / e - 1.96 * se, 3), "hi": round(a / e + 1.96 * se, 3)}


def cells(runs: pd.DataFrame) -> list[dict[str, Any]]:
    """Win and place against the price for every third x pace, and third x finish x pace.

    `runs`: one row per runner of a settled race with a pace reading -- `third`, `finish`,
    `scenario`, `won`, `top3`, `p_win` (de-vigged final price), `p_place` (Harville-Henery
    from it) and `season`. Each cell also carries its two halves of the archive, so a figure
    that holds in one era only says so.
    """
    seasons = sorted(runs.season.unique())
    mid = seasons[len(seasons) // 2] if seasons else 0
    out = []
    keys = [("third", "scenario"), ("third", "finish", "scenario")]
    for key in keys:
        for vals, x in runs.dropna(subset=list(key)).groupby(list(key), observed=True):
            vals = vals if isinstance(vals, tuple) else (vals,)
            cell: dict[str, Any] = {"finish": None, **dict(zip(key, vals))}
            early, late = x[x.season < mid], x[x.season >= mid]
            out.append({**cell, "n": int(len(x)), "won": int(x.won.sum()), "placed": int(x.top3.sum()),
                        "win": _ae(x, "won", "p_win"), "place": _ae(x, "top3", "p_place"),
                        "halves": [_ae(early, "won", "p_win")["ae"], _ae(late, "won", "p_win")["ae"]],
                        "halves_place": [_ae(early, "top3", "p_place")["ae"], _ae(late, "top3", "p_place")["ae"]]})
    return out


# ── the projection: before the fact ────────────────────────────────────────────────────────
def _design(df: pd.DataFrame, medians: Mapping[str, float]) -> np.ndarray:
    return np.column_stack([np.ones(len(df))] + [df[c].fillna(medians[c]).to_numpy(float) for c in FEATURES])


def fit_projection(races: pd.DataFrame, *, before_season: int | None = None) -> dict[str, Any]:
    """Least squares of the measured pace (`tempo`, s/400) on the field's make-up, each
    season back weighted half the one after it, re-centred on the latest season's misses.
    The chance of each pace comes from the archive's own misses, not a bell curve: the
    misses have a long slow tail, and a normal spread put the slow call 5 points too high.
    `races`: one row per settled race with FEATURES, `tempo` and `season`."""
    tr = races if before_season is None else races[races.season < before_season]
    tr = tr[tr.tempo.notna()]
    last = int(tr.season.max())
    medians = {c: float(tr[c].median()) if tr[c].notna().any() else 0.0 for c in FEATURES}
    X = _design(tr, medians)
    w = np.sqrt(SEASON_DECAY ** (last - tr.season.to_numpy()))
    beta, *_ = np.linalg.lstsq(X * w[:, None], tr.tempo.to_numpy() * w, rcond=None)
    res = tr.tempo.to_numpy() - X @ beta
    shift = float(res[tr.season.to_numpy() == last].mean())
    recent = res[tr.season.to_numpy() > last - RESIDUAL_SEASONS]
    recent = recent - recent.mean()
    return {"features": FEATURES, "beta": [round(float(b), 6) for b in beta], "medians": medians,
            "shift": round(shift, 5), "misses": [round(float(q), 4) for q in np.quantile(recent, np.linspace(0, 1, 101))],
            "cut_fast": CUT_FAST, "cut_slow": CUT_SLOW, "trained_through": last, "races": int(len(tr))}


def scenario_odds(proj: Mapping[str, Any], features: Mapping[str, float]) -> dict[str, float]:
    """The chance of each pace for one field, and the projected reading (s/400)."""
    vals = []
    for c in proj["features"]:
        v = features.get(c)
        vals.append(proj["medians"][c] if v is None or v != v else float(v))
    mu = float(np.array([1.0] + vals) @ np.array(proj["beta"])) + proj["shift"]
    misses = np.array(proj["misses"])
    fast = float(np.mean(mu + misses < proj["cut_fast"]))
    slow = float(np.mean(mu + misses > proj["cut_slow"]))
    return {"Fast": round(fast, 3), "Even": round(1 - fast - slow, 3), "Slow": round(slow, 3),
            "reading": round(mu, 3)}


def projection_record(races: pd.DataFrame) -> dict[str, Any]:
    """The projection scored walk-forward: every season from 2021-22, by a fit on the seasons
    before it. How often each called pace came true, and how a strong call did."""
    rows = []
    for s in sorted(races.season.unique()):
        if s < FIRST_TEST_SEASON:
            continue
        proj = fit_projection(races, before_season=s)
        te = races[(races.season == s) & races.tempo.notna()]
        for feats, scen in zip(te[FEATURES].to_dict("records"), te.scenario):
            odds = scenario_odds(proj, feats)
            rows.append({**{k: odds[k] for k in SCENARIOS}, "scenario": scen})
    t = pd.DataFrame(rows)
    out: dict[str, Any] = {"races": int(len(t)), "from_season": FIRST_TEST_SEASON,
                           "base": {s: round(float((t.scenario == s).mean()), 3) for s in SCENARIOS}}
    for s in SCENARIOS:
        out[s] = {"said": round(float(t[s].mean()), 3), "was": round(float((t.scenario == s).mean()), 3)}
        strong = t[t[s] >= STRONG]
        out[s]["strong"] = {"races": int(len(strong)),
                            "came_true": round(float((strong.scenario == s).mean()), 3) if len(strong) else None}
        q = pd.qcut(t[s].rank(method="first"), 5, labels=False)
        out[s]["fifths"] = [{"said": round(float(x[s].mean()), 3), "was": round(float((x.scenario == s).mean()), 3),
                             "races": int(len(x))} for _, x in t.groupby(q)]
    picked = t[list(SCENARIOS)].idxmax(axis=1)
    out["called_right"] = round(float((picked == t.scenario).mean()), 3)
    out["chance"] = round(float(sum(out["base"][s] * (picked == s).mean() for s in SCENARIOS)), 3)
    return out


def record(runs: pd.DataFrame, races: pd.DataFrame) -> dict[str, Any]:
    """Everything the pace map reads: the cells, the live projection and its record."""
    return {"version": VERSION, "cells": cells(runs), "projection": fit_projection(races),
            "projection_record": projection_record(races),
            "runs": int(len(runs)), "races": int(races.tempo.notna().sum())}
