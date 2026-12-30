"""The day's list and its stake -- the only write path for one bet a day.

`query/day_one` has the rule. What this owns is WHEN: both the list and the
stake close with the day's first race, so nothing that happens during the day,
won or lost, can change the horse or what is on it.

    relist       the list again from his decisions, inside the transaction that
                 changed one (`jobs/decide_ticket`). Answers None, and writes
                 nothing, once the first race has gone.
    set_stake    what goes on it. Refused once the first race has gone.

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

__all__ = ["DayClosed", "relist", "set_stake"]


class DayClosed(RuntimeError):
    """The day's first race has gone off: its stake stands."""


def _stamp(now: dt.datetime | None) -> str:
    return (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc).isoformat(
        timespec="seconds")


def relist(conn: Connection, date: str, *, now: dt.datetime | None = None) -> int | None:
    """Store the day's list as his decisions stand. How many are on it, or None
    when the first race has closed it."""
    if races_gone_off(conn, date):
        return None
    return store.replace_list(conn, date, day_one.to_list(conn, date), at=_stamp(now))


def set_stake(date: str, stake: float, *, db: Path | None = None,
              now: dt.datetime | None = None) -> dict[str, Any]:
    """Set what goes on the day's one, and return the day as it then stands.
    Raises `suggest.NotOnCard` with no card stored, ValueError for a stake that
    is not money and `DayClosed` after the first race."""
    amount = float(stake)
    if not math.isfinite(amount) or amount <= 0:
        raise ValueError(f"the stake must be more than nothing: {stake!r}")
    conn = get_conn(db) if db else get_conn()
    try:
        if not conn.execute("SELECT 1 FROM races WHERE race_date = ? LIMIT 1", (date,)).fetchone():
            raise suggest.NotOnCard(f"no card stored for {date}")
        with transaction(conn, immediate=True):
            if races_gone_off(conn, date):
                held = day_one.today(date, conn=conn)["stake"]["amount"]
                raise DayClosed(f"the first race on {date} has gone: the stake stands at "
                                f"${held:,.0f} until the next meeting")
            store.save_stake(conn, date, amount, at=_stamp(now))
            relist(conn, date, now=now)
        return day_one.today(date, conn=conn)
    finally:
        conn.close()
