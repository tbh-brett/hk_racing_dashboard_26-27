"""How much the gate is counting this season, beside what it usually counts (Race Shape's gate table).

Brett (31 Dec 2026) thought the gate had stopped deciding races this season. On 6,108 races he was right
about Happy Valley and about nowhere else: there the horse drawn inside had beaten one drawn six or more
gates wider 54% of the time in 143 races, against 60% over seven seasons, each of which read 59-61%.

THE MEASURE. Of every pair of runners in a race drawn `GAP` or more gates apart, how often the one drawn
inside finished in front. 50% is no gate effect. Gates are drawn by lot, so the two sides are the same
horses on average and the share needs no allowance for ability; and it reads every finisher, where a win
rate reads one horse a race. A race is the unit of its error: a race's pairs rise and fall together.

THE READ (`read`) is this season to date against every season before it, at the same track. Replayed
meeting by meeting over 2020-21 to 2025-26 (24 track-seasons, 526 meetings with 40 races behind them), a
gap of 3 standard errors never came up; one of 2 came up in 5 of the 24, on 25 of the meetings. So 3 is
said plainly, 2 is said as a maybe, and fewer than `MIN_RACES` races are not read at all.

TRACKS are read apart: Happy Valley, Sha Tin's turf round the bend, Sha Tin's straight 1000 m, where the
low gates are the far side from the rail and have usually done worse, and the all-weather.

WHAT IT IS NOT. A weight. Learning the gate's weight from earlier races -- by course and trip, by track, by
the current season, fading -- was tried seven ways on 31 Dec and predicted the next races no better (best
+0.0006 log loss a race, t 1.2). v2 counts the gate as it always has, and nothing here moves it.

Pure: a frame in, numbers out. model/day_bias puts it in its nightly record; query/shape_sim reads it back.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

__all__ = ["GAP", "GATES", "MIN_RACES", "CLEAR", "MAYBE", "track_of", "season_of", "season_label", "pairs",
           "read", "facts"]

GAP = 6                                           # gates between the two horses of a pair, or more
GATES = ((1, 3), (4, 6), (7, 9), (10, 14))        # the table's columns; Happy Valley stops at 12
MIN_RACES = 40                                    # fewer this season are counted and not read
CLEAR, MAYBE = 3.0, 2.0                           # standard errors: see THE READ


def track_of(venue: str, surface: str, distance: float) -> str:
    """The track a race's gate is read with: its venue and surface, the Sha Tin straight apart."""
    if venue == "ST" and surface == "Turf" and int(distance) == 1000:
        return "ST straight"
    return f"{venue} {surface}"


def season_of(date: str) -> int:
    """The season a YYYY-MM-DD date belongs to, by the year it starts (August leads into the next)."""
    year, month = int(date[:4]), int(date[5:7])
    return year if month >= 8 else year - 1


def season_label(season: int) -> str:
    return f"{season}/{(season + 1) % 100:02d}"


def pairs(d: pd.DataFrame) -> pd.DataFrame:
    """One row a race: its pairs drawn `GAP` or more gates apart, and in how many the one drawn inside
    finished in front (a dead heat is half). `d`: runners that finished, with race_id, season, draw, place,
    and `track` and `trip`. A field too small to hold such a pair has no row."""
    rows = []
    for race_id, g in d.groupby("race_id", sort=False):
        # gates as they stood on the day: a scratching closes the gap it leaves
        gate = g.draw.rank(method="first").to_numpy()
        place = g.place.to_numpy(float)
        apart = gate[:, None] + GAP <= gate[None, :]
        n = int(apart.sum())
        if not n:
            continue
        ahead = (place[:, None] < place[None, :]) + 0.5 * (place[:, None] == place[None, :])
        rows.append((race_id, int(g.season.iloc[0]), g.track.iloc[0], g.trip.iloc[0], float(ahead[apart].sum()), n))
    return pd.DataFrame(rows, columns=["race_id", "season", "track", "trip", "inside", "pairs"])


def _share(r: pd.DataFrame) -> dict | None:
    """The share of pairs the inside horse won, its standard error by race, and the races."""
    if not len(r):
        return None
    n = float(r["pairs"].sum())
    share = float(r["inside"].sum()) / n
    off = r["inside"] - share * r["pairs"]
    return dict(share=round(share, 4), se=round(float(np.sqrt((off ** 2).sum())) / n, 4), races=int(len(r)))


def read(now: dict | None, usual: dict | None) -> tuple[float | None, str]:
    """(standard errors between this season and the usual, what may be said of it): 'less' or 'more' for the
    inside gates being worth less or more than usual, 'maybe less', 'maybe more', 'same', or 'few'."""
    if not now or not usual or now["races"] < MIN_RACES:
        return None, "few"
    z = (now["share"] - usual["share"]) / float(np.hypot(now["se"], usual["se"]))
    side = "less" if z < 0 else "more"
    return round(z, 2), side if abs(z) >= CLEAR else f"maybe {side}" if abs(z) >= MAYBE else "same"


def _gates(d: pd.DataFrame) -> list[dict]:
    """Win and place rates by group of gates, with the runs behind them."""
    out = []
    for lo, hi in GATES:
        g = d[d.draw.between(lo, hi)]
        out.append(dict(lo=lo, hi=hi, runs=int(len(g)), win=round(float(g.won.mean()), 4) if len(g) else None,
                        place=round(float(g.paid.mean()), 4) if len(g) else None))
    return out


def facts(d: pd.DataFrame) -> dict:
    """The newest season in `d` against every season before it, by track, and by course and trip
    (`venue_surface_distance`, the simulator's template key) where both have races.

    `d`: every settled run since 2019 with race_id, season, venue, surface, distance, draw, place, field, won."""
    d = d[d.draw.notna() & d.place.notna()]
    season = int(d.season.max())
    d = d.assign(track=[track_of(*x) for x in zip(d.venue, d.surface, d.distance)],
                 trip=d.venue + "_" + d.surface + "_" + d.distance.astype(int).astype(str),
                 paid=(d.place <= np.where(d.field >= 7, 3, 2)).astype(float))      # what a place bet pays on
    r = pairs(d)
    tracks = {}
    for track, g in r.groupby("track"):
        before = g[g.season < season]
        now, usual = _share(g[g.season == season]), _share(before)
        if not now or not usual:
            continue
        by_season = [_share(x)["share"] for _, x in before.groupby("season")]
        z, said = read(now, usual)
        own = d[d.track == track]
        tracks[track] = dict(now=now, z=z, read=said, gates=_gates(own[own.season == season]),
                             usual=dict(usual, seasons=len(by_season), lowest=min(by_season), highest=max(by_season),
                                        gates=_gates(own[own.season < season])))
    trips = {}
    for trip, g in r.groupby("trip"):
        now, usual = _share(g[g.season == season]), _share(g[g.season < season])
        if now and usual:
            trips[trip] = dict(now=now, usual=usual)
    return dict(season=season, label=season_label(season), first=season_label(int(d.season.min())),
                last=season_label(season - 1), gap=GAP, min_races=MIN_RACES, tracks=tracks, trips=trips)
