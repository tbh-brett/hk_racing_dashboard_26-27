"""The write path for the day's strikes (docs/strikes.md). Coerced here, on the way in.

Both records are the owner's and both close when the day's first race goes off.
That rule is kept by `jobs/day_one`, which is the only caller; this only writes.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from typing import Any

from . import coerce

__all__ = ["replace_list", "save_plan"]


def replace_list(conn: sqlite3.Connection, race_date: str,
                 rows: Sequence[dict[str, Any]], *, at: str) -> int:
    """Store a day's list, in place of the one that stood. Returns its length."""
    date = coerce.to_date(race_date)
    conn.execute("DELETE FROM day_list WHERE race_date = ?", (date,))
    conn.executemany(
        "INSERT INTO day_list (race_date, race_no, horse_no, horse_name, p_win, p_place, "
        "  model_rank, listed_at, confidence) VALUES (?,?,?,?,?,?,?,?,?)",
        [(date, coerce.to_int(r["race_no"], field="race_no"),
          coerce.to_int(r["horse_no"], field="horse_no"), r["horse_name"], float(r["p_win"]),
          None if r.get("p_place") is None else float(r["p_place"]),
          coerce.to_int(r["model_rank"], field="model_rank"), at, r.get("confidence") or None)
         for r in rows])
    return len(rows)


def save_plan(conn: sqlite3.Connection, race_date: str, *, stake: float, strikes: int,
              roll: bool, at: str) -> None:
    conn.execute(
        "INSERT INTO day_stake (race_date, stake, set_at, strikes, roll) VALUES (?,?,?,?,?) "
        "ON CONFLICT (race_date) DO UPDATE SET stake = excluded.stake, set_at = excluded.set_at, "
        "  strikes = excluded.strikes, roll = excluded.roll",
        (coerce.to_date(race_date), float(stake), at,
         coerce.to_int(strikes, field="strikes"), int(bool(roll))))
