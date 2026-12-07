"""Which of the book's horses in a race are worth a bet: the book's tiers.

Asked for on 2026-10-05. The book had grown to 20-34 horses declared at every
meeting and 42 of the season's 54 races held two or more, so "this horse is in
my book" no longer told the owner which one to back. Measured that day
(docs/book-tiers.md), every book run since April against the closing tote:

    tier        what it is                                   A/E    runs
    NOTE        the owner wrote a trial note since its       1.81     25
                last run, before the race
    STANDOUT    a STANDOUT trial since its last run           1.34     23
    EXCUSE      booked for trouble: traffic, the draw, a      1.13    242
                wide trip, a slow start, a riding error
    QUIET       booked for anything else (improvement, a      0.86    197
                closing sectional, outran its price ...)
    STALE       three starts without a win since it was       0.82     75
                booked, renewed or last won

and HKJC's own words, read phrase by phrase, beat the price no more often than
chance. What the owner sees in a trial video is the one thing here the market
has not already priced.

A TRIAL NOTE COUNTS WHETHER OR NOT THE HORSE IS BOOKED (the owner's decision,
5 Oct). CAVAMAZING had a note on its 19 Sep trial, was never booked, and ran
on 1 Oct with nothing on any page to say so. So NOTE is read off `trial_notes`
directly; the book is not consulted for it. A note the system wrote ("System:
...") is not the owner's eye and never counts.

ONE TIER PER RUNNER, in the order above: a stale entry with a fresh trial note
is NOTE. A horse outside the book with the owner's note on its last start is
RUN_NOTE -- shown, quiet, unmeasured as a class (18 runs).

THE RUN NOTE TRAVELS WITH EVERY TIER (owner, 20 Nov 2026: "the run note seemed
to be disregarded"). It decided a tier only for a horse outside the book, and
most run-noted horses are in it -- 55 of the 79 next starts measured that day
-- so on every page the note on its last start vanished behind the entry's
tier. It is carried as `run_note` whatever the tier, and counts as his own
evidence on the desk (`banker_facts.evidence`). It does not change the tier:
over those 79 starts run notes won 8 where the price expected 7.6 (1.05) and
placed 27 against 22.7 (1.19), give or take 0.7 -- too few to rank. Like a
trial note, it counts only when written before the off.

7 DEC 2026: NOTHING HERE IS A BET ANY MORE, AND STALE IS ASLEEP. The trial
note was drawn from September's notes and `docs/book-tiers.md` named the
record from 7 Oct as its test: from then to 6 Dec it won 10 where the tote
expected 10.0 and placed 23 against 29.7 -- the price, against September's
1.55. So its action is "consider", like a standout trial's, until its record
since 7 Oct clears the price again (the chip carries that record now). And
STALE ("three starts without a win") muted horses that went on to win 25
where the price expected 20.2, so it is gone: the tier that sits back is
ASLEEP, three starts since booking and never placed, with nothing changed
since the last run to wake it (`query/book_state`). Every tier carries the
entry's `state` -- NEW, RAN WELL, WON, WON UP, ASLEEP, WOKEN -- which is what
colours the horse's name on every page.

AS AT THE RACE. Everything is read as it stood at the off: the last run before
the race, a note written before the off, an entry live that day, and its starts
counted from the day it was booked (or renewed) to the day before. The record
is the same function over every settled race since `RECORD_FROM`, so the
figure beside a chip is the one its rule has earned, and it moves with results.
"""
from __future__ import annotations

import bisect
import datetime as dt
import time
from collections import defaultdict
from typing import Any

from hkrd.query import blackbook_band, book_state, pool_returns, trials as trials_q
from hkrd.store.connect import Connection, db_file, get_conn

__all__ = ["TIERS", "LABEL", "ACTION", "EXCUSE_TAGS", "TESTED_STARTS",
           "RECORD_FROM", "TEST_FROM", "RECENT_DAYS", "classify", "for_meeting",
           "tiers_for", "race_line", "record", "entry_states", "asleep_entries"]

