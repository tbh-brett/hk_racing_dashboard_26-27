"""What the messenger owes the days around a meeting (docs/proposal-messenger.md, phase 3).

Light, like `query/race_calls`: asked every minute, a few indexed reads.

    card_out      a stored card for a meeting up to four days ahead, 08:00-22:00,
                  until the eve briefing takes over
    eve           the night before, from 21:00 (after the PC's 20:30 tips run):
                  the overview, and one message per race
    morning       race day, from four hours before race 1: what changed overnight
    trials_book   a trial day in the last two days on which a book horse trialled
    comments_in   a meeting in the last six days whose comments on running are
                  in (HKJC posts them four to five days after) and on which a book
                  horse or a banker ran

Each is keyed by its date, so it is said once. Nothing here builds a message.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from hkrd.store.connect import Connection

__all__ = ["due", "HK", "EVE_AT", "MORNING_LEAD"]

HK = dt.timezone(dt.timedelta(hours=8))
AHEAD_DAYS = 4
CARD_HOURS = (dt.time(8, 0), dt.time(22, 0))
EVE_AT = dt.time(21, 0)
MORNING_LEAD = dt.timedelta(hours=4)
TRIAL_DAYS = 2
COMMENT_DAYS = 6
PLACEHOLDER = "No Comments on Running%"


def _iso(when: dt.datetime) -> str:
    return when.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat()


def _at(day: dt.date, t: dt.time) -> dt.datetime:
    return dt.datetime.combine(day, t, tzinfo=HK)


def _first_off(date: str, off: str | None) -> dt.datetime | None:
    try:
        hh, mm = (int(x) for x in str(off or "").split(":")[:2])
    except ValueError:
        return None
    return _at(dt.date.fromisoformat(date), dt.time(hh, mm))


def due(conn: Connection, *, now: dt.datetime) -> list[dict[str, Any]]:
    local = now.astimezone(HK)
    today = local.date()
    out: list[dict[str, Any]] = []
    meetings = conn.execute(
        "SELECT race_date, min(off_time) AS first_off, count(*) AS races FROM races"
        " WHERE race_date BETWEEN ? AND ? GROUP BY race_date ORDER BY race_date",
        (today.isoformat(), (today + dt.timedelta(days=AHEAD_DAYS)).isoformat())).fetchall()
    for m in meetings:
        d = m["race_date"]
        day = dt.date.fromisoformat(d)
        eve_at = _at(day - dt.timedelta(days=1), EVE_AT)
        if day > today and now < eve_at and CARD_HOURS[0] <= local.time() < CARD_HOURS[1]:
            out.append({"kind": "card_out", "key": f"card_out:{d}", "ping": True,
                        "race_date": d, "race_no": None, "expires_at": _iso(eve_at)})
        if day == today + dt.timedelta(days=1) and now >= eve_at:
            expires = _iso(_at(day, dt.time(9, 0)))
            out.append({"kind": "eve", "key": f"eve:{d}", "ping": True, "race_date": d,
                        "race_no": None, "expires_at": expires})
            for (n,) in conn.execute("SELECT race_no FROM races WHERE race_date = ?"
                                     " ORDER BY race_no", (d,)):
                out.append({"kind": "eve_race", "key": f"eve:{d}:R{n}", "ping": False,
                            "race_date": d, "race_no": n, "expires_at": expires})
        first = _first_off(d, m["first_off"])
        if day == today and first and first - MORNING_LEAD <= now < first:
            out.append({"kind": "morning", "key": f"morning:{d}", "ping": True,
                        "race_date": d, "race_no": None, "expires_at": _iso(first)})
    if local.time() >= CARD_HOURS[0]:
        since = (today - dt.timedelta(days=TRIAL_DAYS)).isoformat()
        for (td,) in conn.execute(
                "SELECT DISTINCT t.trial_date FROM trials t WHERE t.trial_date >= ?"
                " AND t.trial_date <= ? AND EXISTS (SELECT 1 FROM blackbook b"
                "  WHERE b.horse_name = t.horse_name AND b.status = 'active')"
                " ORDER BY t.trial_date", (since, today.isoformat())):
            out.append({"kind": "trials_book", "key": f"trials_book:{td}", "ping": False,
                        "race_date": td, "race_no": None,
                        "expires_at": _iso(now + dt.timedelta(days=1))})
        since = (today - dt.timedelta(days=COMMENT_DAYS)).isoformat()
        for (d,) in conn.execute(
                "SELECT DISTINCT c.race_date FROM runner_comments c WHERE c.source = 'corunning'"
                " AND c.race_date >= ? AND c.race_date < ? AND c.comment_text NOT LIKE ?"
                " AND EXISTS (SELECT 1 FROM runners u JOIN blackbook b"
                "  ON b.horse_name = u.horse_name AND b.status = 'active'"
                "  WHERE u.race_date = c.race_date) ORDER BY c.race_date",
                (since, today.isoformat(), PLACEHOLDER)):
            out.append({"kind": "comments_in", "key": f"comments_in:{d}", "ping": False,
                        "race_date": d, "race_no": None,
                        "expires_at": _iso(now + dt.timedelta(days=1))})
    return out
