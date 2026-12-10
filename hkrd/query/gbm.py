"""The fundamental model as the pages read it: `runner_gbm` and `gbm_models`.

Race Day, the Briefing's Screen and Model Analysis all read here. Every chance
was computed when the card was scored (`jobs/score_gbm`); this module never
loads the model (gbm-SPEC §6), and adds only three things at read time:

- a race a horse has left since its score is renormalised over the runners
  still in it -- a scratched horse must not hold probability (§3); a race a
  standby has joined, on the number of the horse it replaced, shows nothing
  until it is scored again (`changed`);
- the flags (`model/gbm_flags`), at most two a runner, each with its measured
  record from the live model's walk-forward, never a typed number (§14.4);
- what was assumed: a body weight carried from the last run, the going.

It is on every page's path, so it reads plain rows: the pandas row loops it
began with were two fifths of the Briefing's time on 30 Sep 2026, and the live
model's record -- the same few hundred KB of JSON on every read -- is parsed
once per model rather than once per call.

THE GAP IS SHOWN, NEVER RECOMMENDED. Nothing here sorts or ranks by it, and
its note says what five seasons found: where the model is keener than the
price, the price has been right (§10, §14.5).
"""
from __future__ import annotations

import json
import math
from typing import Any

import numpy as np
import pandas as pd

from hkrd.derive.features import GROUPS, reads_trials, time_inputs
from hkrd.derive.probability import scale_place
from hkrd.model.gbm_flags import FLAGS, flags
from hkrd.model.gbm_unseen import UNSEEN
from hkrd.query import pools
from hkrd.store.connect import Connection, db_file, get_conn

__all__ = ["live", "scores", "changed", "race", "race_notes", "record", "version_fit",
           "unseen_records", "groups_of", "GROUPS", "MAX_FLAGS"]

MAX_FLAGS = 2
_FACTS = ["prep_run", "n_prior", "l1_place", "vs", "l1_vs", "l2_vs", "l3_vs", "hab_early",
          "n_leaders", "body_weight", "going"]

# Every runner on the card beside its scores, so a race can be checked whole:
# HKJC gives a standby the number of the horse it replaces, and a score read
# by number alone is the old horse's under the new one's name.
_SCORES = """
SELECT u.race_no, u.horse_no, u.horse_name, g.horse_name AS scored_name, g.p_win, g.p_place,
       g.contrib_json, g.facts_json, g.model_version, g.scored_at, c.p_win AS p_card,
       coalesce(u.place_code, '') LIKE 'W%' AS scratched
  FROM runners u
  LEFT JOIN runner_gbm g ON g.race_date = u.race_date AND g.race_no = u.race_no
       AND g.horse_no = u.horse_no AND g.stage = 'latest'
  LEFT JOIN runner_gbm c ON c.race_date = u.race_date AND c.race_no = u.race_no
       AND c.horse_no = u.horse_no AND c.stage = 'card' AND c.horse_name = u.horse_name
 WHERE u.race_date = ? {race}
 ORDER BY u.race_no, u.horse_no
"""


def _fields(date: str, race_no: int | None, conn: Connection) -> dict[int, list[dict]]:
    """Each race the model has scored: every runner on the card, scored or not."""
    by_race: dict[int, list[dict[str, Any]]] = {}
    for r in conn.execute(_SCORES.format(race="AND u.race_no = ?" if race_no else ""),
                          (date, race_no) if race_no else (date,)):
        by_race.setdefault(r["race_no"], []).append(dict(r))
    return {n: f for n, f in by_race.items() if any(r["p_win"] is not None for r in f)}


