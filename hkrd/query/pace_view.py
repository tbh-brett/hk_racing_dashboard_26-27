"""The Form Guide's pace map: where each runner should settle, how fast the field says the race
will be run, and what each type of horse has done when a race was run each way.

Three readings, kept apart because they are three different claims:

  settle    where the runner is expected at the first call: the shape model's prediction
            (`runner_shape`, scored for every card) where it has one, the horse's own habit
            (derive/pace_profile) where it has not -- the two are on the same 0-1 scale. On
            1,479 live runners the shape model named the third a horse settled in 59% of the
            time, its habit 52%.
  odds      the chance of a Fast, Even or Slow race from the field on paper (model/pace_view),
            with how often a call that strong came true. Weak, and said to be.
  fit       win and place against the final price for the runner's third of the field under
            each pace, measured AFTER the fact on every settled race since 2019. A reader can
            presume a pace and see who it suits; the page never presumes one for him.

  shape     the same order drawn bird's-eye (model/race_shape): lengths behind the leader once
            the field has settled and 400 m from home, spaced by real races of the course and trip
            under the pace the reader chooses, each runner in the lane the shape model expects,
            rounded to rail / one off / wide. After the race, the official calls at the same two
            marks and the lanes HKJC's comments state, beside it.

Every figure is from `pace_view_record` (jobs/fit_pace_view), the simulation's tables and the
runners' own records; no model is fitted in a request.
"""
from __future__ import annotations

from typing import Any

import pandas as pd

from hkrd.derive import pace_profile
from hkrd.model import aerial_lane
from hkrd.model import pace_view as pv
from hkrd.model import race_shape as rs
from hkrd.store import aerial as aerial_store
from hkrd.store import pace_view as store
from hkrd.store.coerce import parse_running_positions, parse_section_times
from hkrd.store.connect import Connection, db_file, get_conn

__all__ = ["race_view", "MIN_FINISH_CELL"]

# A third-by-finish cell is quoted only on this many runs; below it the third's own figure stands.
MIN_FINISH_CELL = 1000
# metres: an aerial panel this close to a frame's mark gives that frame's lane (410 m for 400 m out)
AERIAL_NEAR = 60

_RUNS = """
WITH mine AS (
  SELECT race_date, race_no, horse_no, horse_name, running_positions FROM runners
   WHERE horse_name IN ({names}) AND race_date < ?
     AND (place_code IS NULL OR place_code NOT LIKE 'W%')
), starters AS (
  SELECT r.race_date, r.race_no, count(*) AS field
    FROM runners r JOIN (SELECT DISTINCT race_date, race_no FROM mine) m USING (race_date, race_no)
   WHERE r.place_code IS NULL OR r.place_code NOT LIKE 'W%'
   GROUP BY r.race_date, r.race_no
)
SELECT m.horse_name, m.race_date, m.race_no, m.running_positions, s.field, p.early_dev, p.late_dev
  FROM mine m JOIN starters s USING (race_date, race_no)
  LEFT JOIN runner_pace p USING (race_date, race_no, horse_no)
 WHERE EXISTS (SELECT 1 FROM runners x WHERE x.race_date = m.race_date
                  AND x.race_no = m.race_no AND x.place IS NOT NULL)
 ORDER BY m.horse_name, m.race_date DESC, m.race_no DESC
"""

_cache: dict[tuple[str, str], dict[str, Any]] = {}
_tables: dict[tuple[str, str], dict[str, Any]] = {}
_boosters: dict[tuple[str, str, str], Any] = {}


def _record(conn: Connection) -> dict[str, Any] | None:
    """The newest record, read once per fit rather than once per request."""
    row = conn.execute("SELECT fitted_at FROM pace_view_record ORDER BY fitted_at DESC LIMIT 1").fetchone()
    if row is None:
        return None
    key = (db_file(conn), row[0])
    if key not in _cache:
        _cache.clear()
        _cache[key] = store.latest_record(conn)
    return _cache[key]


def _curves(conn: Connection, date: str, race: dict[str, Any]) -> dict[str, Any] | None:
    """The course and trip's spacing under each pace, from the tables the card was simulated on.
    The tables are read once per set and each course's curves worked out once."""
    as_of = store.tables_as_of(conn, on_or_before=date)
    if as_of is None:
        return None
    key = (db_file(conn), as_of)
    if key not in _tables:
        _tables.clear()
        _tables[key] = {"templates": store.course_templates(conn, as_of=as_of), "curves": {}}
    tb = _tables[key]
    ck = f"{race['venue']}_{race['surface']}_{race['distance']}"
    if ck not in tb["curves"]:
        tb["curves"][ck] = rs.curves(tb["templates"].get(ck, []), race["distance"])
    cv = tb["curves"][ck]
    return None if cv is None else {**cv, "key": ck, "as_of": as_of}


