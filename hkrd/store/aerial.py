"""Reads and writes for HKJC's aerial view (ingest/aerial, derive/aerial, jobs/scrape_aerial).

aerial_read      RAW: each still looked for, read or missing.
aerial_disc      RAW: every disc a still shows, as read.
aerial_position  DERIVED: which runner each disc is, and its lane.
aerial_lane_model  the lane models learned from those lanes (model/aerial_lane).
"""
from __future__ import annotations

import json
from typing import Any

import pandas as pd

from .connect import Connection

__all__ = ["DISC_COLUMNS", "POSITION_COLUMNS", "to_look_for", "save_read", "discs", "runners", "races_read",
           "save_positions", "positions", "lane_training_rows", "save_lane_models", "latest_lane_models",
           "lane_model_info", "card_lane_rows", "lane_keys", "write_lanes", "lanes"]

DISC_COLUMNS = ("panel", "disc", "to_finish_m", "x", "y", "along_px", "lateral_px", "blob_n", "digit", "digit_margin")
POSITION_COLUMNS = ("horse_no", "panel", "to_finish_m", "disc", "lane", "lateral_px", "by_number", "cost", "derive_version")


def to_look_for(conn: Connection, *, since: str, until: str, retry_before: str,
                awt_from: str | None = None) -> list[dict[str, Any]]:
    """Races with a result between `since` and `until` whose still has not been read: never looked
    for, or found missing before `retry_before` (HKJC publishes about a week after the meeting).
    With `awt_from`, an all-weather still read by an earlier reader version counts as unread."""
    rows = conn.execute(
        """SELECT a.race_date, a.race_no, a.venue, a.surface, a.distance FROM races a
            WHERE a.race_date BETWEEN ? AND ?
              AND EXISTS (SELECT 1 FROM runners r WHERE r.race_date = a.race_date AND r.race_no = a.race_no
                                                   AND r.place IS NOT NULL)
              AND NOT EXISTS (SELECT 1 FROM aerial_read x WHERE x.race_date = a.race_date AND x.race_no = a.race_no
                                AND ((x.status = 'read' AND (a.surface = 'Turf' OR ? IS NULL OR x.read_version >= ?))
                                     OR (x.status != 'read' AND x.looked_at >= ?)))
            ORDER BY a.race_date, a.race_no""", (since, until, awt_from, awt_from, retry_before))
    return [dict(r) for r in rows]


def save_read(conn: Connection, race_date: str, race_no: int, *, looked_at: str,
              read: dict[str, Any] | None) -> int:
    """Record a still looked for, and its discs when it was there. Idempotent: a re-read replaces
    the race's discs. Returns the discs written."""
    conn.execute(
        "INSERT INTO aerial_read (race_date, race_no, status, read_version, looked_at) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT (race_date, race_no) DO UPDATE SET status = excluded.status, "
        "read_version = excluded.read_version, looked_at = excluded.looked_at",
        (race_date, race_no, "missing" if read is None else "read", None if read is None else read["version"], looked_at))
    if read is None:
        return 0
    conn.execute("DELETE FROM aerial_disc WHERE race_date = ? AND race_no = ?", (race_date, race_no))
    rows = [(race_date, race_no, p["panel"], d["disc"], p["to_finish_m"], d["x"], d["y"], round(p["direction"] * d["x"], 1),
             d["lateral_px"], d["blob_n"], d["digit"], d["digit_score"])
            for p in read["panels"] for d in p["discs"]]
    conn.executemany(
        f"INSERT INTO aerial_disc (race_date, race_no, {', '.join(DISC_COLUMNS)}) "
        f"VALUES ({', '.join('?' * (len(DISC_COLUMNS) + 2))})", rows)
    return len(rows)


def discs(conn: Connection, race_date: str, race_no: int) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(
        f"SELECT {', '.join(DISC_COLUMNS)} FROM aerial_disc WHERE race_date = ? AND race_no = ? ORDER BY panel, disc",
        (race_date, race_no))]


