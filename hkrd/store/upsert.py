"""Writers. Every one takes a list of plain dicts and is idempotent.

`INSERT ... ON CONFLICT DO UPDATE` throughout, so re-running a scrape after a
partial failure converges rather than duplicating. Every writer returns the row
count it wrote, because a job that reports nothing looks identical whether it
worked or silently did nothing — which is how the old pace column emptied for
weeks without anyone noticing.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from typing import Any

from . import coerce

__all__ = [
    "upsert_races", "upsert_runners", "upsert_dividends",
    "upsert_comments", "upsert_odds_snapshots", "upsert_odds_pairs",
    "upsert_odds_doubles", "upsert_pool_turnover",
    "upsert_trials", "upsert_vet_records", "upsert_market_close",
    "upsert_standard_times",
]

Row = dict[str, Any]


def _upsert(
    conn: sqlite3.Connection, table: str, cols: Sequence[str],
    keys: Sequence[str], rows: Sequence[Row],
) -> int:
    """Generic idempotent write. A non-key column is refreshed on conflict WHEN
    THE INCOMING ROW HAS A VALUE FOR IT, and left alone when it does not.

    The distinction is the whole point. One runner is written by two different
    scrapes: the racecard the day before carries the draw, the gear and the
    rating and knows no result; the result afterwards carries the placing, the
    time and the sectionals and has no gear column at all. A plain
    `SET c = excluded.c` therefore had the result ERASE the gear and the rating
    that the card had supplied — 0% of July 2026 runners had gear on record,
    47% in June, ~86% in every month whose card was never overwritten.

    Nothing errored, because nothing was wrong with either scrape. A NULL
    arriving from a narrower source means "this source does not carry that
    field", never "the value is now unknown", so it must not overwrite one that
    is already stored. Correcting a value to blank is not a thing any of these
    scrapes do; adding a field a previous scrape lacked is.
    """
    if not rows:
        return 0
    updates = [c for c in cols if c not in keys]
    sql = (
        f"INSERT INTO {table} ({', '.join(cols)}) "
        f"VALUES ({', '.join('?' for _ in cols)}) "
        f"ON CONFLICT ({', '.join(keys)}) DO UPDATE SET "
        + ", ".join(f"{c} = coalesce(excluded.{c}, {table}.{c})" for c in updates)
    ) if updates else (
        f"INSERT INTO {table} ({', '.join(cols)}) "
        f"VALUES ({', '.join('?' for _ in cols)}) "
        f"ON CONFLICT ({', '.join(keys)}) DO NOTHING"
    )
    conn.executemany(sql, [tuple(r.get(c) for c in cols) for r in rows])
    return len(rows)


# HK has two tracks and a small set of rail configurations. They are stored in
# separate columns and the values do not overlap, so a swap is detectable --
# and worth detecting: the legacy migration had them the wrong way round for
# all 1,712 races. SARR's Happy Valley style modifier never fired once, and its
# venue-mismatch weight penalised a change of RAIL rather than a change of
# TRACK, moving 23.5% of rankings and the top pick in 139 races. Nothing
# errored; every page just quietly said COURSE HV.
VENUES = frozenset({"ST", "HV"})


def _check_venue(row: dict) -> None:
    venue, course = row.get("venue"), row.get("course")
    if venue and venue not in VENUES:
        raise ValueError(
            f"venue must be one of {sorted(VENUES)}, got {venue!r} "
            f"(course is {course!r} -- are the two columns swapped?)")
    if course and course in VENUES:
        raise ValueError(
            f"course holds a venue code {course!r} -- the columns are swapped")


def upsert_races(conn: sqlite3.Connection, rows: Sequence[Row]) -> int:
    prepared = []
    for r in rows:
        # HKJC's phrase in, one vocabulary out: see coerce.to_race_class. A
        # caller may also say `restricted` itself; the phrase wins when it
        # can tell.
        race_class, restricted = coerce.to_race_class(r.get("race_class"))
        prepared.append({
            "race_date": coerce.to_date(r.get("race_date")),
            "race_no": coerce.to_int(r.get("race_no"), field="race_no"),
            "venue": r.get("venue"),
            "course": r.get("course"),
            "surface": r.get("surface"),
            "going": r.get("going"),
            "distance": coerce.to_int(r.get("distance"), field="distance"),
            "race_class": race_class,
            "race_name": r.get("race_name"),
            "off_time": r.get("off_time"),
            "restricted": restricted if restricted is not None else r.get("restricted"),
        })
    for row in prepared:
        _check_venue(row)
    cols = ["race_date", "race_no", "venue", "course", "surface", "going",
            "distance", "race_class", "race_name", "off_time", "restricted"]
    return _upsert(conn, "races", cols, ["race_date", "race_no"], prepared)


def upsert_runners(conn: sqlite3.Connection, rows: Sequence[Row]) -> int:
    prepared = []
    for r in rows:
        place, code, dead_heat = coerce.to_place(r.get("place"))
        prepared.append({
            "race_date": coerce.to_date(r.get("race_date")),
            "race_no": coerce.to_int(r.get("race_no"), field="race_no"),
            "horse_no": coerce.to_int(r.get("horse_no"), field="horse_no"),
            "horse_name": (r.get("horse_name") or "").strip().upper(),
            "place": place,
            "place_code": code,
            "dead_heat": int(dead_heat),
            "finish_time": coerce.parse_finish_time(r.get("finish_time")),
            "lengths_behind": coerce.parse_lbw(r.get("lengths_behind")),
            "draw": coerce.to_int(r.get("draw"), field="draw"),
            "jockey": r.get("jockey"),
            "trainer": r.get("trainer"),
            "actual_weight": coerce.to_int(r.get("actual_weight"), field="actual_weight"),
            "declared_weight": coerce.to_int(r.get("declared_weight"), field="declared_weight"),
            "gear": coerce.parse_gear(r.get("gear")),
            "rating": coerce.to_int(r.get("rating"), field="rating"),
            "win_odds": coerce.to_odds(r.get("win_odds")),
            "section_times": r.get("section_times"),
            "running_positions": r.get("running_positions"),
        })
    cols = ["race_date", "race_no", "horse_no", "horse_name", "place", "place_code",
            "dead_heat", "finish_time", "lengths_behind", "draw", "jockey", "trainer",
            "actual_weight", "declared_weight", "gear", "rating", "win_odds",
            "section_times", "running_positions"]
    n = _upsert(conn, "runners", cols, ["race_date", "race_no", "horse_no"], prepared)
    # A horse that finished was not withdrawn. The card records a withdrawal
    # as WX before the race (`jobs/scrape_meeting.store_card`), and a result's
    # blank code cannot overwrite it under the rule above -- so a placing
    # clears it here, and a card that marked the wrong horse cannot outlive
    # the result.
    conn.executemany(
        "UPDATE runners SET place_code = NULL WHERE race_date = ? AND race_no = ? "
        "AND horse_no = ? AND place IS NOT NULL AND place_code LIKE 'W%'",
        [(p["race_date"], p["race_no"], p["horse_no"]) for p in prepared
         if p["place"] is not None])
    return n


def upsert_dividends(conn: sqlite3.Connection, rows: Sequence[Row]) -> int:
    prepared = [{
        "race_date": coerce.to_date(r.get("race_date")),
        "race_no": coerce.to_int(r.get("race_no"), field="race_no"),
        "pool": (r.get("pool") or "").strip().upper(),
        "combination": str(r.get("combination") or "").strip(),
        "dividend_per_10": coerce.to_odds(r.get("dividend_per_10")),
        "kind": r.get("kind"),
    } for r in rows]
    cols = ["race_date", "race_no", "pool", "combination", "dividend_per_10", "kind"]
    return _upsert(conn, "dividends", cols,
                   ["race_date", "race_no", "pool", "combination"], prepared)


def upsert_comments(conn: sqlite3.Connection, rows: Sequence[Row]) -> int:
    prepared = [{
        "race_date": coerce.to_date(r.get("race_date")),
        "race_no": coerce.to_int(r.get("race_no"), field="race_no"),
        "horse_no": coerce.to_int(r.get("horse_no"), field="horse_no"),
        "comment_text": r.get("comment_text"),
        "source": r.get("source") or "incident",
    } for r in rows]
    cols = ["race_date", "race_no", "horse_no", "comment_text", "source"]
    return _upsert(conn, "runner_comments", cols,
                   ["race_date", "race_no", "horse_no", "source"], prepared)


def upsert_odds_snapshots(conn: sqlite3.Connection, rows: Sequence[Row]) -> int:
    """Append-only in practice: captured_at is part of the key, and nothing
    in this system is ever permitted to delete from this table."""
    prepared = [{
        "race_date": coerce.to_date(r.get("race_date")),
        "race_no": coerce.to_int(r.get("race_no"), field="race_no"),
        "horse_no": coerce.to_int(r.get("horse_no"), field="horse_no"),
        "captured_at": r.get("captured_at"),
        "win_odds": coerce.to_odds(r.get("win_odds")),
        "place_odds": coerce.to_odds(r.get("place_odds")),
    } for r in rows]
    cols = ["race_date", "race_no", "horse_no", "captured_at", "win_odds", "place_odds"]
    return _upsert(conn, "odds_snapshots", cols,
                   ["race_date", "race_no", "horse_no", "captured_at"], prepared)


def upsert_trials(conn: sqlite3.Connection, rows: Sequence[Row]) -> int:
    prepared = []
    for r in rows:
        place, _code, _dh = coerce.to_place(r.get("place"))
        prepared.append({
            "trial_date": coerce.to_date(r.get("trial_date")),
            "trial_no": coerce.to_int(r.get("trial_no"), field="trial_no"),
            "horse_name": (r.get("horse_name") or "").strip().upper(),
            "place": place,
            "finish_time": coerce.parse_finish_time(r.get("finish_time")),
            "section_times": r.get("section_times"),
            "running_positions": r.get("running_positions"),
            "venue": r.get("venue"),
            "surface": r.get("surface"),
            "course": r.get("course"),
            "distance": coerce.to_int(r.get("distance"), field="distance"),
            "going": r.get("going"),
            "jockey": r.get("jockey"),
            "trainer": r.get("trainer"),
            "draw": coerce.to_int(r.get("draw"), field="draw"),
            # The scrape hands over HKJC's text ("1-1/4", "N"), the legacy
            # import a number; the results' parser reads both.
            "lengths_behind": coerce.parse_lbw(r.get("lengths_behind")),
            "gear": coerce.parse_gear(r.get("gear")),
            "comment_text": r.get("comment_text"),
        })
    for row in prepared:
        _check_trial_venue(row)
    cols = ["trial_date", "trial_no", "horse_name", "place", "finish_time",
            "section_times", "running_positions", "venue", "course", "surface",
            "distance", "going", "jockey", "trainer", "draw",
            "lengths_behind", "gear", "comment_text"]
    return _upsert(conn, "trials", cols,
                   ["trial_date", "venue", "trial_no", "horse_name"], prepared)


# Trials run at three tracks where races run at two: Conghua has no meetings.
TRIAL_VENUES = frozenset({"ST", "HV", "CH"})
_TRIAL_COURSES = (("SHA TIN", "ST"), ("HAPPY VALLEY", "HV"), ("CONGHUA", "CH"))


def _check_trial_venue(row: dict) -> None:
    """A trial's venue is part of its batch's key (schema.sql), so a wrong one
    is a different batch, not just a wrong label.

    The legacy import wrote 'HV' for every trial not at Sha Tin, so 3,342
    Conghua trials were filed under Happy Valley. A scrape of the same day,
    which writes 'CH', would then have added every runner a second time
    instead of updating it. So a venue that the course contradicts is refused.
    """
    venue, course = row.get("venue"), (row.get("course") or "").upper()
    if venue not in TRIAL_VENUES:
        raise coerce.CoerceError(
            f"trial venue must be one of {sorted(TRIAL_VENUES)}, got {venue!r} "
            f"({row.get('trial_date')} T{row.get('trial_no')} "
            f"{row.get('horse_name')})")
    named = next((v for word, v in _TRIAL_COURSES if word in course), None)
    if named and named != venue:
        raise coerce.CoerceError(
            f"trial venue {venue!r} but course {row.get('course')!r} is at "
            f"{named} ({row.get('trial_date')} T{row.get('trial_no')})")


VET_COLS = ("race_date", "race_no", "horse_no", "horse_name", "record_date",
            "detail", "passed_date", "category")

# Every SET reads the row as it was BEFORE this update, so the three card
# columns are compared against the stored date, not against each other.
VET_UPSERT_SQL = f"""
    INSERT INTO vet_records ({', '.join(VET_COLS)})
    VALUES ({', '.join('?' for _ in VET_COLS)})
    ON CONFLICT (horse_name, record_date, detail) DO UPDATE SET
      race_no     = CASE WHEN excluded.race_date < vet_records.race_date
                         THEN excluded.race_no ELSE vet_records.race_no END,
      horse_no    = CASE WHEN excluded.race_date < vet_records.race_date
                         THEN excluded.horse_no ELSE vet_records.horse_no END,
      race_date   = min(excluded.race_date, vet_records.race_date),
      passed_date = coalesce(excluded.passed_date, vet_records.passed_date),
      category    = coalesce(excluded.category, vet_records.category)