def _lanes(conn: Connection, race: dict[str, Any], card: list[dict[str, Any]], shape: dict[int, dict[str, Any]],
           models: dict[str, dict[str, Any]]) -> dict[int, tuple[float | None, float | None]]:
    """Each scored runner's lane once settled and at the home turn, from the lane models learned on
    HKJC's aerial stills. The settled frame of a 1000 m race is 400 m out, the turn model's mark.
    {} without models, and on the Sha Tin straight, where there is no rail to count lanes from."""
    if not models or (race["venue"] == "ST" and race["surface"] == "Turf" and race["distance"] == 1000):
        return {}
    keys = ("pred_early", "p_lead", "exp_lane", "p_nocover")
    rows = [dict(race_date=race["race_date"], race_no=race["race_no"], horse_no=r["horse_no"], draw=r["draw"],
                 venue=race["venue"], distance=race["distance"], **{k: shape[r["horse_no"]][k] for k in keys})
            for r in card if r["horse_no"] in shape and all(shape[r["horse_no"]][k] is not None for k in keys[:3])]
    if not rows:
        return {}
    f = aerial_lane.features(pd.DataFrame(rows))
    out: dict[str, Any] = {}
    for col, frame in (("settle", "settle" if race["distance"] > 1000 else "turn"), ("turn", "turn")):
        m = models.get(frame)
        if m is None:
            continue
        key = (db_file(conn), m["fitted_at"], frame)
        if key not in _boosters:
            for k in [k for k in _boosters if k[:2] != key[:2]]:
                del _boosters[k]
            _boosters[key] = aerial_lane.booster(m["model_text"])
        out[col] = aerial_lane.predict(_boosters[key], f)
    return {int(h): (float(out["settle"][i]) if "settle" in out else None, float(out["turn"][i]) if "turn" in out else None)
            for i, h in enumerate(f.horse_no)}


