"""Database connections. The only module in the package that imports sqlite3.

WAL is not optional here. The scraper writes while the API reads, twice a week,
on exactly the days the system must not stall — in the default rollback journal
mode a writer blocks every reader for the length of its transaction.
"""
from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from . import migrate_trials, upsert

__all__ = ["get_conn", "transaction", "init_db", "db_path", "db_file", "Connection",
           "StoreError", "CACHE_KIB", "MMAP_BYTES"]

# Layers above store/ need to name a connection in a type hint without
# importing the driver. They depend on this alias, so the driver stays
# swappable and the "only store/ imports sqlite3" rule stays literal.
Connection = sqlite3.Connection

# Re-exported so a caller outside store/ can catch a write that the database
# refused without importing sqlite3 itself — which the layering forbids, and
# for good reason: `import sqlite3` in a job is one line away from a query in
# a job. A job needs the EXCEPTION, not the driver.
StoreError = sqlite3.Error

_SCHEMA = Path(__file__).with_name("schema.sql")

# How much of the database to keep in memory. Measured rather than picked: the
# file is 38 MB (9,475 pages of 4 KB) and SQLite's default cache is 2 MB, so a
# query touching a fifth of the archive re-read most of it from disk every
# time. The Lookup page's insight panel was the worst of it. The machine has
# 1 GB and holds numpy, scipy and pandas resident; 64 MB is comfortably inside
# what is left and comfortably outside the size of the data.
CACHE_KIB = 64_000

# 256 MB of address space for the memory map, which is a ceiling and not an
# allocation — SQLite maps up to the size of the file. Room for the archive to
# grow several times over before this stops covering it.
MMAP_BYTES = 268_435_456


def db_path() -> Path:
    """Resolved from HKRD_DB, defaulting to ./hkrd.db for local work."""
    return Path(os.environ.get("HKRD_DB", "hkrd.db")).expanduser()


def get_conn(path: str | Path | None = None) -> sqlite3.Connection:
    """A configured connection. Callers outside store/ should not need this."""
    target = Path(path) if path is not None else db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, isolation_level=None, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = NORMAL")   # WAL makes FULL unnecessary
    conn.execute("PRAGMA busy_timeout = 30000")   # wait out the scraper, don't fail
    # 64 MB of page cache, against a default of 2 MB and a database of 38 MB.
    # SQLite's default is sized for a machine that might be running a hundred
    # of these; this one runs one, on 1 GB, and the whole archive is smaller
    # than the cache. The negative form is KIBIBYTES rather than pages, so it
    # does not silently change meaning if the page size ever does.
    conn.execute(f"PRAGMA cache_size = -{CACHE_KIB}")
    # Read the file through the page cache the OS already has, instead of
    # copying every page into the process on the way past. The whole database
    # fits, so this is the difference between a read costing a memcpy and a
    # read costing a syscall.
    conn.execute(f"PRAGMA mmap_size = {MMAP_BYTES}")
    return conn


def db_file(conn: sqlite3.Connection) -> str:
    """The file behind a connection, "" for an in-memory database. A cache in
    query/ keys on it, so two databases in one process never share an entry."""
    row = conn.execute("PRAGMA database_list").fetchone()
    return row[2] or ""


@contextmanager
def transaction(conn: sqlite3.Connection, *, immediate: bool = False
                ) -> Iterator[sqlite3.Connection]:
    """One atomic unit. Rolls back and re-raises — never swallows.

    `immediate` takes the write lock UP FRONT instead of on the first write,
    and it is the answer to a specific deadlock rather than a tuning knob.

    A plain `BEGIN` is deferred. A transaction that READS and then writes takes
    a read lock first and tries to upgrade — and in WAL mode, if another writer
    committed in between, that upgrade fails with SQLITE_BUSY *immediately*.
    The busy timeout does not help: SQLite refuses to wait there on purpose,
    because both holders would be waiting on each other. So the losing side
    gets "database is locked" no matter how long it is willing to wait.

    Measured, because it is the difference between a deploy and an outage: two
    processes calling `init_db` on the same un-migrated database failed 12 times
    out of 12. That is not a hypothetical — `ops/entrypoint.sh` starts cron
    BEFORE uvicorn, `scrape_odds` runs every minute and calls `init_db`, and so
    does the API's startup hook. The first boot after a schema change is
    exactly two processes racing to migrate one file.

    With `immediate` the second one simply waits out `busy_timeout`, then reads
    a schema the first has already migrated and does nothing.
    """
    conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
    try:
        yield conn
    except Exception:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def init_db(conn: sqlite3.Connection) -> None:
    """Apply schema.sql, then bring an older database up to its shape.

    Idempotent in both halves — every statement in the file is
    `CREATE ... IF NOT EXISTS`, and every migration below checks the table
    before it touches it.
    """
    conn.executescript(_SCHEMA.read_text(encoding="utf-8"))
    _migrate(conn)


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


