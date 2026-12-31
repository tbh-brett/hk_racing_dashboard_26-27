"""Races HKJC called off: declared void or abandoned, so there will be no result.

A race with runners and no placings is one still to run, one whose result is late, or
one that will never have any. Only HKJC can say it is the third, and it does, in a
sentence on the race's own page (`ingest/results.declared_off`). Kept on the race's
row, so the pages, the messenger and the jobs read one word instead of each guessing
from what is missing.
"""
from __future__ import annotations

from .connect import Connection

__all__ = ["WORDS", "declare", "declared"]

WORDS = ("void", "abandoned")


def declare(conn: Connection, race_date: str, race_no: int, word: str) -> int:
    """Store HKJC's word for one race. How many rows it is on: 0 when the race is not
    stored, which is so for one that was called off before this database had cards."""
    if word not in WORDS:
        raise ValueError(f"a race is called off as {' or '.join(WORDS)}, not {word!r}")
    return conn.execute("UPDATE races SET no_result = ? WHERE race_date = ? AND race_no = ?",
                        (word, race_date, race_no)).rowcount


def declared(conn: Connection, race_date: str) -> dict[int, str]:
    """{race number: 'void' or 'abandoned'} at one meeting. A race with a placing stored
    is not among them, whatever was said earlier: a result outranks the word."""
    return {r[0]: r[1] for r in conn.execute(
        "SELECT a.race_no, a.no_result FROM races a WHERE a.race_date = ?"
        " AND a.no_result IS NOT NULL AND NOT EXISTS (SELECT 1 FROM runners u"
        "  WHERE u.race_date = a.race_date AND u.race_no = a.race_no AND u.place IS NOT NULL)",
        (race_date,))}