TIERS = ("NOTE", "STANDOUT", "EXCUSE", "QUIET", "ASLEEP", "RUN_NOTE")
LABEL = {"NOTE": "Trial note", "STANDOUT": "Standout trial", "EXCUSE": "Excuse",
         "QUIET": "Quiet", "ASLEEP": "Asleep", "RUN_NOTE": "Run note"}
# What the tier asks of the owner. Nothing is a bet: the trial note was until
# 7 Dec 2026, and its record since its test began (7 Oct) is the price.
ACTION = {"NOTE": "consider", "STANDOUT": "consider", "EXCUSE": "watch",
          "QUIET": "quiet", "ASLEEP": "quiet", "RUN_NOTE": "quiet"}
EXCUSE_TAGS = frozenset({"traffic", "bad_draw", "bad_run", "slow_start",
                         "jockey_error"})
# Starts since booking (or renewing) with no place before an entry is ASLEEP
# (`query/book_state.ASLEEP_AFTER`). Kept under its old name for the page and
# the jobs that quote it. Asleep is muted, never closed: closing is the
# owner's button, and renewing counts the starts again from that day.
TESTED_STARTS = book_state.ASLEEP_AFTER
# The owner's book as it stands began in April 2026; nothing before is a run
# of this book.
RECORD_FROM = "2026-04-01"
# The day the tiers' own test began (docs/book-tiers.md: "the record from 7 Oct
# on is the test"), and the recent window beside it, so a tier that stops
# working shows it within a month rather than hiding inside six.
TEST_FROM = "2026-10-07"
RECENT_DAYS = 60

_SYSTEM_NOTE = "System:"
_HKT = dt.timedelta(hours=8)


def _off_utc(race_date: str, off_time: str | None) -> dt.datetime:
    """The off in UTC, which is what `written_at` is in. A card with no off
    time is taken at noon, before any meeting's first race."""
    hh, mm = (off_time or "12:00").split(":")[:2]
    return (dt.datetime.fromisoformat(race_date)
            + dt.timedelta(hours=int(hh), minutes=int(mm)) - _HKT)


def _written(ts: str) -> dt.datetime:
    t = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return t.replace(tzinfo=None) - (t.utcoffset() or dt.timedelta(0))


def classify(*, entry: dict | None, starts: int, notes: list[dict],
             standout: dict | None, run_note: dict | None,
             state: dict | None = None) -> dict[str, Any] | None:
    """One runner's tier from what stood at the off, or None when it has none.

    `entry` is the live book entry (with `tags`), `starts` its starts since it
    was booked or renewed, `notes` the owner's trial notes since the last run
    (newest first), `standout` a STANDOUT trial since the last run, `run_note`
    the owner's note on the last start, `state` the entry's state at the race
    (`query/book_state`), which decides ASLEEP and rides on the tier.
    """
    asleep = bool(entry and state and state["state"] == "ASLEEP")
    if notes:
        tier = "NOTE"
    elif entry and standout:
        tier = "STANDOUT"
    elif asleep:
        tier = "ASLEEP"
    elif entry and EXCUSE_TAGS & set(entry["tags"]):
        tier = "EXCUSE"
    elif entry:
        tier = "QUIET"
    elif run_note:
        tier = "RUN_NOTE"
    else:
        return None
    return {"tier": tier, "label": LABEL[tier], "action": ACTION[tier],
            "note": notes[0] if notes else None,
            "notes": len(notes),
            "standout": standout, "run_note": run_note,
            "entry_id": entry["id"] if entry else None,
            "in_book": entry is not None, "starts": starts if entry else None,
            "state": state if entry else None,
            "excuse": sorted(EXCUSE_TAGS & set(entry["tags"])) if entry else [],
            "booking": _booking(entry) if entry else None}


