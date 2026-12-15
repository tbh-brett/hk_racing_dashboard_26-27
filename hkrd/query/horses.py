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

import difflib
import re
from typing import Any

from hkrd.derive.tags import VET_TAGS, shown
from hkrd.query import book_tier, race as race_q, trials as trials_q
from hkrd.query.raceday import _ROUTINE as ROUTINE_TAGS     # the page's own filter
from hkrd.store.connect import Connection

__all__ = ["find", "close", "names", "squash", "last_run", "last_trial", "profile",
           "run_detail", "trip_tags", "tags_for", "MAX_MATCHES"]

MAX_MATCHES = 6
_NAMES = ("SELECT horse_name FROM runners UNION SELECT horse_name FROM trials"
          " UNION SELECT horse_name FROM blackbook")
# A name compared by its letters and digits only. On 10 Dec "let’s have fun"
# (the phone's curly apostrophe) and "lets have fun" both missed LET'S HAVE FUN,
# because the search compared the punctuation as well.
_SQUASHED = ("replace(replace(replace(replace(replace(horse_name, char(39), ''),"
             " ' ', ''), '-', ''), '.', ''), ',', '')")


def squash(text: str) -> str:
    """Letters and digits only, upper case: what two spellings of a name share."""
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def find(conn: Connection, text: str) -> list[str]:
    """Names that match `text` by their letters: whole, then as a start, then
    anywhere."""
    want = squash(text)
    if not want:
        return []
    for sql, arg in (("= ?", want), ("LIKE ?", want + "%"), ("LIKE ?", "%" + want + "%")):
        rows = [r[0] for r in conn.execute(
            f"SELECT horse_name FROM ({_NAMES}) WHERE {_SQUASHED} {sql} ORDER BY horse_name"
            f" LIMIT {MAX_MATCHES + 1}", (arg,))]
        if rows:
            return rows
    return []


def close(conn: Connection, text: str, *, limit: int = 4) -> list[str]:
    """For a name that matches nothing, the nearest spellings: offered as
    "did you mean", never acted on unasked."""
    known = {squash(n): n for n in names(conn)}
    return [known[k] for k in difflib.get_close_matches(squash(text), list(known),
                                                        n=limit, cutoff=0.75)]


def names(conn: Connection) -> list[str]:
    """Every name on record: what a typed question is searched for."""
    return [n for (n,) in conn.execute(_NAMES)]


def last_run(conn: Connection, name: str, *, before: str | None = None) -> dict[str, Any] | None:
    """Its most recent run with a result: where a run note or a booking points.
    `before` keeps a race call's "last run" to a run before that race's day."""
    row = conn.execute("SELECT race_date, race_no, horse_no FROM runners WHERE horse_name = ?"
                       " AND place IS NOT NULL AND race_date < ?"
                       " ORDER BY race_date DESC, race_no DESC LIMIT 1",
                       (name, before or "9999-12-31")).fetchone()
    return dict(row) if row else None


def last_trial(conn: Connection, name: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT trial_date, trial_no FROM trials WHERE horse_name = ?"
                       " ORDER BY trial_date DESC, trial_no DESC LIMIT 1", (name,)).fetchone()
    return dict(row) if row else None


def trip_tags(tags: Any) -> dict[str, list[str]]:
    """A run's tags from the results scrape (derive/tags reads them out of the
    stewards' report and the comments on running), as the Form Guide's chips
    read them: the routine ones dropped -- one filter, raceday's -- and the vet
    findings apart, because a horse that bled is a different fact from one that
    met traffic. Labels are spaced, not underscored."""
    kept = [t for t in tags or ()
            if t not in ROUTINE_TAGS and not t.startswith("lane:") and shown(t)]
    return {"vet": [t.replace("_", " ") for t in kept if t in VET_TAGS],
            "trip": [t.replace("_", " ") for t in kept if t not in VET_TAGS]}


def tags_for(conn: Connection, race_date: str, race_no: int,
             horse_nos: list[int]) -> dict[int, dict[str, list[str]]]:
    """trip_tags for a few runners of one race, in one read."""
    marks = ",".join("?" * len(horse_nos))
    got: dict[int, list[str]] = {}
    for row in conn.execute(f"SELECT horse_no, tag FROM runner_tags WHERE race_date = ?"
                            f" AND race_no = ? AND horse_no IN ({marks}) ORDER BY tag",
                            (race_date, race_no, *horse_nos)):
        got.setdefault(row["horse_no"], []).append(row["tag"])
    return {n: trip_tags(got.get(n, ())) for n in horse_nos}


def _positions(text: str | None) -> list[int]:
    return [int(x) for x in str(text or "").split() if x.isdigit()]


def run_detail(conn: Connection, r: Any, name: str) -> dict[str, Any]:
    """One past run as the phone shows it: where and how it finished, its gate,
    weight and running positions, the race's first four with theirs, and his
    own note on the run. `r` is a RunnerLine (query/race)."""
    run = {"race_date": r.race_date, "race_no": r.race_no, "horse_no": r.horse_no,
           "venue": r.venue, "course": r.course, "surface": r.surface, "going": r.going,
           "distance": r.distance, "race_class": r.race_class, "place": r.place,
           "place_code": r.place_code, "field_size": r.field_size, "win_odds": r.win_odds,
           "lengths_behind": r.lengths_behind, "jockey": r.jockey, "trainer": r.trainer,
           "draw": r.draw, "weight": r.actual_weight,
           "positions": list(r.running_positions or ()),
           "tags": trip_tags(r.tags)}
    # Who it ran against: the race's first four (8 Dec: "I would want to see what
    # the top 4 horses were"), and since 11 Dec where they were drawn, what they
    # carried and where they raced.
    run["top4"] = [{**dict(x), "positions": _positions(x["running_positions"])}
                   for x in conn.execute(
        "SELECT place, horse_no, horse_name, win_odds, draw, actual_weight AS weight,"
        " running_positions FROM runners WHERE race_date = ? AND race_no = ?"
        " AND place BETWEEN 1 AND 4 ORDER BY place, horse_no", (r.race_date, r.race_no))]
    # His own words on the run, beside its replay: the note says what he saw,
    # the video shows it again (10 Dec: "my notes are not enough").
    note = conn.execute("SELECT note FROM run_notes WHERE horse_name = ? AND race_date = ?"
                        " AND race_no = ?", (name, r.race_date, r.race_no)).fetchone()
    run["note"] = note["note"] if note else None
    return run


def profile(conn: Connection, name: str, *, today: str) -> dict[str, Any]:
    runs = [run_detail(conn, r, name)
            for r in race_q.get_horse_form(name, limit=3, before=today, conn=conn)]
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