def _migrate(conn: sqlite3.Connection) -> None:
    """Changes `schema.sql` cannot make on a database that already exists.

    `CREATE TABLE IF NOT EXISTS` is a no-op against a table that is already
    there, so a column added to the file reaches a fresh database and never the
    one the season is being run on — and then every reader of that column fails
    on the only database that matters. These run on the way in instead.
    """
    # IMMEDIATE, because every migration below reads the schema before it
    # changes it, and a deferred transaction cannot upgrade that read to a
    # write once another process has committed. See `transaction`.
    with transaction(conn, immediate=True):
        _migrate_blackbook_close(conn)
        _migrate_blackbook_prefs(conn)
        _migrate_blackbook_origin(conn)
        _migrate_races_restricted(conn)
        _migrate_races_no_result(conn)
        _migrate_book_tiers(conn)
        _migrate_vet_note_key(conn)
        _migrate_et_time_figure(conn)
        _migrate_notify_prompts(conn)
        _migrate_runner_gbm_name(conn)
        _migrate_gbm_place_model(conn)
        _migrate_race_tempo_day(conn)
        _migrate_runner_lane_probs(conn)
        _migrate_dividends_kind(conn)
        _migrate_day_strikes(conn)
        migrate_trials.rekey(conn, table_sql=_table_sql("trials"), index_sql=_index_sql("trials"))


def _migrate_day_strikes(conn: sqlite3.Connection) -> None:
    """`day_list.confidence`, `day_stake.strikes` and `.roll` (docs/strikes.md): the tables were a
    day old, and one bet a day, when the desk became a few strikes with a roll."""
    if "confidence" not in (_columns(conn, "day_list") or {"confidence"}):
        conn.execute("ALTER TABLE day_list ADD COLUMN confidence TEXT")
    have = _columns(conn, "day_stake")
    if have and "strikes" not in have:
        conn.execute("ALTER TABLE day_stake ADD COLUMN strikes INTEGER NOT NULL DEFAULT 2")
    if have and "roll" not in have:
        conn.execute("ALTER TABLE day_stake ADD COLUMN roll INTEGER NOT NULL DEFAULT 0")


def _migrate_dividends_kind(conn: sqlite3.Connection) -> None:
    """`dividends.kind`: a cross-race pool's main dividend, consolation or bonus.

    NULL on every existing row, and nothing is decided here. The rows it is about
    are mostly under the wrong pool as well, and `jobs/repair_dividends` puts both
    right together, when the owner runs it.
    """
    cols = _columns(conn, "dividends")
    if cols and "kind" not in cols:
        conn.execute("ALTER TABLE dividends ADD COLUMN kind TEXT")


def _migrate_runner_lane_probs(conn: sqlite3.Connection) -> None:
    """`runner_lane.settle_probs` and `.turn_probs` (aerial-lane-2.0): the chance of each lane,
    so the page can say how sure a drawn lane is. Derived: filled at the next scoring."""
    have = _columns(conn, "runner_lane")
    if have and "settle_probs" not in have:
        conn.execute("ALTER TABLE runner_lane ADD COLUMN settle_probs TEXT")
    if have and "turn_probs" not in have:
        conn.execute("ALTER TABLE runner_lane ADD COLUMN turn_probs TEXT")


def _migrate_race_tempo_day(conn: sqlite3.Connection) -> None:
    """`race_tempo.variant_source` and `.early_allow` (tempo-2.0): which day
    reading a race was scaled by, and how much of it its early pace was given.
    Derived columns: NULL until `rebuild_tempo` runs, which it must after the
    deploy that adds them."""
    have = _columns(conn, "race_tempo")
    if have and "variant_source" not in have:
        conn.execute("ALTER TABLE race_tempo ADD COLUMN variant_source TEXT")
    if have and "early_allow" not in have:
        conn.execute("ALTER TABLE race_tempo ADD COLUMN early_allow REAL")