def _booking(entry: dict) -> dict[str, Any]:
    """Why this horse is in the book, for the chip's panel: who booked it, off
    which run, and the reason as written. The chip's figure is the TIER's
    record (every runner in it since RECORD_FROM); this is the horse's own
    case, which the owner asked to see on the chip (9 Nov: "I only see the
    A/E thing")."""
    date, race_no = entry.get("source_date"), entry.get("source_race_no")
    if not date and entry.get("source_race"):
        # A legacy entry kept only the typed 'YYYY-MM-DD Rn'.
        head, _, tail = entry["source_race"].strip().partition(" R")
        if len(head) == 10 and head[4] == "-":
            date, race_no = head, int(tail) if tail.isdigit() else race_no
    return {"origin": entry.get("origin") or "owner",
            "adopted_date": entry.get("adopted_date"),
            "added_date": entry.get("added_date"),
            "source_date": date, "source_race_no": race_no,
            "reasoning": (entry.get("reasoning") or "").strip() or None,
            "tags": sorted(entry.get("tags") or [])}


# --- reading the database ---------------------------------------------------

def _marks(n: int) -> str:
    return ",".join("?" * n)


def _runs(conn: Connection, names: list[str], before: str) -> dict[str, list[tuple]]:
    """Every finished run per horse before `before`, oldest first, as
    (race_date, race_no, place)."""
    out: dict[str, list[tuple]] = defaultdict(list)
    for r in conn.execute(
            f"SELECT horse_name, race_date, race_no, place FROM runners "
            f"WHERE horse_name IN ({_marks(len(names))}) AND race_date < ? "
            f"AND place IS NOT NULL ORDER BY race_date, race_no", [*names, before]):
        out[r[0]].append((r[1], r[2], r[3]))
    return out


