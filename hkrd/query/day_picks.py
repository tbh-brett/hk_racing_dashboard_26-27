"""The horses waiting for the owner's yes: the first thing on the Briefing and the Desk.

Asked for on 30 Dec 2026 ("integrated onto Briefing page, top segment, I can go
through them as soon as analysis has been made"). A strike needs three yeses
(`query/day_one`): the owner's note, the model's top three and the owner's TAKE.
This is every runner on a card with the first two, the likeliest winner first --
the order the day's strikes are picked in, so the two highest the owner says yes
to are the bets. A horse stays on the list once decided, so nothing moves under a
finger; a withdrawn one leaves it.

`rated_at` is when the model last rated the card, None before it has. It rates a
new card within ten minutes (`jobs/score_gbm --pending`), and until then there is
no list to go through, which the page says instead of showing an empty one.

`others` are the horses the owner said yes to that cannot be a strike, each with
what stops it: said, so a yes never looks lost.

The phone asks with the same list (`jobs/notify_picks`), and `said_yes` is what its race
calls and night summary read back: his yeses, and which of them are the bets.
"""
from __future__ import annotations

from typing import Any

from hkrd.query import book_tier, day_one, suggest
from hkrd.query.banker_facts import evidence
from hkrd.query.desk_line import line, trial_days
from hkrd.store import tickets as store
from hkrd.store.connect import Connection, get_conn
from hkrd.store.tips import races_gone_off

__all__ = ["waiting", "said_yes"]


def waiting(date: str, *, conn: Connection | None = None) -> dict[str, Any]:
    own = conn is None
    conn = conn or get_conn()
    try:
        races = {r["race_no"]: dict(r) for r in conn.execute(
            "SELECT race_no, off_time FROM races WHERE race_date = ?", (date,))}
        rated = conn.execute("SELECT max(scored_at) FROM runner_gbm WHERE race_date = ? "
                             "AND stage = 'latest'", (date,)).fetchone()[0]
        gone, reads = races_gone_off(conn, date), suggest.form_reads(conn, date)
        evs = {k: evidence(t) for k, t in
               book_tier.for_meeting(date, conn=conn, with_record=False).items()}
        said = {(r[0], r[1]) for r in conn.execute(
            "SELECT race_no, banker_no FROM ticket_decision WHERE race_date = ? "
            "AND lower(coalesce(account, 'brett')) <> 'kelvin'", (date,))}
        top = {k for k, ev in evs.items() if ev["noted"]
               and (reads["rank"].get(k) or 99) <= suggest.MODEL_TOP}
        field = {(r["race_no"], r["horse_no"]): dict(r) for r in conn.execute(
            "SELECT race_no, horse_no, horse_name, draw, jockey, place FROM runners "
            "WHERE race_date = ? AND coalesce(place_code, '') NOT LIKE 'W%'", (date,))
            if (r["race_no"], r["horse_no"]) in top | said}
        trials = trial_days(conn, ((r["horse_name"], evs.get(k)) for k, r in field.items()))
        prices = {n: suggest.win_capture(conn, date, n)[1:] for n in {k[0] for k in field}}
        rows = {k: line(races[k[0]], r, evs.get(k), reads, win=prices[k[0]][0],
                        place=prices[k[0]][1], trials=trials, gone=k[0] in gone,
                        decision=store.decision(conn, date, *k) if k in said else None)
                for k, r in field.items()}
        yes = [r for k, r in rows.items() if k not in top and r["decision"]
               and r["decision"]["decision"] != "rejected"]
        return {"rated_at": rated, "noted": sum(1 for ev in evs.values() if ev["noted"]),
                "horses": sorted((r for k, r in rows.items() if k in top),
                                 key=lambda r: (-r["win_pct"], r["race_no"], r["horse_no"])),
                "others": sorted(yes, key=lambda r: (r["race_no"], r["horse_no"]))}
    finally:
        if own:
            conn.close()


def said_yes(date: str, *, conn: Connection | None = None) -> list[dict[str, Any]]:
    """The owner's yeses at one meeting in race order, each with whether it is one of
    the day's bets and where it finished. A withdrawn horse is not among them."""
    own = conn is None
    conn = conn or get_conn()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT d.race_no, d.banker_no AS horse_no, u.horse_name, u.place "
            "FROM ticket_decision d JOIN runners u ON u.race_date = d.race_date "
            " AND u.race_no = d.race_no AND u.horse_no = d.banker_no "
            "WHERE d.race_date = ? AND d.late = 0 AND d.decision IN ('accepted', 'edited') "
            " AND lower(coalesce(d.account, 'brett')) <> 'kelvin' "
            " AND coalesce(u.place_code, '') NOT LIKE 'W%' ORDER BY 1, 2", (date,))]
        bets = {(s["race_no"], s["horse_no"]) for s in day_one.today(date, conn=conn)["strikes"]
                } if rows else set()
        return [{**r, "bet": (r["race_no"], r["horse_no"]) in bets} for r in rows]
    finally:
        if own:
            conn.close()
