"""A barrier trial batch is (date, venue, number), in the key and in every reader.

HKJC numbers each venue's batches from 1 and two venues trial on the same
morning. On 2026-08-25 Sha Tin batch 1 and Conghua batch 1 were two ten-horse
trials. Keyed on (date, number) they read as one twenty-horse trial with two
winners: 98 batches and 1,479 rows of the archive on 31 Dec 2026. The Trials page's own
batch view was already split by venue. Lookup's field size, the day list's
batch count and the standouts' "rest of the batch" were not, and neither was
the table's key.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from hkrd.jobs import import_legacy_reports as importer
from hkrd.query import lookup, trial_bands
from hkrd.query import trials as trials_q
from hkrd.store import upsert
from hkrd.store.coerce import CoerceError
from hkrd.store.connect import StoreError, get_conn, init_db, transaction

DAY = "2026-08-25"
ASSETS = Path(__file__).resolve().parents[1] / "web" / "assets"
COURSES = {"ST": "SHA TIN ALL WEATHER TRACK", "CH": "CONGHUA TURF"}


def _batch(venue: str, n: int = 4, *, base: float = 70.0) -> list[dict]:
    return [{"trial_date": DAY, "trial_no": 1, "venue": venue,
             "course": COURSES[venue], "surface": "Turf",
             "horse_name": f"{venue} HORSE {i}", "place": i,
             "finish_time": base + i * 0.2,
             "comment_text": "Led throughout, won easily." if i == 1 else None}
            for i in range(1, n + 1)]


@pytest.fixture()
def two_venues(tmp_path):
    conn = get_conn(tmp_path / "t.db")
    init_db(conn)
    with transaction(conn):
        upsert.upsert_trials(conn, _batch("ST", 4, base=71.0) + _batch("CH", 3))
    yield conn
    conn.close()


def test_the_key_names_the_venue(two_venues):
    pk = [r["name"] for r in sorted(two_venues.execute("PRAGMA table_info(trials)"),
                                    key=lambda r: r["pk"]) if r["pk"]]
    assert pk == ["trial_date", "venue", "trial_no", "horse_name"]


def test_a_scrape_run_twice_writes_each_runner_once(two_venues):
    with transaction(two_venues):
        upsert.upsert_trials(two_venues, _batch("ST", 4, base=71.0) + _batch("CH", 3))
    assert two_venues.execute("SELECT count(*) FROM trials").fetchone()[0] == 7


def test_no_batch_has_two_winners(two_venues):
    assert two_venues.execute(
        "SELECT count(*) FROM (SELECT 1 FROM trials WHERE place = 1 "
        "GROUP BY trial_date, venue, trial_no HAVING count(*) > 1)").fetchone()[0] == 0


def test_the_day_list_counts_each_venue_s_batch_1(two_venues):
    (day,) = trials_q.days(conn=two_venues)
    assert (day["batches"], day["runners"], day["venues"]) == (2, 7, "CH,ST")


def test_lookup_gives_each_trial_its_own_field(two_venues):
    got = {t.horse_name: t.field_size
           for t in lookup.search_runs(source="trial", conn=two_venues)}
    assert got["ST HORSE 1"] == 4 and got["CH HORSE 1"] == 3


def test_the_fit_job_s_bands_read_each_batch_alone(two_venues):
    bands = trial_bands.bands(conn=two_venues)
    assert bands["ST HORSE 4"][0]["field_size"] == 4
    assert bands["CH HORSE 3"][0]["field_size"] == 3


def test_the_rest_of_the_batch_is_the_horse_s_own_batch(two_venues):
    feed = trials_q.standouts(conn=two_venues)
    run = next(r for r in feed["runs"] if r["horse_name"] == "CH HORSE 1")
    assert {o["horse_name"] for o in run["batch_next"]} == {"CH HORSE 2", "CH HORSE 3"}


# ── the writer ──────────────────────────────────────────────────────────────

def test_a_venue_the_course_contradicts_is_refused(two_venues):
    """The legacy import's mistake: Conghua filed under HV. With venue in the
    key a scrape of the same day would have added every runner again."""
    with pytest.raises(CoerceError, match="CONGHUA"):
        upsert.upsert_trials(two_venues, [{**_batch("CH", 1)[0], "venue": "HV"}])


def test_a_trial_without_a_venue_is_refused(two_venues):
    with pytest.raises(CoerceError, match="venue"):
        upsert.upsert_trials(two_venues, [{**_batch("ST", 1)[0], "venue": None,
                                           "course": None}])


def test_the_legacy_import_files_conghua_under_ch():
    doc = {"date": DAY, "batches": [{
        "batch_number": 1, "course": "CONGHUA TURF",
        "horses": [{"horse_name": "A", "running_positions": [1, 1]}]}]}
    assert [r["venue"] for r in importer._trial_rows(doc)] == ["CH"]


# ── the migration ───────────────────────────────────────────────────────────

# The table as it was before venue joined the key: nullable, and not in it.
_OLD_TRIALS = """
CREATE TABLE trials (
  trial_date TEXT NOT NULL, trial_no INTEGER NOT NULL, horse_name TEXT NOT NULL,
  place INTEGER, finish_time REAL, section_times TEXT, running_positions TEXT,
  venue TEXT, course TEXT, surface TEXT, distance INTEGER, going TEXT,
  jockey TEXT, trainer TEXT, draw INTEGER, lengths_behind REAL, gear TEXT,
  comment_text TEXT,
  PRIMARY KEY (trial_date, trial_no, horse_name))"""

_OLD_ROWS = [
    (DAY, 1, "ST ONE", 1, "ST", "SHA TIN ALL WEATHER TRACK"),
    (DAY, 1, "ST TWO", 2, "ST", "SHA TIN ALL WEATHER TRACK"),
    (DAY, 1, "CH ONE", 1, "CH", "CONGHUA TURF"),
    # What the legacy import wrote for a Conghua trial.
    ("2026-02-27", 3, "LEGACY", 1, "HV", "CONGHUA TURF"),
    ("2026-02-27", 4, "REAL HV", 1, "HV", "HAPPY VALLEY TURF"),
    ("2026-02-28", 1, "NO VENUE", 1, None, "SHA TIN TURF"),
]


def _old_db(path, rows=_OLD_ROWS):
    raw = sqlite3.connect(path)
    raw.execute(_OLD_TRIALS)
    raw.executemany("INSERT INTO trials (trial_date, trial_no, horse_name, place, "
                    "venue, course) VALUES (?,?,?,?,?,?)", rows)
    raw.commit()
    raw.close()


def test_the_rebuild_keeps_every_row_and_rekeys(tmp_path):
    path = tmp_path / "old.db"
    _old_db(path)
    conn = get_conn(path)
    init_db(conn)
    init_db(conn)                           # and a second time does nothing
    venues = dict(conn.execute("SELECT horse_name, venue FROM trials").fetchall())
    pk = [r["name"] for r in sorted(conn.execute("PRAGMA table_info(trials)"),
                                    key=lambda r: r["pk"]) if r["pk"]]
    notnull = {r["name"]: r["notnull"] for r in conn.execute("PRAGMA table_info(trials)")}
    mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    left = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE name LIKE '%trials%'")}
    conn.close()

    assert len(venues) == len(_OLD_ROWS)
    assert pk == ["trial_date", "venue", "trial_no", "horse_name"]
    assert notnull["venue"] == 1 and mode == "wal"
    assert venues["LEGACY"] == "CH"         # the course said Conghua
    assert venues["REAL HV"] == "HV"
    assert venues["NO VENUE"] == "ST"
    assert not {n for n in left if n.startswith("trials_")}          # the old copy is gone


def test_the_rebuild_leaves_the_index_in_place(tmp_path):
    """It goes with the old table, and `init_db` had already made it by then, so
    the first version of this left every read by horse a scan of the archive."""
    path = tmp_path / "old.db"
    _old_db(path)
    conn = get_conn(path)
    init_db(conn)
    fresh = get_conn(tmp_path / "fresh.db")
    init_db(fresh)
    sql = "SELECT name, sql FROM sqlite_master WHERE tbl_name = 'trials' ORDER BY name"
    rebuilt, new = ([tuple(r) for r in c.execute(sql)] for c in (conn, fresh))
    conn.close()
    fresh.close()
    assert "ix_trials_horse" in dict(rebuilt)
    assert [n for n, _ in rebuilt] == [n for n, _ in new]


def test_no_page_names_a_trial_row_without_its_course():
    """Two rows with one name open and close together."""
    keys = [line for f in ASSETS.glob("*.js") for line in f.read_text(encoding="utf-8").splitlines()
            if "trial_date}" in line and "trial_no}" in line and "horse_name}" in line]
    assert keys and all(".venue}" in line for line in keys), keys


def test_after_the_rebuild_a_rescrape_updates_rather_than_duplicates(tmp_path):
    """The legacy row is now 'CH', which is what the scraper writes."""
    path = tmp_path / "old.db"
    _old_db(path)
    conn = get_conn(path)
    init_db(conn)
    with transaction(conn):
        upsert.upsert_trials(conn, [{
            "trial_date": "2026-02-27", "trial_no": 3, "horse_name": "LEGACY",
            "venue": "CH", "course": "CONGHUA TURF", "distance": 1000}])
    rows = conn.execute("SELECT venue, distance FROM trials "
                        "WHERE horse_name = 'LEGACY'").fetchall()
    conn.close()
    assert [tuple(r) for r in rows] == [("CH", 1000)]


def test_a_row_with_no_venue_anywhere_stops_the_rebuild_and_changes_nothing(tmp_path):
    path = tmp_path / "old.db"
    _old_db(path, [*_OLD_ROWS, ("2026-03-01", 1, "NOWHERE", 1, None, None)])
    conn = get_conn(path)
    with pytest.raises(StoreError, match="no venue"):
        init_db(conn)
    pk = [r["name"] for r in conn.execute("PRAGMA table_info(trials)") if r["pk"]]
    n = conn.execute("SELECT count(*) FROM trials").fetchone()[0]
    conn.close()
    assert "venue" not in pk and n == len(_OLD_ROWS) + 1