def _entries(conn: Connection, names: list[str]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in conn.execute(f"""
            SELECT b.id, b.horse_name, b.added_date, b.renewed_date, b.status,
                   b.closed_date, b.source_date, b.source_race_no, b.origin,
                   b.adopted_date, b.reasoning, b.source_race,
                   (SELECT group_concat(t.tag) FROM blackbook_tags t
                     WHERE t.id = b.id) tag_csv
            FROM blackbook b WHERE b.horse_name IN ({_marks(len(names))})""", names):
        e = dict(r)
        e["tags"] = (e.pop("tag_csv") or "").split(",") if r["tag_csv"] else []
        out[e["horse_name"]].append(e)
    return out


def _notes(conn: Connection, names: list[str]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in conn.execute(
            f"SELECT horse_name, trial_date, trial_no, note, written_at, asked, "
            f"response FROM trial_notes WHERE horse_name IN ({_marks(len(names))}) "
            f"AND note NOT LIKE '{_SYSTEM_NOTE}%' ORDER BY trial_date DESC, trial_no DESC",
            names):
        out[r["horse_name"]].append(dict(r))
    return out


def _run_notes(conn: Connection, names: list[str]) -> dict[tuple[str, str, int], dict]:
    return {(r["horse_name"], r["race_date"], r["race_no"]): dict(r)
            for r in conn.execute(
                f"SELECT horse_name, race_date, race_no, note, written_at FROM run_notes "
                f"WHERE horse_name IN ({_marks(len(names))}) "
                f"AND note NOT LIKE '{_SYSTEM_NOTE}%'", names)}


def _standouts(conn: Connection, names: list[str], since: str) -> dict[str, list[dict]]:
    """STANDOUT trials per horse, rated by the one engine every page uses."""
    out: dict[str, list[dict]] = defaultdict(list)
    for r in conn.execute(
            f"{trials_q._BATCH_SQL} WHERE t.horse_name IN ({_marks(len(names))}) "
            f"AND t.trial_date >= ?", [*names, since]):
        q = trials_q._runner(r, r["field_size"], r["best_time"])
        if q["quality_band"] == "STANDOUT":
            out[q["horse_name"]].append({"trial_date": q["trial_date"],
                                         "trial_no": q["trial_no"], "venue": q["venue"],
                                         "comment": q["comment"]})
    return out


def _live(e: dict, date: str) -> bool:
    """`blackbook_band.LIVE_AT_RACE_SQL`, in Python: booked by the race day and
    not closed before it, a close nobody dated read as closed on
    `blackbook_band.UNDATED_CLOSE`, the name the band's SQL reads. It read that
    day as never closed ("9999"), so a hand-retired legacy entry got a chip on
    today's card while the band beside it said the entry was not live."""
    return e["added_date"] <= date and (
        e["status"] == "active"
        or (e["closed_date"] or blackbook_band.UNDATED_CLOSE) > date)


def _tiers(conn: Connection, runs: list[dict], *, detail: bool = False
           ) -> dict[tuple, dict]:
    """Tier for each of `runs` (race_date, race_no, horse_no, horse_name,
    off_time), keyed (race_date, race_no, horse_no). A handful of queries
    however many meetings are asked about. `detail` adds each booked horse's
    class ladder (`book_state.ladder`), which a card shows and the record does
    not need."""
    if not runs:
        return {}
    names = sorted({r["horse_name"] for r in runs})
    latest = max(r["race_date"] for r in runs)
    earliest = min(r["race_date"] for r in runs)
    history = _runs(conn, names, latest)
    entries = _entries(conn, names)
    notes = _notes(conn, names)
    run_notes = _run_notes(conn, names)
    book_names = [n for n in names if entries.get(n)]
    # A trial since the last run is at most a few months before the race.
    since = (dt.date.fromisoformat(earliest) - dt.timedelta(days=400)).isoformat()
    standouts = _standouts(conn, book_names, since) if book_names else {}
    seen = []
    for r in runs:
        name, date = r["horse_name"], r["race_date"]
        past = history.get(name, [])
        i = bisect.bisect_left(past, (date, 0))
        last = past[i - 1][0] if i else None
        off = _off_utc(date, r.get("off_time"))
        mine = [n for n in notes.get(name, [])
                if (last is None or n["trial_date"] > last) and n["trial_date"] < date
                and _written(n["written_at"]) < off]
        # The owner's own (or adopted) entry before the system's, the newest
        # first: two sorts, the second stable.
        live = sorted((e for e in entries.get(name, []) if _live(e, date)),
                      key=lambda e: e["added_date"], reverse=True)
        live.sort(key=lambda e: e["origin"] != "owner" and not e["adopted_date"])
        entry = live[0] if live else None
        standout = next((s for s in standouts.get(name, [])
                         if (last is None or s["trial_date"] > last)
                         and s["trial_date"] < date), None) if entry else None
        run_note = run_notes.get((name, last, past[i - 1][1])) if last else None
        if run_note and _written(run_note["written_at"]) >= off:
            run_note = None             # written after the off: hindsight
        seen.append((r, entry, mine, standout, run_note))
    # Every booked runner's state in one pass: the same rule the band colours
    # the name by, told about the note this tier already counted.
    booked = [(r, e, m) for r, e, m, _, _ in seen if e]
    states = book_state.for_rows(conn, [
        {**e, "race_date": r["race_date"], "race_no": r["race_no"],
         "note_since_last": bool(m)} for r, e, m in booked])
    state_of = {id(r): s for (r, _, _), s in zip(booked, states)}
    ladders = (book_state.ladder(conn, [r["horse_name"] for r, _, _ in booked],
                                 before=latest) if detail and booked else {})
    out: dict[tuple, dict] = {}
    for r, entry, mine, standout, run_note in seen:
        state = state_of.get(id(r))
        t = classify(entry=entry, starts=state["starts"] if state else 0, notes=mine,
                     standout=standout, run_note=run_note, state=state)
        if t:
            if detail and entry:
                t["ladder"] = ladders.get(r["horse_name"], [])
            out[(r["race_date"], r["race_no"], r["horse_no"])] = t
    return out


def tiers_for(runs: list[dict[str, Any]], *, conn: Connection) -> dict[tuple, dict]:
    """Tier as at its own race for each of `runs` (race_date, race_no, horse_no,
    horse_name, off_time), keyed (race_date, race_no, horse_no): the same rule
    as a card's, asked of any runs. The ledger's bankers are read with it
    (`query/ticket_ledger`)."""
    return _tiers(conn, runs)


_CARD_SQL = """
    SELECT r.race_date, r.race_no, r.horse_no, r.horse_name, a.off_time
    FROM runners r JOIN races a USING (race_date, race_no)
    WHERE r.race_date = ? AND coalesce(r.place_code, '') NOT LIKE 'W%'
"""


def for_meeting(date: str, *, conn: Connection | None = None,
                with_record: bool = True) -> dict[tuple[int, int], dict[str, Any]]:
    """{(race_no, horse_no): tier} for every runner on a card that has one,
    each carrying its tier's record when `with_record`."""
    own = conn is None
    conn = conn or get_conn()
    try:
        runs = [dict(r) for r in conn.execute(_CARD_SQL, (date,))]
        tiers = _tiers(conn, runs, detail=True)
        rec = record(conn=conn) if with_record and tiers else {}
    finally:
        if own:
            conn.close()
    return {(k[1], k[2]): {**t, "record": rec.get(t["tier"])} for k, t in tiers.items()}


# The race line names the book's horses by what they have done since booked,
# the ones that have delivered first.
_LINE_STATES = (("WON", "won since booked"), ("RAN_WELL", "ran well"),
                ("WOKEN", "woken"), ("NEW", "new"),
                ("WON_UP", "won, now up in class"), ("ASLEEP", "asleep"))


def race_line(runners: list[dict[str, Any]]) -> dict[str, Any] | None:
    """One race's book in a sentence: what to consider, and what each of the
    book's horses has done since it was booked.

    `runners` each carry `horse_no`, `horse_name` and `book_tier` (or None).
    None when nothing in the race has a tier. Nothing here is a bet: the trial
    note and the standout trial are worth a look, and say why.
    """
    tiered = [(r, r["book_tier"]) for r in runners if r.get("book_tier")]
    if not tiered:
        return None
    by = defaultdict(list)
    for r, t in tiered:
        by[t["tier"]].append(r)
    notes, standouts = by["NOTE"], by["STANDOUT"]
    watch = by["EXCUSE"]
    quiet = len(by["QUIET"]) + len(by["ASLEEP"]) + len(by["RUN_NOTE"])
    booked = sum(1 for _, t in tiered if t["in_book"])
    nos = lambda rs: ", ".join(f"#{r['horse_no']}" for r in sorted(rs, key=lambda r: r["horse_no"]))
    parts = []
    if notes:
        parts.append(f"consider {nos(notes)}"
                     + (" (your trial note since its last run)" if len(notes) == 1
                        else " (your trial notes since their last run)"))
    if standouts:
        parts.append(f"consider {nos(standouts)} (standout trial)")
    states: dict[str, list] = defaultdict(list)
    for r, t in tiered:
        if t.get("in_book") and t.get("state"):
            states[t["state"]["state"]].append(r)
    for key, words in _LINE_STATES:
        if states.get(key):
            parts.append(f"{words} {nos(states[key])}")
    return {"booked": booked,
            "consider": [r["horse_no"] for r in notes + standouts],
            "watch": [r["horse_no"] for r in watch], "quiet": quiet,
            "states": {k: [r["horse_no"] for r in v] for k, v in states.items()},
            "tone": "consider" if notes or standouts else "quiet",
            "text": (f"Book {booked} here" if booked else "Not in your book")
                    + (": " + "; ".join(parts) if parts else "") + "."}


# --- the record ---------------------------------------------------------------

_RECORD_RUNS_SQL = f"""
    WITH book AS (
        SELECT race_date, race_no,
               sum(CASE WHEN win_odds > 1 THEN 1.0 / win_odds END) overround
        FROM runners WHERE race_date >= ? AND place IS NOT NULL
        GROUP BY race_date, race_no)
    SELECT r.race_date, r.race_no, r.horse_no, r.horse_name, a.off_time,
           r.place, r.win_odds, k.overround
    FROM runners r
    JOIN races a USING (race_date, race_no)
    JOIN book k USING (race_date, race_no)
    WHERE r.race_date >= ? AND r.place IS NOT NULL
      AND r.horse_name IN (
          SELECT horse_name FROM blackbook
          UNION SELECT horse_name FROM trial_notes WHERE note NOT LIKE '{_SYSTEM_NOTE}%'
          UNION SELECT horse_name FROM run_notes WHERE note NOT LIKE '{_SYSTEM_NOTE}%')
"""

_RECORD_MARK_SQL = """
SELECT (SELECT max(rowid) FROM runners),
       (SELECT count(*) || ',' || coalesce(max(written_at), '') FROM trial_notes),
       (SELECT count(*) || ',' || coalesce(max(written_at), '') FROM run_notes),
       (SELECT count(*) || ',' || coalesce(max(added_date), '') || ','
               || coalesce(max(closed_date), '') || ',' || coalesce(max(renewed_date), '')
               || ',' || sum(status = 'active') FROM blackbook),
       (SELECT count(*) FROM blackbook_tags),
       (SELECT max(rowid) FROM trials)
"""
_KEPT: dict[str, tuple[tuple, float, dict]] = {}
_KEEP_FOR = 3600.0


def record(*, conn: Connection | None = None, today: str | None = None
           ) -> dict[str, dict[str, Any]]:
    """{tier: record} over every settled run since RECORD_FROM, tiered as at
    its own off: runs, won, expected, A/E, top3 and $1 returned in WIN, PLACE,
    QIN and QPL (`query/pool_returns`), plus the same since TEST_FROM and over
    the last RECENT_DAYS as `windows`. Kept until a result, a note or the book
    changes (an hour at most)."""
    today = today or dt.date.today().isoformat()
    recent = (dt.date.fromisoformat(today) - dt.timedelta(days=RECENT_DAYS)).isoformat()
    own = conn is None
    conn = conn or get_conn()
    try:
        where = db_file(conn)
        mark = (*conn.execute(_RECORD_MARK_SQL).fetchone(), today)
        kept = _KEPT.get(where)
        if where and kept and kept[0] == mark and time.monotonic() - kept[1] < _KEEP_FOR:
            return kept[2]
        rows = [dict(r) for r in conn.execute(_RECORD_RUNS_SQL, (RECORD_FROM, RECORD_FROM))]
        tiers = _tiers(conn, rows)
        money = pool_returns.returns(conn, RECORD_FROM)
    finally:
        if own:
            conn.close()
    acc: dict[str, list[dict[str, Any]]] = {t: [] for t in TIERS}
    for r in rows:
        key = (r["race_date"], r["race_no"], r["horse_no"])
        t = tiers.get(key)
        if not t or not r["win_odds"] or r["win_odds"] <= 1 or not r["overround"]:
            continue
        acc[t["tier"]].append({"race_date": r["race_date"], "won": r["place"] == 1,
                               "top3": r["place"] <= 3, "money": money.get(key),
                               "expected": 1.0 / r["win_odds"] / r["overround"]})
    out = {}
    for t, items in acc.items():
        out[t] = {**pool_returns.summary(items), "since": RECORD_FROM, "windows": [
            {"key": "test", "label": "since 7 Oct", "from": TEST_FROM,
             **pool_returns.summary(i for i in items if i["race_date"] >= TEST_FROM)},
            {"key": "recent", "label": f"last {RECENT_DAYS} days", "from": recent,
             **pool_returns.summary(i for i in items if i["race_date"] >= recent)}]}
    if where:
        _KEPT[where] = (mark, time.monotonic(), out)
    return out


def entry_states(*, today: str | None = None, conn: Connection | None = None
                 ) -> dict[str, dict[str, Any]]:
    """{entry id: state} for every live entry as it stands (`book_state.current`):
    what colours its name on the Blackbook page."""
    own = conn is None
    conn = conn or get_conn()
    try:
        live = [dict(r) for r in conn.execute(
            "SELECT id, horse_name, added_date, renewed_date, source_date, "
            "source_race_no FROM blackbook WHERE status = 'active'")]
        return book_state.current(conn, live, today=today)
    finally:
        if own:
            conn.close()


def asleep_entries(*, today: str | None = None, conn: Connection | None = None
                   ) -> dict[str, int]:
    """{entry id: starts since booked} for every live entry that is ASLEEP as
    it stands -- three starts since booked or renewed, never placed, nothing
    changed since its last run. The Blackbook page's ASLEEP mark, beside RENEW."""
    return {i: s["starts"] for i, s in entry_states(today=today, conn=conn).items()
            if s["state"] == "ASLEEP"}
