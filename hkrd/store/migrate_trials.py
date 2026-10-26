"""`trials` is keyed on (date, COURSE, number, horse), not (date, number, horse).

HKJC numbers each course's batches from 1 and two courses trial on the same
morning, so a date and a number name two batches: 98 of them in the archive on 31
December 2026, 1,479 rows, the latest on the 24th. SQLite cannot change a primary
key in place, so the table is rebuilt. The new key contains the old one, so no two
rows can collide and every row is kept.

The course becomes part of the key, so it has to be the one the scraper would
write; otherwise scraping the same day again inserts the runners a second time.
The legacy import labelled every trial that was not at Sha Tin 'HV', which put
3,342 Conghua trials (Aug 2025 to Jun 2026) under Happy Valley. Their course column
says Conghua and the scraper writes 'CH', so the venue is corrected from the
course before the rebuild. Production's rows had been scraped again by December and
none is left there; an older copy still has them.

Called by `connect._migrate`, inside its one IMMEDIATE transaction: a rebuild that
fails leaves the table as it was. A file of its own because `connect` is near the
600-line cap.
"""
from __future__ import annotations

import sqlite3

__all__ = ["rekey"]

# The venue read off the course name the way `ingest/trials.venue_of` reads it,
# repeated in SQL because store/ cannot import ingest/.
_VENUE_SQL = """
    CASE WHEN upper(course) LIKE '%SHA TIN%' THEN 'ST'
         WHEN upper(course) LIKE '%HAPPY VALLEY%' THEN 'HV'
         WHEN upper(course) LIKE '%CONGHUA%' THEN 'CH' END"""


def _count(conn: sqlite3.Connection, table: str) -> int:
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def rekey(conn: sqlite3.Connection, *, table_sql: str, index_sql: list[str]) -> int:
    """Rebuild an older `trials` on its new key. `table_sql` and `index_sql` are
    schema.sql's own statements, so the rebuilt table is the one a fresh database
    gets. Returns the rows moved: 0 when there is nothing to do."""
    info = list(conn.execute("PRAGMA table_info(trials)"))
    if not info or any(r["name"] == "venue" and r["pk"] for r in info):
        return 0
    conn.execute(f"UPDATE trials SET venue = {_VENUE_SQL} "
                 "WHERE venue IS NULL OR (venue = 'HV' "
                 "AND upper(course) LIKE '%CONGHUA%')")
    unplaced = conn.execute("SELECT count(*) FROM trials WHERE venue IS NULL").fetchone()[0]
    if unplaced:
        raise sqlite3.IntegrityError(
            f"trials: {unplaced} rows have no venue and a course that names "
            "none; the venue is part of the key, so they cannot be rekeyed")
    before, cols = _count(conn, "trials"), ", ".join(r["name"] for r in info)
    conn.execute("ALTER TABLE trials RENAME TO trials_by_number")
    conn.execute(table_sql)
    conn.execute(f"INSERT INTO trials ({cols}) SELECT {cols} FROM trials_by_number "
                 "ORDER BY trial_date, venue, trial_no, horse_name")
    after = _count(conn, "trials")
    if after != before:
        raise sqlite3.IntegrityError(f"trials: rebuild kept {after} of {before} rows")
    conn.execute("DROP TABLE trials_by_number")
    # The index went with the old table. Without it every read by horse is a scan
    # of the archive until the next `init_db`.
    for sql in index_sql:
        conn.execute(sql)
    return after