def _migrate_et_time_figure(conn: sqlite3.Connection) -> None:
    """`runner_et.time_figure`: the par-based figure, kept beside the new one.

    From et-v6.0 `figure` is lengths against the field and the par reading
    moves here. NULL on every existing row until `jobs/rebuild_et` next runs,
    which rewrites every row of the table; until then `derive_version` says
    which generation a row is.
    """
    cols = _columns(conn, "runner_et")
    if cols and "time_figure" not in cols:
        conn.execute("ALTER TABLE runner_et ADD COLUMN time_figure REAL")


def _migrate_gbm_place_model(conn: sqlite3.Connection) -> None:
    """`gbm_models.place_model_text`: the place model fitted beside the win
    model since gbm-1.2. NULL on every earlier fit, which goes on scoring its
    place chances by Harville-Henery from its win chances."""
    cols = _columns(conn, "gbm_models")
    if cols and "place_model_text" not in cols:
        conn.execute("ALTER TABLE gbm_models ADD COLUMN place_model_text TEXT")


# A first read this many starts away from the read at the off was another
# horse's. Measured on the 1 Oct - 18 Nov first reads: the eight standbys were
# 3 to 32 starts from the horse they replaced; a horse's own first read moves
# by 0 or 1, when the archive is repaired in between (WINDLORD, 19 Oct, gained
# a start; ALMIGHTY LIGHTNING, 4 Oct, a different last placing).
_OTHER_HORSE_STARTS = 3


def _migrate_runner_gbm_name(conn: sqlite3.Connection) -> None:
    """`runner_gbm.horse_name`: the horse a score was made for.

    A score was keyed by its number alone, and HKJC gives a standby the number
    of the horse it replaces. Read by number, the page showed the old horse's
    chance under the new one's name until something re-scored the race (22 Nov
    2026 race 2: CURLING SWEET at S AND S GLORY's 18.7%), and the first read,
    written once, kept the old horse's for good.

    Every score is named for the runner now at its number. A first read three
    or more starts from the latest read was another horse's, and takes the
    replacement's earliest score that was kept: its latest. Nothing else moves.
    """
    cols = _columns(conn, "runner_gbm")
    if not cols or "horse_name" in cols:
        return
    conn.execute("ALTER TABLE runner_gbm ADD COLUMN horse_name TEXT")
    conn.execute("""
        UPDATE runner_gbm SET horse_name = (
          SELECT u.horse_name FROM runners u WHERE u.race_date = runner_gbm.race_date
             AND u.race_no = runner_gbm.race_no AND u.horse_no = runner_gbm.horse_no)""")
    other = conn.execute("""
        SELECT c.race_date, c.race_no, c.horse_no FROM runner_gbm c
          JOIN runner_gbm l ON l.race_date = c.race_date AND l.race_no = c.race_no
                           AND l.horse_no = c.horse_no AND l.stage = 'latest'
         WHERE c.stage = 'card'
           AND abs(json_extract(c.facts_json, '$.n_prior')
                   - json_extract(l.facts_json, '$.n_prior')) >= ?""",
                         (_OTHER_HORSE_STARTS,)).fetchall()
    cols = ("p_win", "p_place", "contrib_json", "facts_json", "model_version",
            "derive_version", "inputs_key", "scored_at")
    for key in other:
        conn.execute(f"""
            UPDATE runner_gbm SET ({', '.join(cols)}) = (
              SELECT {', '.join(cols)} FROM runner_gbm l WHERE l.race_date = ?
                 AND l.race_no = ? AND l.horse_no = ? AND l.stage = 'latest')
             WHERE race_date = ? AND race_no = ? AND horse_no = ? AND stage = 'card'""",
                     (*key, *key))


def _migrate_vet_note_key(conn: sqlite3.Connection) -> None:
    """`vet_records` is keyed by the note, and the copies fold into one row.

    It was keyed by the card the note was read from as well, and HKJC's vet
    page lists a declared runner's WHOLE history -- so every card a horse was
    declared on stored every one of its notes again. On the 29 Oct 2026 copy of
    production that was 2,365 rows holding 1,097 notes, 406 of 548 horses with
    at least one note stored two to six times, and the Race Day panel listing
    each copy: RUN RUN SMART's one January finding three times, under VET +2.

    Nothing that is not a copy goes. Every old row is replayed, earliest card
    first, through the same statement the writer now uses, so the table that
    comes out is the one the fixed writer would have built from the same pages:
    one row per (horse, date, text), the earliest card kept as where it was
    first read, and a clearance on any copy kept. The copies agreed on every
    column but the card on the production copy, so no value is chosen between.

    SQLite cannot change a primary key in place, so the table is rebuilt.
    Safe to re-run: once `race_date` is out of the key there is nothing to do.
    """
    key = {r["name"] for r in conn.execute("PRAGMA table_info(vet_records)")
           if r["pk"]}
    if "race_date" not in key:
        return                      # no table yet, or already keyed by the note
    conn.execute("ALTER TABLE vet_records RENAME TO vet_records_by_card")
    # The old index went with the renamed table and is not rebuilt: the new
    # key leads with (horse_name, record_date) and serves the same lookups.
    conn.execute("DROP INDEX IF EXISTS ix_vet_horse")
    conn.execute(_table_sql("vet_records"))
    old = conn.execute(
        f"SELECT {', '.join(upsert.VET_COLS)} FROM vet_records_by_card "
        "ORDER BY race_date, race_no").fetchall()
    conn.executemany(upsert.VET_UPSERT_SQL, [tuple(r) for r in old])
    conn.execute("DROP TABLE vet_records_by_card")


