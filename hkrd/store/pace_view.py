"""Reads and writes for the Form Guide's pace map (model/pace_view, query/pace_view).

pace_view_record  what each type of horse has done under each pace, and the projection of
                  a field's pace with its walk-forward record (jobs/fit_pace_view).
"""
from __future__ import annotations

import json
from typing import Any

import pandas as pd

from .connect import Connection

__all__ = ["RUNS_SQL", "history", "save_record", "latest_record", "last_settled"]

# Every start (a scratched runner never started) of a race that has a result, with what the
# pace profile and the fit read: the first call, the field it was a share of, its first and last
# sections against its field, and the race's pace. `{where}` narrows it for one card's horses.
RUNS_SQL = """
WITH starters AS (
  SELECT race_date, race_no, count(*) AS field FROM runners
   WHERE place_code IS NULL OR place_code NOT LIKE 'W%'
   GROUP BY race_date, race_no
)
SELECT u.race_date, u.race_no, u.horse_no, u.horse_name, u.place, u.win_odds, u.running_positions,
       s.field, p.early_dev, p.late_dev,
       a.venue, a.surface, a.distance, a.going, t.band, t.early_dev_400 AS tempo
  FROM runners u
  JOIN races a USING (race_date, race_no)
  JOIN starters s USING (race_date, race_no)
  LEFT JOIN runner_pace p USING (race_date, race_no, horse_no)
  LEFT JOIN race_tempo t USING (race_date, race_no)
 WHERE u.race_date < ? AND (u.place_code IS NULL OR u.place_code NOT LIKE 'W%')
   AND EXISTS (SELECT 1 FROM runners x WHERE x.race_date = u.race_date
                  AND x.race_no = u.race_no AND x.place IS NOT NULL) {where}
 ORDER BY u.horse_name, u.race_date, u.race_no
"""


def history(conn: Connection, *, before: str) -> pd.DataFrame:
    """Every start of a settled race before a date, by horse and date."""
    return pd.read_sql(RUNS_SQL.format(where=""), conn, params=(before,))


def last_settled(conn: Connection, *, before: str) -> str | None:
    """The newest meeting before `before` with a result stored."""
    return conn.execute("SELECT max(race_date) FROM runners WHERE place IS NOT NULL AND race_date < ?",
                        (before,)).fetchone()[0]


def save_record(conn: Connection, *, fitted_at: str, through: str, record: dict) -> None:
    conn.execute("INSERT INTO pace_view_record (fitted_at, through, record_json) VALUES (?,?,?) "
                 "ON CONFLICT (fitted_at) DO UPDATE SET through = excluded.through, "
                 "record_json = excluded.record_json",
                 (fitted_at, through, json.dumps(record)))


def latest_record(conn: Connection) -> dict[str, Any] | None:
    r = conn.execute("SELECT fitted_at, through, record_json FROM pace_view_record "
                     "ORDER BY fitted_at DESC LIMIT 1").fetchone()
    return None if r is None else dict(fitted_at=r[0], through=r[1], **json.loads(r[2]))
