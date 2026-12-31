"""The pre-race speed map — one gate ladder per race.

Reads two tables the jobs fill and computes nothing. `runner_projection`
(`jobs/project_card`) holds the gate, the habitual style and how quickly the
horse usually gets away; WHERE IT SETTLES AND WHETHER IT LEADS is the pace
model's answer, through `query/lead`, the one every other page reads. The formula
in `derive/settle` that drew this until 31 Dec 2026 is still written there: it is
the yardstick the pace model's record is kept against, and no page shows it.

TWO NUMBERS THAT LOOK ALIKE AND ARE NOT. `bar` is how quickly the horse
habitually GETS AWAY -- the ESZ trait, as a within-race rank. `settle_rank` is
where it is expected to BE at the first call, in today's field from today's gate.
A horse can be quick away and still settle midfield from gate 14. The page draws
them as different things for that reason.

ABSENT RUNNERS ARE RETURNED, NOT DROPPED. A horse with no answer comes back with
`settle: None` and a `reason`, and one with no early sectionals with no bar and an
`away_reason`. A zero in either would be a claim about a horse we know nothing
about. A card older than the pace model says so once, for the race, and is not
given the old formula's answer instead.
"""
from __future__ import annotations

from typing import Any

from hkrd.model import sarr
from hkrd.query import lead
from hkrd.store.connect import Connection, get_conn

__all__ = ["speed_map", "meeting_speed_map"]

_SQL = """
SELECT p.race_no, p.horse_no, n.horse_name, n.draw, n.jockey, n.trainer, n.place_code,
       p.esz, p.esz_rank, p.draw_score, p.style, p.n_prior, p.field_size
FROM runner_projection p
JOIN runners n ON n.race_date = p.race_date
              AND n.race_no  = p.race_no
              AND n.horse_no = p.horse_no
WHERE p.race_date = ?{race_clause}
ORDER BY p.race_no, n.draw IS NULL, n.draw, p.horse_no
"""


def _away_reason(row: dict[str, Any]) -> str | None:
    """Why this runner has no early-speed bar. None when it has one.

    The threshold is `sarr.MIN_PRIOR` and not a literal, because the job that
    wrote the NULL applies the same constant: a 2 here once made this sentence a
    second opinion about a decision taken in `jobs/project_card`.
    """
    if row["esz_rank"] is not None:
        return None
    if (row["n_prior"] or 0) < sarr.MIN_PRIOR:
        return f"fewer than {sarr.MIN_PRIOR} prior runs"
    return "no early-sectional history"


def _reason(row: dict[str, Any]) -> str:
    """Why the pace model has no answer for a runner of a race it has scored."""
    if (row["place_code"] or "").startswith("W"):
        return "scratched"
    if row["draw"] is None:
        return "no gate declared"
    return "not scored yet"


def _runner(row: dict[str, Any], race: dict[str, Any] | None) -> dict[str, Any]:
    at = race["settle"].get(row["horse_no"]) if race else None
    return {
        "horse_no": row["horse_no"],
        "horse_name": row["horse_name"],
        "draw": row["draw"],
        "jockey": row["jockey"],
        "trainer": row["trainer"],
        # What it usually does: history, and no part of the answer beside it.
        "style": row["style"],
        "esz": round(row["esz"], 4) if row["esz"] is not None else None,
        # 0 = quickest away. The bar length on the page.
        "esz_rank": round(row["esz_rank"], 4) if row["esz_rank"] is not None else None,
        "away_reason": _away_reason(row),
        "draw_score": round(row["draw_score"], 4) if row["draw_score"] is not None else None,
        "settle": at["settle"] if at else None,
        "settle_rank": at["rank"] if at else None,
        "third": at["third"] if at else None,
        "lead_pct": at["pct"] if at else None,
        "n_prior": row["n_prior"],
        "reason": _reason(row) if race and not at else None,
    }


def speed_map(date: str, race_no: int, *,
              conn: Connection | None = None) -> dict[str, Any]:
    """One race's gate ladder, innermost gate first."""
    out = meeting_speed_map(date, race_no=race_no, conn=conn)
    races = out["races"]
    return races[0] if races else {"race_no": race_no, "runners": [], "scored": False,
                                   "likely": [], "clear": None,
                                   "unprojected": [], "field_size": 0}


def meeting_speed_map(date: str, *, race_no: int | None = None,
                      conn: Connection | None = None) -> dict[str, Any]:
    """Every race on the card, or one of them."""
    own = conn is None
    conn = conn or get_conn()
    try:
        clause = " AND p.race_no = ?" if race_no is not None else ""
        params: tuple = (date, race_no) if race_no is not None else (date,)
        rows = [dict(r) for r in conn.execute(_SQL.format(race_clause=clause), params)]
        pace, rec = lead.meeting(conn, date), lead.record(conn)
    finally:
        if own:
            conn.close()

    by_race: dict[int, list[dict[str, Any]]] = {}
    for r in rows:
        by_race.setdefault(r["race_no"], []).append(r)

    races: list[dict[str, Any]] = []
    for rno, group in by_race.items():
        race = pace.get(rno)
        runners = [_runner(r, race) for r in group]
        races.append({
            "race_no": rno,
            "field_size": group[0]["field_size"],
            "scored": race is not None,
            "likely": race["likely"][:3] if race else [],
            "clear": race["clear"] if race else None,
            "runners": runners,
            # Named, not counted -- the page prints these under the ladder.
            "unprojected": [{"horse_no": r["horse_no"],
                             "horse_name": r["horse_name"],
                             "draw": r["draw"],
                             "reason": r["reason"]}
                            for r in runners if r["reason"]],
            "projected": sum(r["settle"] is not None for r in runners),
        })

    return {
        "race_date": date,
        "races": races,
        "pace_model": next((r["version"] for r in pace.values()), None),
        "scored_from": lead.SCORED_FROM,
        # How far off it runs and how often its first choice led, this season so
        # far. The page turns the first into positions for the race in view.
        "record": rec,
    }