def _table_sql(table: str) -> str:
    """One table's CREATE statement, read out of schema.sql.

    A rebuild must produce exactly the table a fresh database gets, so it reads
    the one definition rather than carrying a second copy that can drift.
    """
    m = re.search(rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);",
                  _SCHEMA.read_text(encoding="utf-8"), re.S)
    if m is None:
        raise StoreError(f"schema.sql has no CREATE TABLE for {table}")
    return m.group(0)


def _index_sql(table: str) -> list[str]:
    """One table's CREATE INDEX statements, for a rebuild: they go with the old one."""
    return re.findall(rf"^CREATE INDEX IF NOT EXISTS \w+\s+ON {table}\s*\([^;]*\);",
                      _SCHEMA.read_text(encoding="utf-8"), re.M)


def _migrate_book_tiers(conn: sqlite3.Connection) -> None:
    """`blackbook.renewed_date` and the trial note's two taps.

    All three are NULL on every existing row, which is what each means when
    nothing was said: never renewed, and no tap recorded.
    """
    cols = _columns(conn, "blackbook")
    if cols and "renewed_date" not in cols:
        conn.execute("ALTER TABLE blackbook ADD COLUMN renewed_date TEXT")
    cols = _columns(conn, "trial_notes")
    if cols and "asked" not in cols:
        conn.execute("ALTER TABLE trial_notes ADD COLUMN asked INTEGER")
    if cols and "response" not in cols:
        conn.execute("ALTER TABLE trial_notes ADD COLUMN response TEXT")


def _migrate_blackbook_origin(conn: sqlite3.Connection) -> None:
    """`origin` and `adopted_date`: who booked an entry.

    Every entry already in the book is the owner's, which is what the column's
    default says, so adding it decides nothing about any of them.
    """
    cols = _columns(conn, "blackbook")
    if not cols:
        return
    if "origin" not in cols:
        conn.execute("ALTER TABLE blackbook ADD COLUMN origin TEXT NOT NULL "
                     "DEFAULT 'owner'")
    if "adopted_date" not in cols:
        conn.execute("ALTER TABLE blackbook ADD COLUMN adopted_date TEXT")


def _migrate_notify_prompts(conn: sqlite3.Connection) -> None:
    """`notify_prompts.answered_at`: the messenger's questions, answered or not.

    On 8 Dec 2026 the owner's first trial note from the phone was a reply to the
    trials message rather than to the bot's question under it, and it went
    nowhere. A text that answers no question now goes to the latest one still
    open, which needs to know which are.
    """
    cols = _columns(conn, "notify_prompts")
    if cols and "answered_at" not in cols:
        conn.execute("ALTER TABLE notify_prompts ADD COLUMN answered_at TEXT")


def _migrate_races_restricted(conn: sqlite3.Connection) -> None:
    """`races.restricted`: is eligibility narrower than a rating band.

    Adds the column and decides nothing. The archive's classes are wrong in
    ways only HKJC can settle -- 196 races with none, two carrying a grade
    read off the site's menu -- so the values are left for `jobs/repair
    --only classes`, which asks HKJC, rather than guessed here.
    """
    cols = _columns(conn, "races")
    if cols and "restricted" not in cols:
        conn.execute("ALTER TABLE races ADD COLUMN restricted INTEGER")


def _migrate_races_no_result(conn: sqlite3.Connection) -> None:
    """`races.no_result`: HKJC's word for a race it called off (`store/no_result`).
    NULL on every existing row: a job asks HKJC, nothing is guessed here."""
    cols = _columns(conn, "races")
    if cols and "no_result" not in cols:
        conn.execute("ALTER TABLE races ADD COLUMN no_result TEXT")