def runners(conn: Connection, race_date: str, race_no: int) -> list[dict[str, Any]]:
    """Every horse that ran, with what places it at each point: its sectional times and place."""
    return [dict(r) for r in conn.execute(
        "SELECT horse_no, place, section_times FROM runners WHERE race_date = ? AND race_no = ? "
        "AND place IS NOT NULL AND place > 0 ORDER BY horse_no", (race_date, race_no))]


def races_read(conn: Connection, *, since: str | None = None) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(
        "SELECT x.race_date, x.race_no, a.distance, a.venue FROM aerial_read x JOIN races a USING (race_date, race_no) "
        "WHERE x.status = 'read' AND x.race_date >= ? ORDER BY x.race_date, x.race_no", (since or "0000",))]


def save_positions(conn: Connection, race_date: str, race_no: int, rows: list[dict[str, Any]]) -> int:
    conn.execute("DELETE FROM aerial_position WHERE race_date = ? AND race_no = ?", (race_date, race_no))
    conn.executemany(
        f"INSERT INTO aerial_position (race_date, race_no, {', '.join(POSITION_COLUMNS)}) "
        f"VALUES ({', '.join('?' * (len(POSITION_COLUMNS) + 2))})",
        [(race_date, race_no, *(r[c] for c in POSITION_COLUMNS)) for r in rows])
    return len(rows)


def positions(conn: Connection, race_date: str, race_no: int) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(
        f"SELECT {', '.join(POSITION_COLUMNS)} FROM aerial_position WHERE race_date = ? AND race_no = ? "
        "ORDER BY panel, horse_no", (race_date, race_no))]


def lane_training_rows(conn: Connection) -> pd.DataFrame:
    """Every runner of a race whose still was read that had shape scores before its off, with the
    aerial lane at 800 m out (panel 1) and 400 m out (panel 2) where the still showed it."""
    return pd.read_sql(
        """SELECT s.race_date, s.race_no, s.horse_no, r.draw, a.venue, a.surface, a.distance,
                  s.pred_early, s.p_lead, s.exp_lane, s.p_nocover, p1.lane AS lane_800, p2.lane AS lane_400,
                  d1.along_px AS along_800
             FROM runner_shape s
             JOIN runners r USING (race_date, race_no, horse_no)
             JOIN races a USING (race_date, race_no)
             JOIN aerial_read x ON x.race_date = s.race_date AND x.race_no = s.race_no AND x.status = 'read'
             LEFT JOIN aerial_position p1 ON p1.race_date = s.race_date AND p1.race_no = s.race_no
                  AND p1.horse_no = s.horse_no AND p1.panel = 1
             LEFT JOIN aerial_position p2 ON p2.race_date = s.race_date AND p2.race_no = s.race_no
                  AND p2.horse_no = s.horse_no AND p2.panel = 2
             LEFT JOIN aerial_disc d1 ON d1.race_date = p1.race_date AND d1.race_no = p1.race_no
                  AND d1.panel = 1 AND d1.disc = p1.disc
            WHERE s.pred_early IS NOT NULL AND s.exp_lane IS NOT NULL
            ORDER BY s.race_date, s.race_no, s.horse_no""", conn)


def save_lane_models(conn: Connection, *, fitted_at: str, through: str, version: str,
                     models: dict[str, dict[str, Any]]) -> None:
    conn.executemany(
        "INSERT INTO aerial_lane_model (fitted_at, frame, version, through, model_text, record_json) "
        "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (fitted_at, frame) DO UPDATE SET model_text = excluded.model_text, "
        "record_json = excluded.record_json",
        [(fitted_at, frame, version, through, m["model_text"], json.dumps(m["record"])) for frame, m in models.items()])


