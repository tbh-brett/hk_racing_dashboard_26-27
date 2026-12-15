"""Which runner each disc on HKJC's aerial still is, and the lane that puts it in.

The still shows numbered discs; the numbers are read by pattern (ingest/aerial_digits), right on
91% of held-out discs, and not at all where two discs overlap. Order settles most of the rest:
every runner's sectional times say how far behind the leader it was at any point, so at each
panel the discs in running order and the runners in time order should line up. The match is one
assignment per panel (scipy's linear_sum_assignment) on

    cost = |disc's place in the field - runner's place by its times|     (both 0 leader .. 1 last)
         + DIGIT_COST                       when a number was read clearly and it is not this runner

so a number read clearly decides between horses running level -- which the order cannot, and
which is exactly where a lane is worth knowing -- and the order decides where no number was read.

A disc's lane is counted out from the inner rail: a disc on the rail sits RAIL_PX from the rail
line and each lane out is LANE_PX further, measured on the 2026/27 stills from horses running
level (within half a disc of each other along the course): the commonest gap between two of
them is 36 px at Happy Valley and 32 at Sha Tin, and the innermost of a level group sits 32-35 px
from the rail line at its lower quartile at both. Lane 1 is the rail, 2 one off, 3 three wide.

Some stills draw a whole field off the rail (aerial-1.1, 14 Dec). On 9 Dec Happy Valley race 6
the rail row -- Kingdom leading, Navas G, Synergy in Action, Crossborderdude, Bullish Nova, as the
race photo shows -- sat 43-52 px from the rail line, so a fixed RAIL_PX read half of it one off
and Happy Brethren, alongside Kingdom, three wide. On the packed panels (780 m and 410 m out) the
innermost disc is within RAIL_USUAL of the rail line on 93% / 89% of stills; where it is further
but short of a lane out, the panel is measured from it (`rail_shift`): HKJC drew the field off
the rail, not a field with nobody on it.

Reads raw (aerial_disc, runners), writes aerial_position. Safe to DROP and rebuild.
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
from scipy.optimize import linear_sum_assignment

from hkrd.store.coerce import parse_section_times

__all__ = ["DERIVE_VERSION", "RAIL_PX", "LANE_PX", "RAIL_USUAL", "PACKED_PANELS", "DIGIT_COST", "CLEAR_MARGIN",
           "lane", "rail_shift", "time_at", "assign"]

DERIVE_VERSION = "aerial-1.1"     # 1.1: a field drawn off the rail is measured from its innermost horse
RAIL_PX = 32.0
LANE_PX = {"HV": 36.0, "ST": 32.0}
RAIL_USUAL = 40.0                 # px: where the innermost disc of a packed panel nearly always is
PACKED_PANELS = (1, 2)            # 780/800 m and 410/400 m out: someone is on the rail
DIGIT_COST = 0.35         # a clear number outweighs a third of the field's length in order
CLEAR_MARGIN = 0.05       # a number is "read clearly" when it beat the next likeliest by this much
SECTION = 400


def lane(lateral_px: float | None, venue: str, shift: float = 0.0) -> int | None:
    """1 the rail, 2 one off, 3 three wide ... from a disc's distance to the inner rail, less how
    far the panel's field was drawn off it (`rail_shift`)."""
    if lateral_px is None:
        return None
    return 1 + max(0, int(round((lateral_px - shift - RAIL_PX) / LANE_PX[venue])))


def rail_shift(laterals: Sequence[float | None], venue: str, panel: int) -> float:
    """How far HKJC drew a packed panel's field off the rail: the innermost disc's distance beyond
    RAIL_PX when it is past RAIL_USUAL but short of a lane out; otherwise 0 (a panel where nobody
    is on the rail, or one near the finish, where the field fans out)."""
    known = [v for v in laterals if v is not None]
    if panel not in PACKED_PANELS or not known:
        return 0.0
    m = min(known)
    return m - RAIL_PX if RAIL_USUAL < m < RAIL_PX + LANE_PX[venue] else 0.0


def time_at(sections: Sequence[float], distance: int, to_finish_m: int) -> float | None:
    """A runner's time from the start to the point `to_finish_m` from home, read from its
    sectional times (HKJC times every section but the first over 400 m) and linear inside a
    section. None when it has no times or the point is before the first mark."""
    n = len(sections)
    if not n:
        return None
    ends = [distance - SECTION * (n - 1) + SECTION * k for k in range(n)]      # metres from the start
    target = distance - to_finish_m
    cum = np.cumsum(sections)
    if target <= ends[0]:
        return float(cum[0] * target / ends[0]) if ends[0] else None
    for k in range(1, n):
        if target <= ends[k]:
            f = (target - ends[k - 1]) / (ends[k] - ends[k - 1])
            return float(cum[k - 1] + f * (cum[k] - cum[k - 1]))
    return float(cum[-1])


def _spread(v: np.ndarray) -> np.ndarray:
    lo, hi = np.nanmin(v), np.nanmax(v)
    return np.zeros_like(v) if hi - lo <= 0 else (v - lo) / (hi - lo)


def assign(discs: list[dict[str, Any]], runners: list[dict[str, Any]], distance: int, venue: str) -> list[dict[str, Any]]:
    """aerial_position rows for one race: each panel's discs matched to its runners."""
    out: list[dict[str, Any]] = []
    sections = {r["horse_no"]: parse_section_times(r["section_times"]) for r in runners}
    for panel in sorted({d["panel"] for d in discs}):
        ds = [d for d in discs if d["panel"] == panel]
        to_finish = ds[0]["to_finish_m"]
        horses = [r["horse_no"] for r in runners]
        times = np.array([np.nan if (t := time_at(sections[h], distance, to_finish)) is None else t for h in horses])
        if np.isnan(times).all() or not ds:
            continue
        # a runner with no times sits where its place says, among the others
        if np.isnan(times).any():
            places = np.array([float(r["place"]) for r in runners])
            times = np.where(np.isnan(times), np.nanmin(times) + (places - 1) / max(len(places) - 1, 1)
                             * (np.nanmax(times) - np.nanmin(times)), times)
        z_h = _spread(times)                                            # 0 the leader at that point
        z_d = _spread(-np.array([d["along_px"] for d in ds], dtype=float))  # 0 the disc furthest ahead
        cost = np.abs(z_d[:, None] - z_h[None, :])
        for i, d in enumerate(ds):
            if d["digit"] is not None and (d["digit_margin"] or 0) >= CLEAR_MARGIN:
                cost[i, :] += np.array([0.0 if h == d["digit"] else DIGIT_COST for h in horses])
        rows, cols = linear_sum_assignment(cost)
        shift = rail_shift([d["lateral_px"] for d in ds], venue, panel)
        for i, j in zip(rows, cols):
            d, h = ds[i], horses[j]
            out.append({"horse_no": h, "panel": panel, "to_finish_m": to_finish, "disc": d["disc"],
                        "lane": lane(d["lateral_px"], venue, shift), "lateral_px": d["lateral_px"],
                        "by_number": int(d["digit"] == h), "cost": round(float(cost[i, j]), 3),
                        "derive_version": DERIVE_VERSION})
    return out