def _migrate_blackbook_prefs(conn: sqlite3.Connection) -> None:
    """`pref_distance`, `pref_surface` and `pref_jockey` become conditions.

    They were the first attempt at saying what a thesis depends on, and they
    were write-only: the legacy import filled them and not one line anywhere
    else in the codebase ever read one back. So an entry could record that a
    horse wants 1200m on Dirt and nothing was ever going to check whether
    today's race was that race.

    `blackbook_trigger` is read — by the band, the record and the Form Guide —
    so the values move there and the dead columns go. `pref_distance` is a csv
    in the export ("1200,1400"), which is exactly the `in` operator.

    Safe to re-run: after the first pass the columns are gone, and the guard
    below stops a second copy of the rows if they are not.
    """
    cols = _columns(conn, "blackbook")
    if not cols or "pref_distance" not in cols:
        return

    for kind, column, op in (("distance", "pref_distance", "in"),
                             ("surface", "pref_surface", "is"),
                             ("jockey", "pref_jockey", "is")):
        conn.execute(f"""
            INSERT INTO blackbook_trigger (id, kind, op, value)
            SELECT b.id, ?, ?, trim(b.{column})
              FROM blackbook b
             WHERE b.{column} IS NOT NULL AND trim(b.{column}) != ''
               AND NOT EXISTS (SELECT 1 FROM blackbook_trigger g
                                WHERE g.id = b.id AND g.kind = ?)
        """, (kind, op, kind))

    # A single-valued `in` is an `is` said the long way. Both work, but the
    # page prints the operator and "distance 1200" reads better than
    # "distance in 1200".
    conn.execute("UPDATE blackbook_trigger SET op = 'is' "
                 "WHERE op = 'in' AND instr(value, ',') = 0")

    if sqlite3.sqlite_version_info >= (3, 35):
        for column in ("pref_distance", "pref_surface", "pref_jockey"):
            conn.execute(f"ALTER TABLE blackbook DROP COLUMN {column}")


def _migrate_blackbook_close(conn: sqlite3.Connection) -> None:
    """`expiry_date` becomes `closed_date`, and expiry closes NOTHING.

    The two were the same thing said twice. An entry could be RETIRED by the
    button on the row, or it could go quiet on its own ninety days after it was
    written because `promote_to_blackbook` stamped a date nobody chose — and
    the page then printed EXPIRED beside RETIRED as though they were different
    outcomes. They are not: both mean the thesis is no longer being followed,
    and only one of them was a decision.

    THE DEAD CLOCK DOES NOT GET A LAST RUN. An earlier version of this
    migration read the lapsed dates one final time and retired the entries
    behind them. Measured against the owner's book that was 147 of 179 entries,
    16 of them declared to run that evening — a migration quietly making
    hundreds of decisions on the way past, which is the exact thing the change
    exists to stop. An expiry was never a decision, so nothing is decided from
    one here: every entry keeps the status a person gave it, and `status` alone
    now says whether a thesis is being followed.

      - an entry whose expiry had passed stays ACTIVE, and is retired by the
        button on its row if and when the owner decides that
      - an entry marked `expired` — closed by the clock and by nothing else —
        goes back to ACTIVE for the same reason
      - an entry retired or won out by hand is left exactly as it is, with a
        NULL date that reads as "closed, day unknown" and never as "closed on
        day zero"

    The column is dropped once it can decide nothing: what it held is
    `added_date` plus ninety days, so no fact is lost with it. Safe to re-run —
    after the first pass there is no column left to find.
    """
    cols = _columns(conn, "blackbook")
    if not cols:
        return                                   # no blackbook table yet
    for name in ("closed_date", "closed_reason"):
        if name not in cols:
            conn.execute(f"ALTER TABLE blackbook ADD COLUMN {name} TEXT")
    if "expiry_date" not in cols:
        return                                   # already migrated

    # The one status change here, and it un-closes rather than closes: a clock
    # was the only thing that ever wrote `expired`, and the clock is gone.
    conn.execute("UPDATE blackbook SET status = 'active' "
                 "WHERE status = 'expired'")
    # SQLite has had DROP COLUMN since 3.35 (2021); the deploy image is
    # Debian bookworm, which carries 3.40. Nothing reads the column by the
    # time this runs, so a database on something older is merely carrying an
    # inert one rather than a broken one.
    if sqlite3.sqlite_version_info >= (3, 35):
        conn.execute("ALTER TABLE blackbook DROP COLUMN expiry_date")