def _changed(field: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The runners still in a race that its scores were not made for: a
    standby on the number of the horse it replaced, or one with no score."""
    return [r for r in field if not r["scratched"] and r["scored_name"] != r["horse_name"]]


def changed(date: str, race_no: int, *, conn: Connection) -> list[dict[str, Any]]:
    """Why a race the model has scored shows no chances: its new runners."""
    field = _fields(date, race_no, conn).get(race_no, [])
    return [{"horse_no": r["horse_no"], "horse_name": r["horse_name"]} for r in _changed(field)]


# One entry: the promoted model of the database last asked about. Read-only
# for callers -- the same object goes to every one of them.
_LIVE: dict[tuple, dict[str, Any]] = {}


def live(conn: Connection) -> dict[str, Any] | None:
    """The promoted model: its version, dates and record (not its text).
    Parsed once per model; a refit, a promotion or a rebuilt record is a new
    key, and an in-memory database is never remembered."""
    head = conn.execute("SELECT version, promoted_at, created_at, length(record_json) AS n "
                        "FROM gbm_models WHERE promoted = 1").fetchone()
    if head is None:
        return None
    where = db_file(conn)
    key = (where, head["version"], head["promoted_at"], head["created_at"], head["n"])
    if where and key in _LIVE:
        return _LIVE[key]
    r = conn.execute("SELECT version, trained_through, promoted_at, rounds, params_json, "
                     "features_version, record_json FROM gbm_models WHERE promoted = 1"
                     ).fetchone()
    got = {"version": r["version"], "trained_through": r["trained_through"],
           "promoted_at": r["promoted_at"], "rounds": r["rounds"],
           "features_version": r["features_version"],
           "lightgbm": json.loads(r["params_json"]).get("lightgbm"),
           "record": json.loads(r["record_json"])}
    if where:
        _LIVE.clear()
        _LIVE[key] = got
    return got


def unseen_records(model: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """What each fact the model cannot see has been worth against it, from the
    live model's record (`model/gbm_unseen`). Empty for a record built before
    the table existed: the page then names the fact without a figure."""
    rows = (model or {}).get("record", {}).get("walk_forward", {}).get("unseen", [])
    return {r["fact"]: r for r in rows if r.get("fact") in UNSEEN}


def version_fit(conn: Connection, version: str | None) -> dict[str, Any]:
    """What the model that scored a meeting was trained through, and how
    often its top four held the winner walk-forward -- keyed as the Briefing
    has always read the Screen's (`screen` for the model's four)."""
    r = (conn.execute("SELECT trained_through, record_json FROM gbm_models WHERE version = ?",
                      (version,)).fetchone() if version else None)
    if r is None:
        return {"fitted": None, "top4_has_winner": None, "test_races": None}
    wf = json.loads(r["record_json"]).get("walk_forward", {})
    top4 = wf.get("top4_has_winner")
    return {"fitted": r["trained_through"], "test_races": wf.get("test_races"),
            "top4_has_winner": {"screen": top4["model"], "market": top4["market"]} if top4 else None}


def _flag_records(model: dict[str, Any] | None) -> dict[str, dict]:
    rows = ((model or {}).get("record", {}).get("walk_forward", {}).get("flags", []))
    return {r["flag"]: r for r in rows}


def _runner_flags(facts: list[dict[str, Any]], records: dict[str, dict]) -> list[list[dict]]:
    """Each runner's raised flags, at most two. The rules run once over the
    whole meeting (`model/gbm_flags`, the one definition the record measured);
    only the reading of the answer is per runner."""
    keys = list(FLAGS)
    raised = flags(pd.DataFrame(facts).reindex(columns=_FACTS)).to_numpy(dtype=bool)
    chip = {k: {"key": k, **FLAGS[k], "runs": records.get(k, {}).get("runs"),
                "model_ae": records.get(k, {}).get("model", {}).get("ae"),
                "price_ae": records.get(k, {}).get("price", {}).get("ae")} for k in keys}
    return [[dict(chip[k]) for k, on in zip(keys, row) if on][:MAX_FLAGS] for row in raised]


def scores(date: str, race_no: int | None = None, *,
           conn: Connection) -> dict[tuple[int, int], dict[str, Any]]:
    """Each runner still in its race: the model's win and place chance (as
    percentages), the first read when the card landed, the model's groups as
    "x vs this field", its flags and what was assumed. Empty when unscored.

    A race whose card has changed since its score -- a standby on the number
    of the horse it replaced -- is unscored until it is scored again: one
    runner's chance is the wrong horse's, and every other's was shared out
    against a field that is not the one running (`changed` names who)."""
    by_race = {n: [r for r in f if not r["scratched"]]
               for n, f in _fields(date, race_no, conn).items() if not _changed(f)}
    rows = [r for f in by_race.values() for r in f]
    if not rows:
        return {}
    for field in by_race.values():
        total = sum(r["p_win"] for r in field)
        place = [r["p_place"] for r in field]
        if abs(total - 1.0) > 1e-9:                   # someone came out after the score
            # the place chances made for this field, shared out again over the
            # runners left in it, none below its new win chance
            place = scale_place(np.array(place), np.array([r["p_win"] / total for r in field]),
                                places=3 if len(field) >= 7 else 2)
        for r, q in zip(field, place):
            r["p"], r["p_place_now"] = r["p_win"] / total, float(q)
    # A fact missing from a row leaves its flags unraised; it never voids the race.
    facts = [json.loads(r["facts_json"] or "{}") for r in rows]
    chips = _runner_flags(facts, _flag_records(live(conn)))
    out = {}
    for i, r in enumerate(rows):
        f = facts[i]
        assumed = []
        if f.get("body_weight") == "last run":
            assumed.append("body weight: last run's")
        elif f.get("body_weight") == "median":
            assumed.append("body weight: none on record, a debutant's median")
        out[(int(r["race_no"]), int(r["horse_no"]))] = {
            "horse_no": int(r["horse_no"]), "horse_name": r["horse_name"],
            "model_pct": round(100 * r["p"], 1),
            "place_pct": round(100 * float(r["p_place_now"]), 1),
            "card_pct": None if r["p_card"] is None else round(100 * r["p_card"], 1),
            "groups": {k: round(math.exp(v), 2)
                       for k, v in json.loads(r["contrib_json"] or "{}").items()},
            "flags": chips[i], "assumed": assumed,
            "going_assumed": f.get("going") == "assumed",
            "model_version": r["model_version"], "scored_at": r["scored_at"]}
    return out


def _draw_note(conn: Connection, date: str, race_no: int, model: dict | None) -> str | None:
    """The race-level note for the two courses whose draw the model gets wrong."""
    r = conn.execute("SELECT venue, surface, distance FROM races WHERE race_date = ? "
                     "AND race_no = ?", (date, race_no)).fetchone()
    if r is None or not model:
        return None
    course = {("HV", "Turf", 1200): "HV 1200", ("ST", "Turf", 1000): "ST 1000 straight"}.get(
        (r["venue"], r["surface"], r["distance"]))
    rows = [x for x in model["record"].get("walk_forward", {}).get("draw_courses", [])
            if x["course"] == course]
    if not rows:
        return None
    said = "; ".join(f"gates {x['gates']} won {x['won']} where the model expected "
                     f"{x['model']['expected_wins']:.0f} and the price "
                     f"{x['price']['expected_wins']:.0f}" for x in rows)
    return f"The model reads the draw here wrongly ({course}, five seasons): {said}."


def _changed_note(new: list[dict[str, Any]]) -> str | None:
    if not new:
        return None
    who = ", ".join(f"{r['horse_name']} at {r['horse_no']}" for r in new)
    return (f"The card changed after the model scored this race ({who}): "
            f"its chances are shown again once it is re-scored, within ten minutes.")


def race_notes(date: str, race_no: int, *, conn: Connection,
               got: dict | None = None) -> dict[str, Any]:
    """What the page says about the race as a whole: which model scored it and
    when, whether the going was assumed, the draw note for the two courses the
    model reads wrongly, and the GAP note -- all from tables and the record."""
    got = scores(date, race_no, conn=conn) if got is None else got
    first = next(iter(got.values()), {})
    model = live(conn)
    wf = model["record"].get("walk_forward", {}) if model else {}
    pooled = wf.get("pooled") or {}
    return {"version": first.get("model_version"), "scored_at": first.get("scored_at"),
            "going_assumed": bool(first.get("going_assumed")),
            "changed_note": None if got else _changed_note(changed(date, race_no, conn=conn)),
            "draw_note": _draw_note(conn, date, race_no, model),
            "gap_note": _gap_note(wf) if model else None,
            "r2": pooled.get("r2"), "r2_market": pooled.get("r2_base")}


def race(date: str, race_no: int, *, conn: Connection | None = None) -> dict[str, Any]:
    """One race for GET /api/model/gbm/{date}/{race_no}: the model beside the
    latest de-vigged market (none before prices exist) and the gap between."""
    own = conn is None
    conn = conn or get_conn()
    try:
        got = scores(date, race_no, conn=conn)
        market = {m["horse_no"]: m["win_pct"] for m in
                  pools.place_probabilities(date, race_no, conn=conn)["runners"]}
        runners = []
        for (_, no), x in sorted(got.items()):
            mkt = market.get(no)
            runners.append({**x, "market_pct": mkt,
                            "gap": None if mkt is None else round(x["model_pct"] - mkt, 1)})
        notes = race_notes(date, race_no, conn=conn, got=got)
        return {"race_date": date, "race_no": race_no, "model_version": notes["version"],
                "scored_at": notes["scored_at"], "going_assumed": notes["going_assumed"],
                "changed_note": notes["changed_note"],
                "draw_note": notes["draw_note"], "gap_note": notes["gap_note"],
                "runners": runners}
    finally:
        if own:
            conn.close()


def _gap_note(wf: dict[str, Any]) -> str | None:
    named = wf.get("gap_named") or {}
    a, b = named.get("model_1_5x_price"), named.get("market_15_model_two_thirds")
    if not a or not b:
        return None
    return (f"Horses the model rates at 1.5x the price or more won {a['won']:,} where the "
            f"price expected {a['price']['expected_wins']:,.0f} (A/E {a['price']['ae']:.2f}). "
            f"Horses the market backs to 15%+ that the model marks down by a third won "
            f"{b['won']:,} where the price expected {b['price']['expected_wins']:,.0f} "
            f"(A/E {b['price']['ae']:.2f}). A gap is a question about what the market "
            f"knows, not a bet.")


def groups_of(model: dict[str, Any] | None) -> list[str]:
    """The factor groups a fitted model speaks in: every group, less trials for
    a model fitted before gbm-1.1 read them. No model yet: today's recipe's."""
    if model is None:
        return list(GROUPS)
    reads = reads_trials(model.get("features_version"))
    return [g for g in GROUPS if reads or g != "trials"]


def record(*, conn: Connection | None = None) -> dict[str, Any] | None:
    """GET /api/model/gbm/record: what the live model has earned, which fit is
    live, and what the gate said about the newest fit. None before the first."""
    own = conn is None
    conn = conn or get_conn()
    try:
        model = live(conn)
        if model is None:
            return None
        newest = conn.execute("SELECT version, created_at, promoted, record_json FROM "
                              "gbm_models ORDER BY created_at DESC LIMIT 1").fetchone()
        wf = model["record"].get("walk_forward", {})
        return {"live": {k: model[k] for k in ("version", "trained_through", "promoted_at",
                                               "rounds", "features_version", "lightgbm")},
                "last_fit": {"version": newest["version"], "created_at": newest["created_at"],
                             "promoted": bool(newest["promoted"]),
                             "gate": json.loads(newest["record_json"]).get("gate")},
                "walk_forward": wf, "meetings": model["record"].get("meetings", []),
                "gap_note": _gap_note(wf), "groups": groups_of(model),
                "time_inputs": time_inputs(model.get("features_version")),
                "flags": FLAGS}
    finally:
        if own:
            conn.close()
