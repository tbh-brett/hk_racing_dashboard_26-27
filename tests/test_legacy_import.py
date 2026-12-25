"""jobs/import_legacy_reports and jobs/rebuild_tags.

662 JSON files were read from disk at 98 sites in the old dashboard. Getting
them into tables is what turns those 98 read sites into query calls.
"""
from __future__ import annotations

import json

import pytest

from hkrd.jobs import import_legacy_reports as importer, rebuild_tags
from hkrd.store.connect import get_conn, init_db


INCIDENTS = {
    "date": "2026-07-15", "venue": "HV", "n_races": 1,
    "races": [{
        "race_number": 1,
        "incident_report": [
            {"place": "1", "horse_no": "3", "horse_name": "FASHION LEGEND",
             "horse_code": "J080",
             "incident": "Was steadied near the 1100 Metres and raced wide."},
            {"place": "2", "horse_no": "11", "horse_name": "TELECOM POWER",
             "horse_code": "J332",
             "incident": "A veterinary inspection immediately following the race "
                         "did not show any significant findings."},
        ],
        # Present in every real file, and every record in it is broken.
        "comments_on_running": [
            {"horse_no": "1", "horse_name": "3", "comment": "FASHION LEGEND (J080)"},
            {"horse_no": "2", "horse_name": "11", "comment": "TELECOM POWER (J332)"},
        ],
    }],
}

DIVIDENDS = {
    "date": "2026-07-15", "venue": "HV", "n_races": 1,
    "races": [{"race_number": 1, "dividends": [
        {"pool": "WIN", "combination": "3", "dividend_per_10": 111.0},
        {"pool": "QIN", "combination": "3,11", "dividend_per_10": 325.0},
    ]}],
}

TRIALS = {
    "date": "2026-08-21", "n_batches": 1,
    "batches": [{
        "batch_number": 1, "course": "SHA TIN ALL WEATHER TRACK",
        "distance_m": 1200, "going": "WET", "overall_time": "1.11.38",
        "sectional_times": ["24.5", "22.9", "23.9"], "n_horses": 1,
        "horses": [{"horse_name": "CALA DEI MORI", "horse_code": "L428",
                    "draw": 3, "gear": "", "lbw": "-",
                    "running_positions": [1, 1, 1], "time": "1.11.38",
                    "result": "",
                    "comment": "Urged to lead along the rail; won narrowly."}],
    }],
}


@pytest.fixture()
def reports(tmp_path):
    d = tmp_path / "reports"
    d.mkdir()
    (d / "incidents_20260715.json").write_text(json.dumps(INCIDENTS))
    (d / "dividends_20260715.json").write_text(json.dumps(DIVIDENDS))
    (d / "trials_20260821.json").write_text(json.dumps(TRIALS))
    # Deliberately present and deliberately not imported.
    (d / "race_day_report_20260715.json").write_text(json.dumps({"anything": 1}))
    return d


def test_imports_the_stable_families(reports, tmp_path):
    db = tmp_path / "t.db"
    report = importer.run(reports, db=db)
    assert report.comments == 2
    assert report.dividends == 2
    assert report.trials == 1
    assert not report.errors


def test_the_old_scrapers_quartets_that_span_races_are_filed_as_what_they_are(
        reports, tmp_path):
    """It matched a pool's label from its start too: 1 Jan 2026 as its file has it.
    Imported as written after a repair, they would put the damage back."""
    (reports / "dividends_20260101.json").write_text(json.dumps({
        "date": "2026-01-01", "venue": "ST", "n_races": 1,
        "races": [{"race_number": 5, "dividends": [
            {"pool": "WIN", "combination": "2", "dividend_per_10": 41.0},
            {"pool": "QTT", "combination": "2,12,4,1", "dividend_per_10": 5000.0},
            {"pool": "QTT", "combination": "6/12", "dividend_per_10": 90.0},
            {"pool": "QTT", "combination": "6/6/12", "dividend_per_10": 227.0},
            {"pool": "QTT", "combination": "3,7,11/1,3>5,12", "dividend_per_10": 12094.0},
        ]}]}))
    db = tmp_path / "t.db"
    assert not importer.run(reports, db=db).errors
    conn = get_conn(db)
    rows = [tuple(r) for r in conn.execute(
        "SELECT pool, kind, combination FROM dividends WHERE race_date = '2026-01-01' "
        "ORDER BY pool")]
    conn.close()
    assert rows == [("DBL", "consolation", "6/12"), ("DT", "main", "3,7,11/1,3>5,12"),
                    ("QTT", None, "2,12,4,1"), ("TBL", "consolation", "6/6/12"),
                    ("WIN", None, "2")]


