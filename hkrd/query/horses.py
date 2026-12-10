"""A horse by name, from the phone: finding it, and its pocket profile.

`/book NAME`, `/note NAME` and `/horse NAME` (jobs/notify_horse) start here.
The owner types a name the way he remembers it -- "jin sheng", "golden" -- so
it is matched whole first, then as the start of a name, then anywhere in one,
across every horse that has run, trialled or been booked. Several matches are
offered as buttons rather than guessed between.

The profile is what the pages already say, one screen long: the last three
runs and each race's first four, the next race it is declared for, its book
entry and state, its latest trial and the notes on it.
"""
from __future__ import annotations

from typing import Any

from hkrd.query import book_tier, race as race_q, trials as trials_q
from hkrd.store.connect import Connection

__all__ = ["find", "last_run", "last_trial", "profile", "MAX_MATCHES"]

MAX_MATCHES = 6
_NAMES = ("SELECT horse_name FROM runners UNION SELECT horse_name FROM trials"
          " UNION SELECT horse_name FROM blackbook")


def find(conn: Connection, text: str) -> list[str]:
    """Names that match `text`: whole, then as a start, then anywhere."""
    want = " ".join(text.upper().split())
    if not want:
        return []
    for sql, arg in (("= ?", want), ("LIKE ?", want + "%"), ("LIKE ?", "%" + want + "%")):
        rows = [r[0] for r in conn.execute(
            f"SELECT horse_name FROM ({_NAMES}) WHERE horse_name {sql} ORDER BY horse_name"
            f" LIMIT {MAX_MATCHES + 1}", (arg,))]
        if rows:
            return rows
    return []


def last_run(conn: Connection, name: str) -> dict[str, Any] | None:
    """Its most recent run with a result: where a run note or a booking points."""
    row = conn.execute("SELECT race_date, race_no, horse_no FROM runners WHERE horse_name = ?"
                       " AND place IS NOT NULL ORDER BY race_date DESC, race_no DESC LIMIT 1",
                       (name,)).fetchone()
    return dict(row) if row else None


def last_trial(conn: Connection, name: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT trial_date, trial_no FROM trials WHERE horse_name = ?"
                       " ORDER BY trial_date DESC, trial_no DESC LIMIT 1", (name,)).fetchone()
    return dict(row) if row else None


def profile(conn: Connection, name: str, *, today: str) -> dict[str, Any]:
    runs = [{"race_date": r.race_date, "race_no": r.race_no, "venue": r.venue,
             "distance": r.distance, "race_class": r.race_class, "place": r.place,
             "field_size": r.field_size, "win_odds": r.win_odds,
             "lengths_behind": r.lengths_behind, "jockey": r.jockey, "trainer": r.trainer}
            for r in race_q.get_horse_form(name, limit=3, before=today, conn=conn)]
    for r in runs:
        # Who it ran against: the race's first four, with their prices (8 Dec:
        # "I would want to see what the top 4 horses were in the races").
        r["top4"] = [dict(x) for x in conn.execute(
            "SELECT place, horse_no, horse_name, win_odds FROM runners WHERE race_date = ?"
            " AND race_no = ? AND place BETWEEN 1 AND 4 ORDER BY place, horse_no",
            (r["race_date"], r["race_no"]))]
        # His own words on the run, beside its replay: the note says what he
        # saw, the video shows it again (10 Dec: "my notes are not enough").
        note = conn.execute("SELECT note FROM run_notes WHERE horse_name = ? AND race_date = ?"
                            " AND race_no = ?", (name, r["race_date"], r["race_no"])).fetchone()
        r["note"] = note["note"] if note else None
    nxt = conn.execute(
        "SELECT u.race_date, u.race_no, u.horse_no, r.venue, r.distance, r.race_class, r.off_time"
        " FROM runners u JOIN races r USING (race_date, race_no) WHERE u.horse_name = ?"
        " AND u.race_date >= ? AND u.place IS NULL AND coalesce(u.place_code, '') NOT LIKE 'W%'"
        " ORDER BY u.race_date, u.race_no LIMIT 1", (name, today)).fetchone()
    entry = conn.execute(
        "SELECT id, added_date, reasoning, origin, adopted_date FROM blackbook"
        " WHERE horse_name = ? AND status = 'active' ORDER BY added_date DESC LIMIT 1",
        (name,)).fetchone()
    book = None
    if entry:
        state = book_tier.entry_states(today=today, conn=conn).get(entry["id"]) or {}
        book = {**dict(entry), "state": state.get("label"), "state_key": state.get("state")}
    trial = (trials_q.for_horses([name], limit=1, conn=conn).get(name) or [None])[0]
    notes = conn.execute("SELECT count(*) FROM run_notes WHERE horse_name = ?", (name,)).fetchone()[0]
    trial_notes = conn.execute("SELECT count(*) FROM trial_notes WHERE horse_name = ?",
                               (name,)).fetchone()[0]
    return {"horse_name": name, "runs": runs, "next": dict(nxt) if nxt else None,
            "book": book, "trial": trial, "notes": notes, "trial_notes": trial_notes,
            "trainer": runs[0]["trainer"] if runs else (trial or {}).get("trainer")}
