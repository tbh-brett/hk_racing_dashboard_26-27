"""The owner's notes as they stood at a race's off.

A note counts for a race only when it was written before it, and `written_at` is what
says so. New words are a new date, by design: a note rewritten after the race is
hindsight. What it said before is not, so `jobs/write_notes` keeps the old words with
their own date in `note_history`, and every race reads the last version written before
its own off. Until 31 Dec 2026 correcting a note after the horse had run again took it
away from the race it had been there for.

The system's reading of a run is in the same tables and is never the owner's: it is
left out here, whichever version it was.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Any

from hkrd.store.connect import Connection

__all__ = ["trial_notes", "run_notes", "as_at"]

_SYSTEM_NOTE = "System:"


def _versions(conn: Connection, kind: str, names: list[str]) -> list[dict[str, Any]]:
    """Every version of these horses' notes: the newest run or trial first, and of
    each the newest words first."""
    table, date, no, taps = (("trial_notes", "trial_date", "trial_no", ", asked, response")
                             if kind == "trial" else
                             ("run_notes", "race_date", "race_no", ""))
    marks = ",".join("?" * len(names))
    return [dict(r) for r in conn.execute(
        f"SELECT horse_name, {date}, {no}, note, written_at{taps} FROM {table}"
        f" WHERE horse_name IN ({marks}) AND note NOT LIKE '{_SYSTEM_NOTE}%'"
        " UNION ALL "
        f"SELECT horse_name, noted_date, noted_no, note, written_at{taps}"
        f" FROM note_history WHERE kind = ? AND horse_name IN ({marks})"
        f" AND note NOT LIKE '{_SYSTEM_NOTE}%'"
        f" ORDER BY {date} DESC, {no} DESC, written_at DESC", [*names, kind, *names])]


def trial_notes(conn: Connection, names: list[str]) -> dict[str, list[list[dict[str, Any]]]]:
    """{horse: its noted trials, newest first, each as its versions, newest first}."""
    trials: dict[tuple, list[dict]] = {}
    for r in _versions(conn, "trial", names):
        trials.setdefault((r["horse_name"], r["trial_date"], r["trial_no"]), []).append(r)
    out: dict[str, list[list[dict]]] = defaultdict(list)
    for (name, _, _), versions in trials.items():
        out[name].append(versions)
    return out


def run_notes(conn: Connection, names: list[str]) -> dict[tuple[str, str, int], list[dict[str, Any]]]:
    """{(horse, date, race): that run's note as its versions, newest first}."""
    out: dict[tuple[str, str, int], list[dict]] = defaultdict(list)
    for r in _versions(conn, "run", names):
        out[(r["horse_name"], r["race_date"], r["race_no"])].append(r)
    return out


def _utc(stamp: str) -> dt.datetime:
    t = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    return t.replace(tzinfo=None) - (t.utcoffset() or dt.timedelta(0))


def as_at(versions: list[dict[str, Any]], off: dt.datetime) -> dict[str, Any] | None:
    """What the note said at `off` (UTC, naive), or None when it was not written yet."""
    return next((v for v in versions if _utc(v["written_at"]) < off), None)