"""


def upsert_vet_records(conn: sqlite3.Connection, rows: Sequence[Row]) -> int:
    """One row per veterinary NOTE, not per horse.

    A horse can carry several and collapsing them to the most recent loses the
    pattern that makes them worth reading — three bleeding notes in a season
    say something one does not.

    And one row per note, not per time it was READ. HKJC's vet page lists a
    declared runner's whole history, so every card the horse is declared on
    hands over the same notes again. The key is the note itself; the card is
    kept as the EARLIEST one it was read from, whatever order the pages are
    scraped in, so a re-scrape or a backfill changes nothing. A clearance
    arriving on a later page fills `passed_date` and a page without one never
    blanks it, the same rule `_upsert` applies to every table.
    """
    prepared = []
    for r in rows:
        detail = (r.get("detail") or "").strip()
        if not detail or not r.get("record_date"):
            continue                    # a note with no text or no date is
                                        # not a record of anything
        prepared.append({
            "race_date": coerce.to_date(r.get("race_date")),
            "race_no": coerce.to_int(r.get("race_no"), field="race_no"),
            "horse_no": coerce.to_int(r.get("horse_no"), field="horse_no"),
            "horse_name": (r.get("horse_name") or "").strip().upper(),
            "record_date": coerce.to_date(r.get("record_date")),
            "detail": detail,
            "passed_date": coerce.to_date(r.get("passed_date")),
            "category": r.get("category"),
        })
    if not prepared:
        return 0
    conn.executemany(VET_UPSERT_SQL,
                     [tuple(r[c] for c in VET_COLS) for r in prepared])
    return len(prepared)


def upsert_market_close(conn: sqlite3.Connection, rows: Sequence[Row]) -> int:
    """When HKJC actually shut the betting on a race.

    Written once per race, by the first capture that sees the pool stop
    selling. `_upsert` leaves a stored value alone when the incoming row has
    none, and the key is (date, race) — so a second sighting refreshes the
    status text but the `closed_at` of the FIRST sighting is the one kept,
    which is the one nearest the true close.
    """
    prepared = [{
        "race_date": coerce.to_date(r.get("race_date")),
        "race_no": coerce.to_int(r.get("race_no"), field="race_no"),
        "closed_at": r.get("closed_at"),
        "status": (r.get("status") or "").strip() or None,
    } for r in rows]
    return _upsert(conn, "market_close",
                   ["race_date", "race_no", "closed_at", "status"],
                   ["race_date", "race_no"], prepared)


def upsert_odds_pairs(conn: sqlite3.Connection, rows: Sequence[Row]) -> int:
    """Quinella / quinella-place matrices. Append-only, like the win/place
    snapshots: captured_at is part of the key and nothing deletes from here."""
    prepared = [{
        "race_date": coerce.to_date(r.get("race_date")),
        "race_no": coerce.to_int(r.get("race_no"), field="race_no"),
        "pool": (r.get("pool") or "").strip().upper(),
        "horse_a": coerce.to_int(r.get("horse_a"), field="horse_a"),
        "horse_b": coerce.to_int(r.get("horse_b"), field="horse_b"),
        "captured_at": r.get("captured_at"),
        "odds": coerce.to_odds(r.get("odds")),
    } for r in rows]
    cols = ["race_date", "race_no", "pool", "horse_a", "horse_b", "captured_at", "odds"]
    return _upsert(conn, "odds_pairs", cols,
                   ["race_date", "race_no", "pool", "horse_a", "horse_b", "captured_at"],
                   prepared)


def upsert_odds_doubles(conn: sqlite3.Connection, rows: Sequence[Row]) -> int:
    """Doubles grids. Append-only, keyed on captured_at like every other price.

    horse_first and horse_second are written AS GIVEN. `upsert_odds_pairs`
    stores its pair with horse_a < horse_b so one quinella cannot have two
    contradictory rows; doing the same here would be a bug, because a double IS
    ordered -- first-leg 3 with second-leg 7 is a different bet at a different
    price from 7 then 3, and sorting would leave whichever was written last
    standing for both.
    """
    prepared = [{
        "race_date": coerce.to_date(r.get("race_date")),
        "leg_no": coerce.to_int(r.get("leg_no"), field="leg_no"),
        "race_first": coerce.to_int(r.get("race_first"), field="race_first"),
        "race_second": coerce.to_int(r.get("race_second"), field="race_second"),
        "horse_first": coerce.to_int(r.get("horse_first"), field="horse_first"),
        "horse_second": coerce.to_int(r.get("horse_second"), field="horse_second"),
        "captured_at": r.get("captured_at"),
        "odds": coerce.to_odds(r.get("odds")),
    } for r in rows]
    cols = ["race_date", "leg_no", "race_first", "race_second",
            "horse_first", "horse_second", "captured_at", "odds"]
    return _upsert(conn, "odds_doubles", cols,
                   ["race_date", "leg_no", "horse_first", "horse_second",
                    "captured_at"], prepared)


def upsert_pool_turnover(conn: sqlite3.Connection, rows: Sequence[Row]) -> int:
    """How much money each pool holds, at one moment.

    Turnover only ever rises within a race, so a later capture is never a
    correction of an earlier one -- which is why captured_at is in the key here
    exactly as it is for prices. The series IS the data: one figure is a size,
    two are a rate.

    A NULL amount is stored as NULL and not skipped. "This pool is not open"
    is a fact about the race, and a row saying so is what makes it different
    from a capture that never ran.
    """
    prepared = []
    for r in rows:
        amount = r.get("turnover")
        if amount is not None:
            amount = float(str(amount).replace(",", "").replace("$", "").strip())
            if amount < 0:
                raise ValueError(
                    f"turnover cannot be negative: {r.get('pool')!r} "
                    f"{r.get('race_date')} R{r.get('race_no')} = {amount}")
        prepared.append({
            "race_date": coerce.to_date(r.get("race_date")),
            "race_no": coerce.to_int(r.get("race_no"), field="race_no"),
            "pool": (r.get("pool") or "").strip(),
            "captured_at": r.get("captured_at"),
            "turnover": amount,
            "merged_into": r.get("merged_into"),
        })
    cols = ["race_date", "race_no", "pool", "captured_at", "turnover",
            "merged_into"]
    return _upsert(conn, "odds_pool_turnover", cols,
                   ["race_date", "race_no", "pool", "captured_at"], prepared)


def upsert_standard_times(conn: sqlite3.Connection, rows: Sequence[Row], *,
                          fetched_at: str) -> int:
    """HKJC's standards, as `ingest/standards` read them. Re-running replaces
    each cell with the page's current figure."""
    prepared = [{
        "venue": r["venue"], "surface": r["surface"],
        "distance": coerce.to_int(r["distance"], field="distance"),
        "class_key": str(r["class_key"]),
        "standard_time": float(r["standard_time"]),
        "sections": r.get("sections"), "updated": r.get("updated"),
        "fetched_at": fetched_at,
    } for r in rows]
    cols = ["venue", "surface", "distance", "class_key", "standard_time",
            "sections", "updated", "fetched_at"]
    return _upsert(conn, "standard_times", cols,
                   ["venue", "surface", "distance", "class_key"], prepared)

