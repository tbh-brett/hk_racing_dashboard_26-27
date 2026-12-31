"""Whose book a figure is about: the owner's picks, the system's, or both.

The automatic blackbook (`jobs/auto_book`) writes into the same table the
owner books into, because a system entry has to reach every page an owner's
entry does — the Briefing, the Race Day band, the Form Guide. What it must not
do is count as the owner's judgement. A season of system entries is several
hundred rows against the owner's 155, so a record read over both would be the
system's record with the owner's picks mixed into it, and BACKED vs MISSED
would count every system horse the owner never meant to back as a miss.

So each figure that measures the owner says which book it is over, through
this one clause:

  owner    the entries the owner booked, and the system entries they adopted
  system   everything the system booked, adopted or not. Adopting a horse does
           not take it out of the system's record: the system's record is the
           control group for the owner's own picks, and it has to stay whole
  all      both

And over WHICH RUNS, through `RUNS_SINCE`: one rule, read by the record
(`query/blackbook`) and by backed against missed (`query/bets`).
"""
from __future__ import annotations

__all__ = ["BOOKS", "RUNS_SINCE", "clause", "check"]

BOOKS = ("owner", "system", "all")

# A run (`r`) that counts for an entry (`b`): from the day it was booked on, and
# never the run it was written from.
#
# `>=`, not `>`. A horse is very often booked off a trial for an engagement it
# runs THAT DAY: I EXCELLE and POSITIVE SMILE were both booked on 2026-09-06 off
# 25 August trials and both ran on 2026-09-06, and both showed "0 runs - NO RUNS"
# afterwards. The record was put right and the money was not, because each had its
# own copy of this: until 31 Dec 2026 the 22 runs on a booking day were in the
# record and in neither BACKED nor MISSED.
#
# The run an entry is ANCHORED to is not a test of it, and is dropped by name, not
# by its date. In 71 of the 193 legacy entries with a source date the source run
# falls after the booking date -- the entry was written off a trial or the card,
# naming the engagement it was booked for -- so without this the run that created
# the thesis is counted as evidence for it. It is shown as the source run instead.
RUNS_SINCE = """r.race_date >= b.added_date
                  AND NOT (b.source_date IS NOT NULL
                           AND r.race_date = b.source_date
                           AND r.race_no = b.source_race_no)"""


def check(book: str | None) -> str:
    """The book asked for, or the owner's when none was named."""
    book = (book or "owner").strip().lower()
    if book not in BOOKS:
        raise ValueError(f"book must be one of {', '.join(BOOKS)}, not {book!r}")
    return book


def clause(book: str | None = "owner", alias: str = "b") -> str:
    """A SQL condition on the `blackbook` row aliased `alias`."""
    book = check(book)
    if book == "owner":
        return f"({alias}.origin = 'owner' OR {alias}.adopted_date IS NOT NULL)"
    if book == "system":
        return f"({alias}.origin = 'system')"
    return "(1 = 1)"
