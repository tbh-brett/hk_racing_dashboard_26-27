"""Reads and writes for the Form Guide's pace map (model/pace_view, query/pace_view).

pace_view_record  what each type of horse has done under each pace, and the projection of
                  a field's pace with its walk-forward record (jobs/fit_pace_view).
sim_tables        read only: the real races whose gaps by rank space the race shape's picture
                  (model/race_shape). The simulation writes them; nothing here does.
"""
from __future__ import annotations

import gzip
import json
from typing import Any

import pandas as pd

from .connect import Connection

__all__ = ["RUNS_SQL", "history", "save_record", "latest_record", "last_settled", "tables_as_of",
           "course_templates", "sim_runs"]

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


def tables_as_of(conn: Connection, *, on_or_before: str) -> str | None:
    """The newest simulation tables made on or before a date: the races a card is spaced by."""
    row = conn.execute("SELECT max(as_of) FROM sim_tables WHERE as_of <= ?", (on_or_before,)).fetchone()
    return row[0] if row else None


def course_templates(conn: Connection, *, as_of: str) -> dict[str, list[dict[str, Any]]]:
    """Those tables' real races by course and trip ("HV_Turf_1200"): each race's gaps behind the
    leader by rank at every timed mark, and the pace it was run at."""
    row = conn.execute("SELECT tables_gz FROM sim_tables WHERE as_of = ? ORDER BY version DESC LIMIT 1",
                       (as_of,)).fetchone()
    if row is None:
        return {}
    return json.loads(gzip.decompress(row[0]).decode("utf-8")).get("templates", {})


def sim_runs(conn: Connection, date: str, race_no: int) -> dict[int, dict[str, float | None]]:
    """How often the race's newest simulation sent each horse round the field or through it, over
    its steered races (runner_sim)."""
    rows = conn.execute(
        "SELECT s.horse_no, s.round_share, s.through_share FROM runner_sim s "
        "WHERE s.race_date = ? AND s.race_no = ? AND s.fingerprint = ("
        "  SELECT fingerprint FROM race_sim WHERE race_date = ? AND race_no = ? "
        "  ORDER BY simulated_at DESC LIMIT 1)", (date, race_no, date, race_no))
    return {r[0]: {"round": r[1], "through": r[2]} for r in rows}
