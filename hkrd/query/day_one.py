"""One bet a day: the horse, what is on it, and how the rule is doing.

Asked for on 2026-12-30 (docs/one-a-day.md has the measurements). The rule:

  1. before the day's first race he TAKES on the desk every horse he would make
     his main horse;
  2. the ones the model has fourth or lower are left out;
  3. the likeliest winner of the rest, by the model, is the day's one bet, to
     place, at a stake set before the first race.

HE CHOOSES AND THE MODEL CUTS; NEITHER DOES IT ALONE. Over the 24 meetings from
1 Oct to 29 Dec 2026 the rule's horse placed 18 times where the price expected
12.3. The model's strongest runner of each day, without him, placed 16 and lost
18c in the dollar, and his own horses outside its top three placed 23 of 105
where the price expected 26.

THE LIST CLOSES WITH THE FIRST RACE. It is stored (`day_list`) with the model's
figures as he saw them, so what is scored is what was knowable then. "Gone" is
HKJC shutting the pool or a result, never the clock (`store/tips.races_gone_off`).

A HORSE WITHDRAWN AFTER THAT PASSES THE BET DOWN to the next on the list. The
record cannot know when he heard of it, so it takes the next one even if its
race had been run by then; the choice never looks at a result.

THE RECORD STARTS AT `START`. The meetings before it are where the rule was
found, so they are quoted (`FOUND`) and never counted.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from hkrd.derive.probability import actual_over_expected
from hkrd.query import banker_review, review_record, suggest, ticket_ledger
from hkrd.query.ticket_build import MODEL_TOP
from hkrd.store.connect import Connection, get_conn
from hkrd.store.tips import races_gone_off

__all__ = ["START", "STAKE", "FOUND", "to_list", "today", "score"]

START = "2027-01-01"
# What he usually puts on a race. Used until he sets one.
STAKE = 120.0
FOUND = {"from": "2026-10-01", "to": "2026-12-29", "days": 24, "placed": 18,
         "expected": 12.3, "per_dollar": 1.24}
_END = "9999-12-31"


def to_list(conn: Connection, date: str) -> list[dict[str, Any]]:
    """The horses he has taken that the model has in its top three, as his
    decisions and the model's scores stand now. Kelvin's tickets are not his bet."""
    reads = suggest.form_reads(conn, date)
    out = []
    for r in conn.execute(
            "SELECT d.race_no, d.banker_no, u.horse_name FROM ticket_decision d "
            "JOIN runners u ON u.race_date = d.race_date AND u.race_no = d.race_no "
            " AND u.horse_no = d.banker_no "
            "WHERE d.race_date = ? AND d.late = 0 AND d.decision IN ('accepted', 'edited') "
            " AND lower(coalesce(d.account, 'brett')) <> 'kelvin' "
            " AND coalesce(u.place_code, '') NOT LIKE 'W%' ORDER BY 1, 2", (date,)):
        k = (r["race_no"], r["banker_no"])
        rank = reads["rank"].get(k)
        if rank is not None and rank <= MODEL_TOP:
            out.append({"race_no": k[0], "horse_no": k[1], "horse_name": r["horse_name"],
                        "p_win": reads["win"][k], "p_place": reads["place"].get(k),
                        "model_rank": rank})
    return out


def _listed(conn: Connection, date_from: str, date_to: str) -> dict[str, list[dict[str, Any]]]:
    """Each day's list, the likeliest winner first, with how each horse ran."""
    days: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in conn.execute(
            "SELECT l.*, a.off_time, u.place, u.win_odds, "
            " (u.horse_name IS NULL OR u.horse_name <> l.horse_name "
            "  OR coalesce(u.place_code, '') LIKE 'W%') AS withdrawn "
            "FROM day_list l JOIN races a ON a.race_date = l.race_date AND a.race_no = l.race_no "
            "LEFT JOIN runners u ON u.race_date = l.race_date AND u.race_no = l.race_no "
            " AND u.horse_no = l.horse_no WHERE l.race_date BETWEEN ? AND ? "
            "ORDER BY l.race_date, l.p_win DESC, l.race_no, l.horse_no", (date_from, date_to)):
        days[r["race_date"]].append({**dict(r), "withdrawn": bool(r["withdrawn"])})
    return days


