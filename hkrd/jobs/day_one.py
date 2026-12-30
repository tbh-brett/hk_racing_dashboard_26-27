"""The day's list and how it is played -- the only write path for the strikes.

`query/day_one` has the rule. What this owns is WHEN: the horses, how sure he is,
the stake, how many strikes and whether they roll all close with the day's first
race. After it a stake moves only by the rule, never by a decision made on the
back of a winner or a loser.

    relist      the list again from his decisions, inside the transaction that
                changed one (`jobs/decide_ticket`). Answers None, and writes
                nothing, once the first race has gone.
    set_plan    the stake, the number of strikes, the roll. Refused once the
                first race has gone.

NOTHING HERE PLACES A BET OR WRITES ONE, as everywhere on the desk.
"""
from __future__ import annotations

import datetime as dt
import math
from pathlib import Path
from typing import Any

from hkrd.query import day_one, suggest
from hkrd.store import day_one as store
from hkrd.store.connect import Connection, get_conn, transaction
from hkrd.store.tips import races_gone_off

__all__ = ["DayClosed", "relist", "set_plan"]


class DayClosed(RuntimeError):
    """The day's first race has gone off: how it is played stands."""


def _stamp(now: dt.datetime | None) -> str:
    return (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc).isoformat(
        timespec="seconds")


def relist(conn: Connection, date: str, *, now: dt.datetime | None = None) -> int | None:
    """Store the day's list as his decisions stand. How many are on it, or None
    when the first race has closed it."""
    if races_gone_off(conn, date):
        return None
    return store.replace_list(conn, date, day_one.to_list(conn, date), at=_stamp(now))


def set_plan(date: str, *, stake: float | None = None, strikes: int | None = None,
             roll: bool | None = None, db: Path | None = None,
             now: dt.datetime | None = None) -> dict[str, Any]:
    """Set what is given and keep the rest as it stood; returns the day. Raises
    `suggest.NotOnCard` with no card stored, ValueError for a stake that is not
    money or a number of strikes the desk does not play, and `DayClosed` after
    the first race."""
    if stake is None and strikes is None and roll is None:
        raise ValueError("nothing to set: give a stake, a number of strikes or the roll")
    if stake is not None:
        stake = float(stake)
        if not math.isfinite(stake) or stake < 40:
            # Under $40 the four parts of a strike cannot each be HKJC's $10.
            raise ValueError(f"the stake on a strike must be at least $40: {stake:g}")
    if strikes is not None and int(strikes) not in range(1, day_one.MOST + 1):
        raise ValueError(f"strikes a day must be 1 to {day_one.MOST}: {strikes!r}")
    conn = get_conn(db) if db else get_conn()
    try:
        if not conn.execute("SELECT 1 FROM races WHERE race_date = ? LIMIT 1", (date,)).fetchone():
            raise suggest.NotOnCard(f"no card stored for {date}")
        with transaction(conn, immediate=True):
            held = day_one.today(date, conn=conn)["plan"]
            if races_gone_off(conn, date):
                raise DayClosed(f"the first race on {date} has gone: ${held['stake']:,.0f} a "
                                f"strike stands until the next meeting")
            store.save_plan(conn, date, at=_stamp(now),
                            stake=held["stake"] if stake is None else stake,
                            strikes=held["strikes"] if strikes is None else int(strikes),
                            roll=held["roll"] if roll is None else bool(roll))
            relist(conn, date, now=now)
        return day_one.today(date, conn=conn)
    finally:
        conn.close()
