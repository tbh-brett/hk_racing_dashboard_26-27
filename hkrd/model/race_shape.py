"""The race's shape as a bird's-eye picture: where each runner should be once the field has settled
and as it reaches the home turn, by lengths behind the leader and lane.

Three pieces, each the one the check of 11 Dec 2026 chose (claude/tools/race-shape-lab, on the 138
races scored before the off from 25 Oct to 9 Dec, against the lanes HKJC's comments state):

  order    the shape model's predicted settle order (`runner_shape.pred_early`), the horse's habit
           where it has none -- the pace map's own `settle` ranking, not a second one.
  lane     the shape model's expected lane ROUNDED to rail / one off / wide: 53% in the right row
           and 1% two rows out on 646 stated lanes. Packing each group of three into rail, one off
           and wide drew more like a race and was wrong more often (46%, 11% two rows out); a rule
           that steps one of two neighbours out (55%, 8%) and putting the predicted leader on the
           rail (51%) were worse too.
  spacing  the lengths behind the leader by rank, read from the real races the simulation already
           borrows its clocks from (`sim_tables` templates): the median at each rank for the course
           and trip under each pace. Pace changes the spacing and not the order -- over 73,484
           archive runs the front third drifts back about 4% of the field between the first call
           and 400 m out, the back third gains about as much, the same under every pace.

The home turn keeps the settled ORDER: carrying the actual first call forward names the order 400 m
out at 0.88 a race, and the horse's habitual mid-race move adds nothing (-0.005 +/- 0.010).

Its LANES change for the back half (Brett, 11 Dec: horses with energy from the back either save
ground on the rail or go round for room). The archive agrees: of horses settled in the last quarter
whose turn lane is stated, 43% were on the rail and 35% wide, 23% one off. The simulation's steered
races already choose each horse's run -- round or through (`runner_sim.round_share`,
`through_share`) -- and name the way HKJC's comment says it came at AUC 0.66 and 0.64 (255 live
runs). A back-half horse the simulation sends round by 0.10 more than through is drawn wide, through
by 0.10 more than round on the rail, otherwise in its settled lane: 55.5% of 695 stated turn lanes
in the right row against 50.1% carried, rows off 0.508 against 0.518, two rows off 6.3% against
1.9%. Four margins were tried on those same lanes (0, 0.05, 0.10, 0.15); 0.10 was the only one
better on both of the first two, so its gain is a little flattering.

HKJC's aerial stills (ingest/aerial) then gave every horse's lane, not only the lanes a comment
chose to state. At 400 m out half the field is three wide or wider (rail 24%, one off 24%, wide
52%) and the expected lane, learned from the comments, bunches near one off. So the turn reads it
with cut-points learned on the stills -- rail to 1.57, one off to 2.0, wide beyond (TURN_CUTS) --
before the round/through rule. Learned on 925 horses before 22 Nov and scored on the 583 after:
53.5% in the right row against 46.7%, rows off 0.660 both, two rows off 19.6% against 12.7%.
Where the field settles the same recalibration gained nothing (47.9% both), so it keeps rounding.
On every horse the rules rank as before: at the settled mark rounded 48.5%, packed 44.6%, fill
the rail 37.6%; at the turn the turn rule 44.8%, rounded 39.0%, fill the rail 34.8%.

After the race the picture is drawn at the race's own gaps, from each runner's sectional times:
time behind the leader at the mark, at the leader's average speed to it, 2.4 m a length -- the
measure the templates use (on 120 HV races their field lengths agree with it to 0.7%).

Pure: numpy and the template dicts only. No database, no request.
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np

__all__ = ["VERSION", "PACES", "BAND_PACE", "GRID", "MIN_TEMPLATES", "SETTLE_OUT", "SETTLE_FROM", "marks", "has_turn",
           "row", "turn_row", "MARGIN", "TURN_CUTS", "curves", "lengths_at", "share", "gaps", "LENGTH_M"]

VERSION = "raceshape-1.0"
PACES = ("Fast", "Even", "Slow")
BAND_PACE = {"Very Fast": "Fast", "Fast": "Fast", "Neutral": "Even", "Slow": "Slow", "Very Slow": "Slow"}
GRID = 21                 # rank shares 0, 0.05 .. 1 at which the spacing is kept
MIN_TEMPLATES = 15        # fewer races than this under a pace and the course's races of every pace stand in
SETTLE_OUT = 800          # metres from home: the settled frame, HKJC's first aerial view (780 m at HV, 800 at ST)
SETTLE_FROM = 350         # metres from the start: a mark nearer the start than this is too early to have settled
SECTION = 400             # HKJC times every section but the first over 400 m
MARGIN = 0.10             # how much more often the simulation must send a back-half horse one way
TURN_CUTS = (1.57, 2.0)   # expected lane: the rail up to the first, one off up to the second, wide beyond
LENGTH_M = 2.4            # metres to a length, as the simulation measures them


def marks(distance: int, n_marks: int) -> dict[str, Any]:
    """Which timed mark is the settled frame and which the home turn, and where each falls.

    HKJC's sections are 400 m but the first, so the first mark is at `distance - 400 (n - 1)` m and
    every trip from 1200 m has a mark 800 m from home: the settled frame, where HKJC's first aerial
    view is (Brett, 14 Dec: the 780 m view shows the race's shape best; the lane model learns from
    it). Until then a 1600 m race was drawn settled 1200 m from home and a 2000 m race 1600 m out,
    with lanes from the 780 m view. At 1000 m the 800 m mark is 200 m from the start, too early to
    have settled: the next mark, the turn's, is used. The turn is the mark 400 m from home."""
    first = distance - SECTION * (n_marks - 1)
    k = max(0, n_marks - 1 - SETTLE_OUT // SECTION)
    if first + SECTION * k < SETTLE_FROM:
        k += 1
    return {"settle": k, "settle_m": first + SECTION * k,
            "turn": n_marks - 2 if n_marks >= 3 else None}


def has_turn(venue: str, surface: str, distance: int) -> bool:
    """The Sha Tin 1000 is the straight course: there is no home turn to draw."""
    return not (venue == "ST" and surface == "Turf" and distance == 1000)


def row(exp_lane: float | None) -> int | None:
    """The lane drawn: 1 the rail, 2 one off, 3 three wide, 4 four wide, 5 five wide or wider."""
    if exp_lane is None:
        return None
    return int(np.clip(np.round(exp_lane), 1, 5))


def turn_row(exp_lane: float | None, share_back: float | None, round_share: float | None,
             through_share: float | None) -> int | None:
    """The lane at the home turn: the expected lane read with the turn's own cut-points; then a
    horse in the back half of the predicted order goes wide when the simulation sends it round by
    MARGIN more than through, to the rail when through by MARGIN more."""
    if exp_lane is None:
        return None
    base = 1 if exp_lane <= TURN_CUTS[0] else 2 if exp_lane <= TURN_CUTS[1] else 3
    if share_back is None or share_back <= 0.5 or round_share is None or through_share is None:
        return base
    if round_share - through_share > MARGIN:
        return 3
    if through_share - round_share > MARGIN:
        return 1
    return base


def gaps(sections: dict[int, Sequence[float]], k: int, metres: float) -> dict[int, float]:
    """Each runner's lengths behind the leader at mark k (0-based), from its sectional times:
    time behind the leader there at the leader's average speed to it. Runners missing a section
    are left out rather than guessed."""
    cum = {no: sum(s[: k + 1]) for no, s in sections.items() if len(s) > k}
    if not cum:
        return {}
    lead = min(cum.values())
    speed = metres / lead
    return {no: round((t - lead) * speed / LENGTH_M, 2) for no, t in cum.items()}


def share(rank: int, field: int) -> float:
    """A rank as a share of the way back through the field: 0 the leader, 1 the last."""
    return 0.0 if field <= 1 else (rank - 1) / (field - 1)


def _at(gaps: Sequence[float], s: float) -> float:
    """Lengths behind the leader for a horse `s` of the way back, read from one race's gaps by rank."""
    m = len(gaps)
    if m <= 1:
        return 0.0
    x = s * (m - 1)
    i = int(x)
    return float(gaps[-1]) if i >= m - 1 else float(gaps[i] + (gaps[i + 1] - gaps[i]) * (x - i))


def curves(templates: Sequence[dict[str, Any]], distance: int) -> dict[str, Any] | None:
    """The median lengths behind the leader at each rank share, at the settled mark and 400 m out,
    under each pace. None when the course has no races of the commonest section count."""
    tps = [t for t in templates if t.get("band") in BAND_PACE and len(t.get("gaps") or []) >= 2]
    if not tps:
        return None
    counts: dict[int, int] = {}
    for t in tps:
        counts[len(t["gaps"])] = counts.get(len(t["gaps"]), 0) + 1
    n_marks = max(counts, key=lambda k: counts[k])
    tps = [t for t in tps if len(t["gaps"]) == n_marks]
    mk = marks(distance, n_marks)
    grid = np.linspace(0, 1, GRID)
    out: dict[str, Any] = {"marks": mk, "n_marks": n_marks, "lengths": {}, "races": {}}
    for frame in ("settle", "turn"):
        k = mk[frame]
        if k is None:
            continue
        out["lengths"][frame] = {}
        for pace in PACES:
            own = [t for t in tps if BAND_PACE[t["band"]] == pace]
            use = own if len(own) >= MIN_TEMPLATES else tps
            out["lengths"][frame][pace] = [round(float(np.median([_at(t["gaps"][k], s) for t in use])), 2)
                                           for s in grid]
            out["races"][pace] = len(own)
    return out


def lengths_at(curve: Sequence[float], s: float) -> float:
    """Lengths behind the leader at rank share `s` from a GRID curve."""
    return round(_at(curve, min(max(s, 0.0), 1.0)), 2)