def latest_lane_models(conn: Connection) -> dict[str, dict[str, Any]]:
    """The newest fit of each frame: {frame: {fitted_at, version, through, model_text, record}}."""
    out: dict[str, dict[str, Any]] = {}
    for r in conn.execute(
            "SELECT m.* FROM aerial_lane_model m JOIN (SELECT frame, max(fitted_at) AS f FROM aerial_lane_model "
            "GROUP BY frame) n ON n.frame = m.frame AND n.f = m.fitted_at"):
        d = dict(r)
        d["record"] = json.loads(d.pop("record_json") or "null")
        out[d["frame"]] = d
    return out


def lane_model_info(conn: Connection) -> dict[str, dict[str, Any]]:
    """The newest fit of each frame without its model text: what a page says about the lanes."""
    out: dict[str, dict[str, Any]] = {}
    for r in conn.execute(
            "SELECT m.frame, m.fitted_at, m.version, m.through, m.record_json FROM aerial_lane_model m "
            "JOIN (SELECT frame, max(fitted_at) AS f FROM aerial_lane_model GROUP BY frame) n "
            "ON n.frame = m.frame AND n.f = m.fitted_at"):
        d = dict(r)
        d["record"] = json.loads(d.pop("record_json") or "null")
        out[d["frame"]] = d
    return out


def card_lane_rows(conn: Connection, date: str, race_nos: list[int]) -> pd.DataFrame:
    """What the lane models read for a meeting's races: each scored runner's shape scores and draw."""
    if not race_nos:
        return pd.DataFrame()
    return pd.read_sql(
        f"""SELECT s.race_date, s.race_no, s.horse_no, r.draw, a.venue, a.surface, a.distance,
                   s.pred_early, s.p_lead, s.exp_lane, s.p_nocover, s.scored_at
              FROM runner_shape s
              JOIN runners r USING (race_date, race_no, horse_no)
              JOIN races a USING (race_date, race_no)
             WHERE s.race_date = ? AND s.race_no IN ({",".join("?" * len(race_nos))})
               AND s.pred_early IS NOT NULL AND s.exp_lane IS NOT NULL
               AND (r.place_code IS NULL OR r.place_code NOT LIKE 'W%')
             ORDER BY s.race_no, s.horse_no""", conn, params=[date, *race_nos])


def lane_keys(conn: Connection, date: str, race_nos: list[int]) -> set[str]:
    if not race_nos:
        return set()
    return {r[0] for r in conn.execute(
        f"SELECT DISTINCT inputs_key FROM runner_lane WHERE race_date = ? AND race_no IN ({','.join('?' * len(race_nos))})",
        (date, *race_nos))}


def write_lanes(conn: Connection, date: str, race_nos: list[int], rows: list[dict[str, Any]]) -> int:
    conn.execute(f"DELETE FROM runner_lane WHERE race_date = ? AND race_no IN ({','.join('?' * len(race_nos))})",
                 (date, *race_nos))
    conn.executemany(
        "INSERT INTO runner_lane (race_date, race_no, horse_no, lane_settle, lane_turn, settle_probs, turn_probs, "
        "fitted_at, inputs_key, scored_at) VALUES (:race_date, :race_no, :horse_no, :lane_settle, :lane_turn, "
        ":settle_probs, :turn_probs, :fitted_at, :inputs_key, :scored_at)", rows)
    return len(rows)


def lanes(conn: Connection, date: str, race_no: int) -> dict[int, dict[str, Any]]:
    """A race's stored lanes and their chances: {horse_no: {settle, turn, settle_probs, turn_probs}}."""
    return {r[0]: {"settle": r[1], "turn": r[2], "settle_probs": json.loads(r[3]) if r[3] else None,
                   "turn_probs": json.loads(r[4]) if r[4] else None}
            for r in conn.execute("SELECT horse_no, lane_settle, lane_turn, settle_probs, turn_probs FROM runner_lane "
                                  "WHERE race_date = ? AND race_no = ?", (date, race_no))}