def test_race_day_report_is_never_imported(reports, tmp_path):
    """It is the one family written by generated code, and it drifted to three
    schemas with 17 inconsistent keys."""
    db = tmp_path / "t.db"
    report = importer.run(reports, db=db)
    assert report.files_read == 3   # the four files on disk, minus race_day_report


def test_the_broken_corunning_block_is_skipped_and_counted(reports, tmp_path):
    """Those records carry a horse number where the name belongs and no comment
    text at all. Importing them would store 10,690 rows of nothing."""
    db = tmp_path / "t.db"
    report = importer.run(reports, db=db)
    assert report.skipped_corunning == 2
    conn = get_conn(db)
    sources = {r[0] for r in conn.execute("SELECT DISTINCT source FROM runner_comments")}
    conn.close()
    assert sources == {"incident"}


def test_trial_place_comes_from_the_last_running_position(reports, tmp_path):
    """The scrape's own `result` field is empty on every row -- which settles
    open question C2: RESULT was never populated at source."""
    db = tmp_path / "t.db"
    importer.run(reports, db=db)
    conn = get_conn(db)
    row = conn.execute("SELECT place, venue, surface, finish_time FROM trials").fetchone()
    conn.close()
    assert row["place"] == 1
    assert row["venue"] == "ST" and row["surface"] == "AWT"
    assert row["finish_time"] == pytest.approx(71.38)   # '1.11.38' parsed


def test_import_is_idempotent(reports, tmp_path):
    db = tmp_path / "t.db"
    first = importer.run(reports, db=db)
    importer.run(reports, db=db)
    conn = get_conn(db)
    assert conn.execute("SELECT count(*) FROM runner_comments").fetchone()[0] == first.comments
    assert conn.execute("SELECT count(*) FROM dividends").fetchone()[0] == first.dividends
    conn.close()


# ── tagging ──────────────────────────────────────────────────────────────────

def test_rebuild_tags_derives_from_stored_comments(reports, tmp_path):
    db = tmp_path / "t.db"
    importer.run(reports, db=db)
    report = rebuild_tags.rebuild(db)
    assert report.comments_read == 2
    assert report.tags_written > 0
    assert report.by_kind.get("trouble", 0) > 0
    assert report.by_kind.get("routine", 0) > 0


def test_tags_are_droppable_and_rebuildable(reports, tmp_path):
    """Every derived table must survive DROP and rebuild identically."""
    db = tmp_path / "t.db"
    importer.run(reports, db=db)
    first = rebuild_tags.rebuild(db).tags_written
    second = rebuild_tags.rebuild(db).tags_written
    conn = get_conn(db)
    total = conn.execute("SELECT count(*) FROM runner_tags").fetchone()[0]
    conn.close()
    assert first == second == total


def test_rebuild_does_not_delete_lane_tags_it_did_not_create(reports, tmp_path):
    """Lane tags come from the corunning scrape. A job must not remove work
    another job produced."""
    db = tmp_path / "t.db"
    importer.run(reports, db=db)
    conn = get_conn(db)
    conn.execute("INSERT INTO runner_tags VALUES ('2026-07-15', 1, 3, 'lane:rail', 1.0)")
    conn.close()

    rebuild_tags.rebuild(db)

    conn = get_conn(db)
    kept = conn.execute(
        "SELECT count(*) FROM runner_tags WHERE tag LIKE 'lane:%'").fetchone()[0]
    conn.close()
    assert kept == 1


def test_lane_tags_are_read_again_from_the_stored_running_comment(reports, tmp_path):
    """The scrape never re-reads a meeting it has, so a lane reader that
    changes is caught up here, from the text the scrape stored. The old reader
    made this rail trip `lane:wide` off the gate; the rebuild replaces it,
    and the run with no stored text keeps what it has."""
    db = tmp_path / "t.db"
    importer.run(reports, db=db)
    conn = get_conn(db)
    conn.execute("INSERT INTO runner_comments VALUES ('2026-07-15', 1, 5, "
                 "'Taken back from a wide draw, settled in rear on the rail.', "
                 "'corunning')")
    conn.execute("INSERT INTO runner_tags VALUES ('2026-07-15', 1, 5, 'lane:wide', 1.0)")
    conn.execute("INSERT INTO runner_tags VALUES ('2026-07-15', 1, 3, 'lane:rail', 1.0)")
    conn.close()

    report = rebuild_tags.rebuild(db)

    conn = get_conn(db)
    lanes = {(r[0], r[1]) for r in conn.execute(
        "SELECT horse_no, tag FROM runner_tags WHERE tag LIKE 'lane:%'")}
    steward = {r[0] for r in conn.execute(
        "SELECT tag FROM runner_tags WHERE race_date = '2026-07-15' AND race_no = 1 "
        "AND horse_no = 5")}
    conn.close()
    assert lanes == {(5, "lane:rail"), (3, "lane:rail")}
    assert report.lane_tags == 1
    assert "wide" not in steward
    # ... and what the gate alone gave stays, for the models measured with it
    assert {"gate:wide", "gate:lane:wide"} <= steward


