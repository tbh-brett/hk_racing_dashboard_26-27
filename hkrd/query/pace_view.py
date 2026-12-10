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

Every figure is from `pace_view_record` (jobs/fit_pace_view) and the runners' own records; no
model is fitted in a request.
"""
from __future__ import annotations

from typing import Any

from hkrd.derive import pace_profile
from hkrd.model import pace_view as pv
from hkrd.store import pace_view as store
from hkrd.store.coerce import parse_running_positions
from hkrd.store.connect import Connection, db_file, get_conn

__all__ = ["race_view", "MIN_FINISH_CELL"]

# A third-by-finish cell is quoted only on this many runs; below it the third's own figure stands.
MIN_FINISH_CELL = 1000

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
            "SELECT horse_no, horse_name, draw FROM runners WHERE race_date = ? AND race_no = ? "
            "AND (place_code IS NULL OR place_code NOT LIKE 'W%') ORDER BY horse_no", (date, race_no))]
        shape = {r["horse_no"]: dict(r) for r in conn.execute(
            "SELECT horse_no, pred_early, p_lead, model_version FROM runner_shape "
            "WHERE race_date = ? AND race_no = ?", (date, race_no))}
        profiles = _profiles(conn, [r["horse_name"] for r in card], date)
        measured = conn.execute("SELECT band, early_dev_400 FROM race_tempo WHERE race_date = ? "
                                "AND race_no = ?", (date, race_no)).fetchone()
        rec = _record(conn)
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
    placed = sorted((r for r in card if r["settle"] is not None), key=lambda r: (r["settle"], r["horse_no"]))
    for i, r in enumerate(placed):
        r["settle_rank"] = i + 1
        r["third"] = pv.third_of((i + 1) / len(placed))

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
            "profile": r["profile"],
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
    }