def _one(listed: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next((r for r in listed if not r["withdrawn"]), None)


def _settle(conn: Connection, ones: list[dict[str, Any]]) -> None:
    """Mark each day's one with what a dollar to place came back as: `paid` is
    None until its race has a result and, where it placed, its dividend."""
    if not ones:
        return
    span = (min(r["race_date"] for r in ones), max(r["race_date"] for r in ones))
    ran = {tuple(r) for r in conn.execute(
        "SELECT DISTINCT race_date, race_no FROM runners WHERE race_date BETWEEN ? AND ? "
        "AND place IS NOT NULL", span)}
    pays: dict[tuple, dict[str, float]] = defaultdict(dict)
    for r in conn.execute(
            "SELECT race_date, race_no, combination, max(dividend_per_10) AS paid FROM dividends "
            "WHERE pool = 'PLACE' AND dividend_per_10 IS NOT NULL AND race_date BETWEEN ? AND ? "
            "GROUP BY 1, 2, 3", span):
        pays[(r["race_date"], r["race_no"])][str(r["combination"])] = r["paid"] / 10.0
    for o in ones:
        k = (o["race_date"], o["race_no"])
        o["ran"] = k in ran
        # A race whose dividends are not in yet cannot say a horse went unpaid.
        o["paid"] = pays[k].get(str(o["horse_no"]), 0.0) if o["ran"] and pays.get(k) else None


def _stake(conn: Connection, date: str) -> dict[str, Any]:
    row = conn.execute("SELECT race_date, stake FROM day_stake WHERE race_date <= ? "
                       "ORDER BY race_date DESC LIMIT 1", (date,)).fetchone()
    if row is None:
        return {"amount": STAKE, "source": "usual", "set_for": None}
    return {"amount": row["stake"], "set_for": row["race_date"],
            "source": "today" if row["race_date"] == date else "last"}


def today(date: str, *, conn: Connection | None = None) -> dict[str, Any]:
    """The day's one bet as it stands: the horse, the ones behind it, the stake,
    and whether the first race has closed the list."""
    own = conn is None
    conn = conn or get_conn()
    try:
        gone = races_gone_off(conn, date)
        first = conn.execute("SELECT min(off_time) FROM races WHERE race_date = ?",
                             (date,)).fetchone()[0]
        listed = _listed(conn, date, date).get(date, [])
        one = _one(listed)
        _settle(conn, [one] if one else [])
        taken = conn.execute(
            "SELECT count(*) FROM ticket_decision WHERE race_date = ? AND late = 0 AND decision "
            "IN ('accepted', 'edited') AND lower(coalesce(account, 'brett')) <> 'kelvin'",
            (date,)).fetchone()[0]
        return {"race_date": date, "first_off": first, "closed": bool(gone),
                "stake": _stake(conn, date), "taken": taken, "top": MODEL_TOP,
                "one": {**one, "gone": one["race_no"] in gone} if one else None,
                "next": [r for r in listed if r is not one]}
    finally:
        if own:
            conn.close()


def score(*, conn: Connection | None = None) -> dict[str, Any]:
    """How the rule has done since `START`, a dollar to place on each day's one
    at the final dividend, and his strong picks beside his fair ones."""
    own = conn is None
    conn = conn or get_conn()
    try:
        ones = [o for o in map(_one, _listed(conn, START, _END).values()) if o]
        _settle(conn, ones)
        done = [o for o in ones if o["paid"] is not None]
        chances = ticket_ledger.place_chances(
            conn, START, {(o["race_date"], o["race_no"]) for o in done}) if done else {}
        expected = sum(chances[(o["race_date"], o["race_no"])][1].get(o["horse_no"], 0.0)
                       for o in done if (o["race_date"], o["race_no"]) in chances)
        placed = sum(1 for o in done if o["paid"] > 0)
        ae = actual_over_expected(expected, placed, len(done))
        keys = banker_review.key_horses(conn, START, _END, account="brett")
        said = [r for r in banker_review.rows(conn, keys, evidence=False)
                if r["race"]["result"] and not r["run"]["withdrawn"]
                and r["review"]["claim_timing"] == "before"]
        return {"since": START, "found": FOUND,
                "one": {"days": len(done), "waiting": len(ones) - len(done), "placed": placed,
                        "expected": ae["expected_wins"], "ae": ae["ae"], "ae_lo": ae["ae_lo"],
                        "ae_hi": ae["ae_hi"], "thin": len(done) < review_record.THIN,
                        "per_dollar": (round(sum(o["paid"] for o in done) / len(done), 2)
                                       if done else None)},
                "sure": [{"confidence": k, "label": label, **review_record.line(
                    [r for r in said if r["review"]["confidence"] == k])}
                    for k, label in banker_review.CONFIDENCE]}
    finally:
        if own:
            conn.close()