def _shape(race: dict[str, Any], cv: dict[str, Any] | None, card: list[dict[str, Any]],
           aerial_rows: list[dict[str, Any]], learned: dict[int, tuple[float | None, float | None]],
           lane_models: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """The bird's-eye frames and every runner's spot in them, predicted and, once run, actual."""
    if cv is None:
        return None
    frames = [{"name": "settle", "label": f"{cv['marks']['settle_m']} m from the start"}]
    if cv["marks"]["turn"] is not None and rs.has_turn(race["venue"], race["surface"], race["distance"]):
        frames.append({"name": "turn", "label": "400 m from home"})
    placed = [r for r in card if r.get("settle_rank")]
    ran = [r for r in card if len(r["calls"]) == cv["n_marks"]]
    secs = {r["horse_no"]: parse_section_times(r.get("section_times")) for r in ran}
    secs = {no: s for no, s in secs.items() if len(s) == cv["n_marks"]}
    metres = {"settle": cv["marks"]["settle_m"], "turn": race["distance"] - rs.SECTION}
    real = {f["name"]: rs.gaps(secs, cv["marks"][f["name"]], metres[f["name"]]) for f in frames}
    metres_out = {k: race["distance"] - v for k, v in metres.items()}
    # an aerial panel within AERIAL_NEAR metres of a frame's mark stands for it
    aerial = {}
    for p in aerial_rows:
        for k, m in metres_out.items():
            if abs(p["to_finish_m"] - m) <= AERIAL_NEAR and p["lane"] is not None:
                aerial[(p["horse_no"], m)] = p["lane"]
    for r in card:
        sh = rs.share(r["settle_rank"], len(placed)) if r.get("settle_rank") else None
        way = r.get("way") or {}
        lp = learned.get(r["horse_no"]) or (None, None)
        out: dict[str, Any] = {
            "share": None if sh is None else round(sh, 3),
            # the lane models learned on the aerial stills where they have scored the runner; the
            # comment-trained lane and the round/through rule where they have not
            "row": aerial_lane.lane_row(lp[0]) if lp[0] is not None else rs.row(r.get("exp_lane")),
            "turn_row": (aerial_lane.lane_row(lp[1]) if lp[1] is not None
                         else rs.turn_row(r.get("exp_lane"), sh, way.get("round"), way.get("through"))),
            "lanes": ({"settle": None if lp[0] is None else round(lp[0], 2), "turn": None if lp[1] is None else round(lp[1], 2)}
                      if lp != (None, None) else None),
            "way": ({k: round(v, 3) for k, v in way.items() if v is not None} or None) if way else None,
            "exp_lane": None if r.get("exp_lane") is None else round(r["exp_lane"], 2),
            "run": None}
        if r in ran:
            out["run"] = {}
            for f in frames:
                # the lane HKJC's aerial still shows at this point where one covers it, else the comment's
                seen = aerial.get((r["horse_no"], metres_out[f["name"]]))
                said = r.get(f"lane_{f['name']}")
                out["run"][f["name"]] = {
                    "share": round(rs.share(r["calls"][cv["marks"][f["name"]]], len(ran)), 3),
                    "lengths": real[f["name"]].get(r["horse_no"]),
                    "row": rs.row(seen if seen is not None else said),
                    "lane_from": "aerial" if seen is not None else "comment" if said is not None else None}
        r["shape"] = out
    return {"version": rs.VERSION, "key": cv["key"], "tables_as_of": cv["as_of"], "frames": frames,
            "lengths": {f["name"]: cv["lengths"][f["name"]] for f in frames}, "races": cv["races"],
            "lane_model": ({"version": next(iter(lane_models.values()))["version"],
                            "fitted_at": max(m["fitted_at"] for m in lane_models.values()),
                            "record": {k: m["record"] for k, m in lane_models.items()}} if lane_models else None)}


def _profiles(conn: Connection, names: list[str], date: str) -> dict[str, dict[str, Any]]:
    if not names:
        return {}
    runs: dict[str, list[dict]] = {n: [] for n in names}
    sql = _RUNS.format(names=",".join("?" for _ in names))
    for r in conn.execute(sql, (*names, date)):
        calls = parse_running_positions(r["running_positions"])
        runs[r["horse_name"]].append({
            "first_call": calls[0] if calls else None,
            "field": r["field"], "early_dev": r["early_dev"], "late_dev": r["late_dev"]})
    return {n: pace_profile.profile(rs[:pace_profile.RATE_RUNS]) for n, rs in runs.items()}


def _cell(rec: dict[str, Any], third: str | None, scenario: str, finish: str | None = None
          ) -> dict[str, Any] | None:
    for c in rec["cells"]:
        if c["third"] == third and c["scenario"] == scenario and c["finish"] == finish:
            return c
    return None


def _fit(rec: dict[str, Any], third: str | None, finish: str | None, odds: dict[str, float]
         ) -> dict[str, Any] | None:
    """The runner's type under each pace, and weighted by the field's own odds."""
    if third is None:
        return None
    out: dict[str, Any] = {}
    for s in pv.SCENARIOS:
        c = _cell(rec, third, s)
        f = _cell(rec, third, s, finish) if finish else None
        out[s] = {"win": c["win"]["ae"], "place": c["place"]["ae"], "n": c["n"],
                  "win_range": [c["win"]["lo"], c["win"]["hi"]], "halves": c["halves"],
                  "finish": ({"win": f["win"]["ae"], "place": f["place"]["ae"], "n": f["n"]}
                             if f and f["n"] >= MIN_FINISH_CELL else None)} if c else None
    if all(out[s] for s in pv.SCENARIOS):
        out["projected"] = {k: round(sum(odds[s] * out[s][k] for s in pv.SCENARIOS), 3)
                            for k in ("win", "place")}
    return out


def _summary(rec: dict[str, Any]) -> dict[str, Any]:
    """Every third under each pace, for the panel's one-line reading."""
    out: dict[str, Any] = {}
    for s in pv.SCENARIOS:
        out[s] = {}
        for t in pv.THIRDS:
            c = _cell(rec, t, s)
            out[s][t] = {"win": c["win"]["ae"], "place": c["place"]["ae"], "n": c["n"]} if c else None
    return out


def race_view(date: str, race_no: int, *, conn: Connection | None = None) -> dict[str, Any] | None:
    """One race's pace map. None when the race is not stored."""
    own = conn is None
    conn = conn or get_conn()
    try:
        race = conn.execute("SELECT race_date, race_no, venue, surface, distance, race_class, going "
                            "FROM races WHERE race_date = ? AND race_no = ?", (date, race_no)).fetchone()
        if race is None:
            return None
        race = dict(race)
        card = [dict(r) for r in conn.execute(
            "SELECT horse_no, horse_name, draw, running_positions, section_times FROM runners "
            "WHERE race_date = ? AND race_no = ? "
            "AND (place_code IS NULL OR place_code NOT LIKE 'W%') ORDER BY horse_no", (date, race_no))]
        shape = {r["horse_no"]: dict(r) for r in conn.execute(
            "SELECT horse_no, pred_early, p_lead, exp_lane, p_nocover, model_version FROM runner_shape "
            "WHERE race_date = ? AND race_no = ?", (date, race_no))}
        profiles = _profiles(conn, [r["horse_name"] for r in card], date)
        measured = conn.execute("SELECT band, early_dev_400 FROM race_tempo WHERE race_date = ? "
                                "AND race_no = ?", (date, race_no)).fetchone()
        rec = _record(conn)
        lanes = {r["horse_no"]: dict(r) for r in conn.execute(
            "SELECT horse_no, lane_settle, lane_turn FROM runner_trip WHERE race_date = ? AND race_no = ?",
            (date, race_no))}
        cv = _curves(conn, date, race)
        ways = store.sim_runs(conn, date, race_no)
        aerial_rows = aerial_store.positions(conn, date, race_no)
        lane_models = aerial_store.latest_lane_models(conn)
        learned = _lanes(conn, race, card, shape, lane_models)
    finally:
        if own:
            conn.close()

    # Where each runner settles: the shape model's share of the field ahead, else its habit's.
    for r in card:
        s, p = shape.get(r["horse_no"]), profiles.get(r["horse_name"]) or {}
        if s and s["pred_early"] is not None:
            r["settle"], r["source"], r["p_lead"] = s["pred_early"], "shape", s["p_lead"]
        elif p.get("early_share") is not None:
            r["settle"], r["source"], r["p_lead"] = p["early_share"], "habit", None
        else:
            r["settle"], r["source"], r["p_lead"] = None, None, None
        r["profile"] = p
        r["exp_lane"] = s["exp_lane"] if s else None
        r["calls"] = parse_running_positions(r["running_positions"])
        r.update({k: (lanes.get(r["horse_no"]) or {}).get(k) for k in ("lane_settle", "lane_turn")})
        r["way"] = ways.get(r["horse_no"])
    placed = sorted((r for r in card if r["settle"] is not None), key=lambda r: (r["settle"], r["horse_no"]))
    for i, r in enumerate(placed):
        r["settle_rank"] = i + 1
        r["third"] = pv.third_of((i + 1) / len(placed))

    shape_view = _shape(race, cv, card, aerial_rows, learned, lane_models)
    feats = pv.race_features([r["profile"] for r in card], race)
    odds = pv.scenario_odds(rec["projection"], feats) if rec else None
    runners = []
    for r in card:
        third = r.get("third")
        runners.append({
            "horse_no": r["horse_no"], "horse_name": r["horse_name"], "draw": r["draw"],
            "settle": None if r["settle"] is None else round(r["settle"], 3),
            "settle_rank": r.get("settle_rank"), "third": third, "source": r["source"],
            "p_lead": None if r["p_lead"] is None else round(r["p_lead"], 3),
            "profile": r["profile"], "shape": r.get("shape"),
            # The cells were measured on horses with a running habit to rank by. One with no run
            # on record can still be placed by the shape model, but reading its third's figures
            # onto it would be an extrapolation the archive never tested.
            "fit": (_fit(rec, third, r["profile"].get("finish"), odds)
                    if rec and odds and r["profile"].get("early_share") is not None else None),
        })

    call = max(pv.SCENARIOS, key=lambda s: odds[s]) if odds else None
    pr = rec["projection_record"] if rec else None
    return {
        "race_date": date, "race_no": race_no, "field": len(card),
        "venue": race["venue"], "distance": race["distance"], "going": race["going"],
        "odds": odds, "call": call,
        # How often a call this strong came true, quoted only when the call is strong.
        "call_record": (pr[call]["strong"] if pr and call and odds[call] >= pv.STRONG else None),
        "measured": ({"scenario": pv.scenario_of(measured["band"]), "band": measured["band"],
                      "reading": measured["early_dev_400"]} if measured else None),
        "runners": runners,
        "unplaced": [r["horse_name"] for r in card if r["settle"] is None],
        "summary": _summary(rec) if rec else None,
        "record": ({"fitted_at": rec["fitted_at"], "through": rec["through"], "version": rec["version"],
                    "runs": rec["runs"], "races": rec["races"], "called_right": pr["called_right"],
                    "chance": pr["chance"], "from_season": pr["from_season"], "tested_races": pr["races"],
                    "strong": pv.STRONG} if rec else None),
        "shape_version": next(iter(shape.values()))["model_version"] if shape else None,
        "shape": shape_view,
    }
