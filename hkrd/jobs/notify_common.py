"""Small pieces the phone's write paths share (jobs/notify_inbound, _desk, _review)."""
from __future__ import annotations

import datetime as dt
import html
from typing import Any

from hkrd.query import race_calls
from hkrd.store.connect import Connection

__all__ = ["HK", "e", "date_of", "compact", "stamp", "runner", "shut", "toggle", "picked"]

HK = race_calls.HK


def e(v: Any) -> str:
    return html.escape(str(v), quote=False)


def date_of(compact_date: str) -> str:
    """20261209 -> 2026-12-09: dates travel compact inside Telegram's 64-byte button data."""
    return f"{compact_date[:4]}-{compact_date[4:6]}-{compact_date[6:8]}"


def compact(date: str) -> str:
    return date.replace("-", "")


def stamp(now: dt.datetime) -> str:
    return now.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat()


def runner(conn: Connection, date: str, race_no: int, horse_no: int) -> dict[str, Any] | None:
    """A declared runner still in the race (a scratching is not), or None."""
    row = conn.execute("SELECT horse_name, place_code FROM runners WHERE race_date = ?"
                       " AND race_no = ? AND horse_no = ?", (date, race_no, horse_no)).fetchone()
    if row is None or str(row["place_code"] or "").startswith("W"):
        return None
    return {"horse_name": row["horse_name"]}


def shut(conn: Connection, date: str, race_no: int, now: dt.datetime) -> bool:
    """The pool has shut or the placings are in: nothing more may be claimed."""
    for r in race_calls.races(conn, date, now=now):
        if r["race_no"] == race_no:
            return bool(r["closed_at"] or r["has_result"])
    return True


def toggle(mask: int, i: int) -> int:
    return mask ^ (1 << i)


def picked(mask: int, keys: list[str]) -> list[str]:
    """The keys whose bits are set in `mask`, in the vocabulary's order."""
    return [k for i, k in enumerate(keys) if mask & (1 << i)]