def _wide_count(db, horse_no: int) -> int:
    from hkrd.store.gbm import _TAGS_SQL
    conn = get_conn(db)
    got = {(r["race_date"], r["race_no"], r["horse_no"]): r["n_wide"]
           for r in conn.execute(_TAGS_SQL, ("9999-12-31",))}
    conn.close()
    return got[("2026-07-15", 1, horse_no)]


def test_the_models_wide_count_is_what_it_was_before_the_fix(reports, tmp_path):
    """Per run, the way the table always counted: a gate-only "wide" in the
    running comment beside a real one in the stewards' report is one `wide`,
    as it was, and the lane tag the gate gave counts as `lane:wide` did."""
    db = tmp_path / "t.db"
    importer.run(reports, db=db)
    conn = get_conn(db)
    conn.execute("INSERT INTO runner_comments VALUES ('2026-07-15', 1, 5, "
                 "'Taken back from a wide draw, settled in rear on the rail.', 'corunning')")
    conn.execute("INSERT INTO runner_comments VALUES ('2026-07-15', 1, 6, "
                 "'Taken back from a wide draw, settled in rear on the rail.', 'corunning')")
    conn.execute("INSERT INTO runner_comments VALUES ('2026-07-15', 1, 6, "
                 "'Raced wide throughout.', 'incident')")
    conn.close()
    rebuild_tags.rebuild(db)
    # before the fix: `wide` + `lane:wide` on both
    assert _wide_count(db, 5) == 2
    assert _wide_count(db, 6) == 2
    conn = get_conn(db)
    six = {r[0] for r in conn.execute("SELECT tag FROM runner_tags WHERE race_date = "
                                      "'2026-07-15' AND race_no = 1 AND horse_no = 6")}
    conn.close()
    assert "wide" in six and "gate:wide" not in six and "gate:lane:wide" in six


def test_no_page_shows_what_the_gate_alone_gave(reports, tmp_path):
    """`gate:` tags are the models'. The runner line every page draws, the
    phone's chips and the outlier panel read the tags the text supports."""
    from hkrd.query import horses, race, slices
    db = tmp_path / "t.db"
    importer.run(reports, db=db)
    conn = get_conn(db)
    conn.execute("INSERT INTO runner_comments VALUES ('2026-07-15', 1, 5, "
                 "'Taken back from a wide draw, settled in rear on the rail, faded inside "
                 "final 200M.', 'corunning')")
    conn.close()
    rebuild_tags.rebuild(db)
    conn = get_conn(db)
    try:
        stored = {r[0] for r in conn.execute(
            "SELECT tag FROM runner_tags WHERE race_date = '2026-07-15' AND race_no = 1 "
            "AND horse_no = 5")}
        assert {"gate:wide", "gate:lane:wide", "gate:lane:inside"} <= stored
        key = ("2026-07-15", 1, 5)
        tags, lanes = race._tags(conn, *key)
        bulk = race.tags_bulk(conn, [key]).get(key, ((), ()))
        outlier = slices._trip_tags(conn, {"race_date": key[0], "race_no": 1, "horse_no": 5})
        phone = horses.trip_tags(sorted(stored))
    finally:
        conn.close()
    assert lanes == ("rail",) and bulk[1] == ("rail",)
    for seen in (tags, bulk[0], outlier, phone["trip"], phone["vet"]):
        assert not any("gate" in t for t in seen), seen


def test_routine_and_trouble_are_counted_separately(reports, tmp_path):
    db = tmp_path / "t.db"
    importer.run(reports, db=db)
    report = rebuild_tags.rebuild(db)
    conn = get_conn(db)
    tags = {r[0] for r in conn.execute("SELECT tag FROM runner_tags")}
    conn.close()
    assert "vet_routine" in tags       # the passed examination
    assert "steadied" in tags          # real trouble
    assert "vet_finding" not in tags   # nothing here was a real finding


def test_missing_directory_is_reported(tmp_path):
    assert importer.main(["--reports", str(tmp_path / "nope")]) == 1
