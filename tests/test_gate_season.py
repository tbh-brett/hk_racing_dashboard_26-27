"""How much the gate is counting this season beside the usual (model/gate_season).

The share is counted by hand on one race. A season planted without the inside's advantage is read as
less, at its own track and no other; one that keeps it is not read as a change; a season with too few
races is counted and not read. The Sha Tin straight is never pooled with the bend. What the page gets is
the race's own track, and nothing for a race of another season than the record's.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from hkrd.model import gate_season
from hkrd.query import shape_sim


def _race(places: list[int], draws: list[int] | None = None, **kw: object) -> pd.DataFrame:
    n = len(places)
    return pd.DataFrame(dict(race_id=kw.get("race_id", "r1"), season=kw.get("season", 2026), track="HV Turf",
                             trip="HV_Turf_1200", draw=draws or list(range(1, n + 1)), place=places))


def _archive(edge: dict[tuple[str, str, int], dict[int, float]], races: int = 160, field: int = 12) -> pd.DataFrame:
    """Seasons of races where a runner's finishing score falls by `edge` lengths a gate: `edge` maps
    (venue, surface, distance) to {season: lengths a gate}."""
    rng = np.random.default_rng(7)
    rows = []
    for (venue, surface, dist), seasons in edge.items():
        for season, a_gate in seasons.items():
            for r in range(12 if dist == 1000 and season == 2026 else races):      # the straight's has only just begun
                gates = np.arange(1, field + 1)
                score = rng.normal(0, 4, field) - a_gate * gates
                place = (-score).argsort().argsort() + 1
                rows += [dict(race_id=f"{venue}{surface}{dist}{season}_{r}", season=season, venue=venue, surface=surface,
                              distance=float(dist), draw=float(g), place=float(p), field=field, won=float(p == 1))
                         for g, p in zip(gates, place)]
    return pd.DataFrame(rows)


def test_the_share_is_counted_pair_by_pair() -> None:
    # gates 1..8; pairs six or more apart: (1,7) (1,8) (2,8). Gate 1 ran 3rd, 2 ran 4th, 7 won, 8 ran 5th
    r = gate_season.pairs(_race([3, 4, 2, 6, 7, 8, 1, 5]))
    assert r[["inside", "pairs"]].iloc[0].tolist() == [2.0, 3]


def test_a_scratching_closes_the_gap_it_leaves_and_a_dead_heat_is_half() -> None:
    # gates 1, 2, 4..9: with 3 out they stood 1..8, so gate 1 met 8 and 9, and gate 2 met 9
    r = gate_season.pairs(_race([3, 4, 2, 6, 7, 8, 3, 5], draws=[1, 2, 4, 5, 6, 7, 8, 9]))
    assert r[["inside", "pairs"]].iloc[0].tolist() == [2.5, 3]      # 1 level with 8, ahead of 9; 2 ahead of 9


def test_a_field_too_small_for_such_a_pair_is_not_a_race_here() -> None:
    assert len(gate_season.pairs(_race([1, 2, 3, 4, 5, 6]))) == 0


def test_the_straight_is_a_track_of_its_own() -> None:
    assert gate_season.track_of("ST", "Turf", 1000.0) == "ST straight"
    assert gate_season.track_of("ST", "Turf", 1200) == "ST Turf"
    assert gate_season.track_of("HV", "Turf", 1000) == "HV Turf"
    assert gate_season.track_of("ST", "AWT", 1200) == "ST AWT"


def test_a_season_starts_in_august_and_is_named_by_its_two_years() -> None:
    assert gate_season.season_of("2026-12-31") == 2026 and gate_season.season_of("2027-01-01") == 2026
    assert gate_season.season_of("2027-07-15") == 2026 and gate_season.season_of("2027-08-30") == 2027
    assert gate_season.season_label(2026) == "2026/27" and gate_season.season_label(2099) == "2099/00"


@pytest.mark.parametrize("share, races, said", [
    (0.60, 143, "same"), (0.56, 143, "maybe less"), (0.54, 143, "less"), (0.64, 143, "maybe more"),
    (0.66, 143, "more"), (0.40, 39, "few")])
def test_what_may_be_said_of_a_gap(share: float, races: int, said: str) -> None:
    usual = dict(share=0.60, se=0.004, races=2262)
    assert gate_season.read(dict(share=share, se=0.017, races=races), usual)[1] == said


def test_a_season_without_the_usual_edge_is_read_at_its_own_track_and_no_other() -> None:
    years = range(2021, 2026)
    d = _archive({("HV", "Turf", 1200): {**{s: 0.35 for s in years}, 2026: 0.0},
                  ("ST", "Turf", 1400): {**{s: 0.25 for s in years}, 2026: 0.25},
                  ("ST", "Turf", 1000): {**{s: -0.25 for s in years}, 2026: 0.4}})
    got = gate_season.facts(d)
    assert (got["season"], got["label"], got["first"], got["last"]) == (2026, "2026/27", "2021/22", "2025/26")
    hv, st, straight = (got["tracks"][k] for k in ("HV Turf", "ST Turf", "ST straight"))
    assert hv["read"] == "less" and hv["z"] < -3 and hv["now"]["races"] == 160 and hv["usual"]["seasons"] == 5
    assert hv["usual"]["share"] > 0.6 and hv["now"]["share"] == pytest.approx(0.5, abs=0.05)
    assert hv["usual"]["lowest"] <= hv["usual"]["share"] <= hv["usual"]["highest"]
    assert st["read"] == "same"                                       # it kept its edge
    assert straight["read"] == "few" and straight["z"] is None        # 12 races: counted, not read
    assert straight["usual"]["share"] < 0.5                           # low gates do worse there, and stay out of ST Turf
    low, wide = hv["usual"]["gates"][0], hv["usual"]["gates"][3]
    assert (low["lo"], low["hi"], wide["lo"], wide["hi"]) == (1, 3, 10, 14)
    assert low["win"] > wide["win"] and low["place"] > wide["place"] and low["runs"] == 5 * 160 * 3
    assert got["trips"]["HV_Turf_1200"]["now"] == hv["now"]           # one trip here, so the track's own numbers


def test_a_first_season_has_nothing_to_stand_beside() -> None:
    assert gate_season.facts(_archive({("HV", "Turf", 1200): {2026: 0.3}}))["tracks"] == {}


def test_the_page_gets_the_races_own_track_and_nothing_from_another_season() -> None:
    rec = dict(gate=dict(season=2026, label="2026/27", first="2019/20", last="2025/26", gap=6, min_races=40,
                         tracks={"HV Turf": dict(read="less"), "ST Turf": dict(read="same")},
                         trips={"HV_Turf_1200": dict(now=dict(races=66), usual=dict(races=992))}))
    hv = dict(venue="HV", surface="Turf", distance=1200, template_key="HV_Turf_1200")
    got = shape_sim._gate(rec, hv, "2026-12-29")
    assert got["read"] == "less" and got["track"] == "HV Turf" and got["trip"]["now"]["races"] == 66 and got["label"] == "2026/27"
    assert shape_sim._gate(rec, dict(hv, venue="ST", template_key="ST_Turf_1200"), "2027-01-01")["trip"] is None
    assert shape_sim._gate(rec, hv, "2026-05-06") is None             # last season's race: "this season" is not its season
    assert shape_sim._gate(rec, dict(hv, venue="ST", distance=1000), "2026-12-29") is None      # no such track on record
    assert shape_sim._gate({}, hv, "2026-12-29") is None              # a record fitted before it
