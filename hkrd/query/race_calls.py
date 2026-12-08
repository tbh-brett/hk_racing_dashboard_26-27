"""What the race messenger owes a race day, and when (docs/proposal-messenger.md, phase 1).

Light on purpose: `jobs/notify` asks this every minute, so everything here is a
few indexed reads. Building a message (`query/race_facts`) is the expensive
part, and it is done only for a message that is due and has never been sent.

    race_call  T-20 for EVERY race (the owner chose every race), until its pool shuts
    answer_nudge  T-15, the call has gone and the race has no Banker or Pass yet
    change     the field a sent call showed has changed (a scratching, a new rider)
    result     the race's placings are stored
    night      every race of the meeting has its placings

All of it is triggered by the database, never by the clock alone: the pool
shutting (`market_close`) is the off, and a placing stored is the result, so a
delayed race moves its messages with it.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from hkrd.query import movement as movement_q
from hkrd.store.connect import Connection

__all__ = ["HK", "LEAD_MIN", "LATE_MIN", "races", "due", "field",
           "late_moves", "off_label"]

HK = dt.timezone(dt.timedelta(hours=8))
LEAD_MIN = 20          # the call goes this far before the scheduled off
LATE_MIN = 10          # the late-money window, as movement.split_move reads it
CALL_GRACE_MIN = 15    # an off this late with the pool still open: stop calling it
ASK_MIN = 15           # a race with no Banker or Pass this close to the off is asked about
KEEP = dt.timedelta(hours=14)   # how long a result or summary stays worth sending


def _iso(when: dt.datetime) -> str:
    return when.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat()


def _hk_naive(when: dt.datetime) -> str:
    return when.astimezone(HK).replace(tzinfo=None, microsecond=0).isoformat()


def _off(date: str, off_time: str | None) -> dt.datetime | None:
    try:
        hh, mm = (int(x) for x in str(off_time or "").split(":")[:2])
        return dt.datetime.combine(dt.date.fromisoformat(date), dt.time(hh, mm), tzinfo=HK)
    except ValueError:
        return None


def off_label(when: str | None) -> str:
    """A stored close time (Hong Kong, no offset) as HH:MM."""
    return when[11:16] if when and len(when) >= 16 else "?"


def races(conn: Connection, date: str, *, now: dt.datetime) -> list[dict[str, Any]]:
    """One meeting's races as they stand at `now`: off time, whether the pool
    has shut, whether placings are stored. Bounded by `now`, so a replay of a
    past day sees it as it was."""
    stamp = _hk_naive(now)
    rows = conn.execute(
        "SELECT r.race_no, r.venue, r.off_time,"
        " (SELECT m.closed_at FROM market_close m WHERE m.race_date = r.race_date"
        "   AND m.race_no = r.race_no AND m.closed_at <= ?) AS closed_at,"
        " EXISTS (SELECT 1 FROM runners x WHERE x.race_date = r.race_date"
        "   AND x.race_no = r.race_no AND x.place IS NOT NULL) AS has_result"
        " FROM races r WHERE r.race_date = ? ORDER BY r.race_no", (stamp, date)).fetchall()
    out = []
    for r in rows:
        off = _off(date, r["off_time"])
        out.append({"race_no": r["race_no"], "venue": r["venue"] or "",
                    "off_time": r["off_time"], "off": off,
                    "to_off": None if off is None else (off - now).total_seconds() / 60.0,
                    "closed_at": r["closed_at"], "has_result": bool(r["has_result"])})
    return out


def due(conn: Connection, *, now: dt.datetime) -> list[dict[str, Any]]:
    """Every race-day message whose moment has come, built or not. The same
    answer on every tick; the outbox decides what is new."""
    today = now.astimezone(HK).date().isoformat()
    card = races(conn, today, now=now)
    if not card:
        return []
    answered = {x[0] for x in conn.execute(
        "SELECT race_no FROM notify_race_answer WHERE race_date = ?", (today,))}
    called = {x[0] for x in conn.execute(
        "SELECT race_no FROM notify_outbox WHERE race_date = ? AND kind = 'race_call'"
        " AND status = 'sent'", (today,))}
    out = []
    for r in card:
        n, key = r["race_no"], f"{today}:R{r['race_no']}"
        open_ = not r["closed_at"] and not r["has_result"]
        if (open_ and r["to_off"] is not None
                and -CALL_GRACE_MIN < r["to_off"] <= LEAD_MIN):
            out.append({"kind": "race_call", "key": f"race_call:{key}", "ping": True,
                        "race_date": today, "race_no": n,
                        "expires_at": _iso(r["off"] + dt.timedelta(minutes=CALL_GRACE_MIN))})
        # Every race answered before the off (the owner's rule, 8 Dec): a call
        # that has gone and still has no Banker or Pass at T-15 is asked about.
        if (open_ and n in called and n not in answered and r["to_off"] is not None
                and 0 < r["to_off"] <= ASK_MIN):
            out.append({"kind": "answer_nudge", "key": f"answer_nudge:{key}", "ping": True,
                        "race_date": today, "race_no": n, "expires_at": _iso(r["off"])})
        if r["has_result"]:
            out.append({"kind": "result", "key": f"result:{key}", "ping": True,
                        "race_date": today, "race_no": n, "expires_at": _iso(now + KEEP)})
    if all(r["has_result"] for r in card):
        out.append({"kind": "night", "key": f"night:{today}", "ping": True,
                    "race_date": today, "race_no": None, "expires_at": _iso(now + KEEP)})
    return out


def field(conn: Connection, date: str, race_no: int) -> list[list[Any]]:
    """The declared field as [number, name, rider], scratchings left out: what a
    sent call is compared with to notice a change."""
    return [[r["horse_no"], r["horse_name"], r["jockey"]] for r in conn.execute(
        "SELECT horse_no, horse_name, jockey FROM runners WHERE race_date = ?"
        " AND race_no = ? AND coalesce(place_code, '') NOT LIKE 'W%' ORDER BY horse_no",
        (date, race_no))]


def late_moves(conn: Connection, date: str, race_no: int, horses: list[int],
               *, off_time: str | None) -> list[dict[str, Any]]:
    """The last ten minutes for the horses a call named: price then, price now,
    and the move. Empty until there is a capture inside the window."""
    rows = movement_q.split_move(date, race_no, off_time=off_time,
                                 late_minutes=LATE_MIN, conn=conn)
    want = set(horses)
    return [{"horse_no": m["horse_no"], "from": m.get("rush_from"), "now": m.get("late"),
             "pct": m.get("rush_pct"), "direction": m.get("rush_direction")}
            for m in rows if m["horse_no"] in want and m.get("rush_pct") is not None]
