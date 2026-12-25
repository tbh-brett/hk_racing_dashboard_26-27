"""jobs/repair_dividends — the dividends stored under the wrong pool, and the ones never stored.

The rows here are the ones production held on 25 Dec 2026 for four races, as the
prefix match had filed them, and the pages are HKJC's own, recorded that day. Under
test: every row ends under its own pool with nothing lost, a page is only stored when
it is this meeting's, and what cannot be settled is said rather than guessed.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from hkrd.ingest import dividends as dv
from hkrd.ingest._client import FetchError
from hkrd.jobs import repair_dividends as rd
from hkrd.store import upsert
from hkrd.store.connect import get_conn, init_db, transaction

FIXTURES = Path(__file__).parent / "fixtures"
ALL_RESULTS = (FIXTURES / "resultsall_20261114.html").read_text(encoding="utf-8")

# (date, race, winners, second, rows as the old parser stored them)
STORED = [
    # A dead heat in race 8, so two of the "Quartets" are main dividends.
    ("2026-12-23", 9, [5], 8, [
        ("QTT", "5,8,9,12", 13848.0), ("QTT", "9/5", 135.5), ("QTT", "1/8", 88.5),
        ("QTT", "9/8", 156.0), ("QTT", "10/9/5", 563.0), ("QTT", "10/1/8", 700.0),
        ("QTT", "10/9/8", 1050.0), ("QTT", "9/6/8/10/1/5", 36909.0),
        ("QTT", "9/6/8/10/9/5", 41950.0)]),
    # One treble a meeting, and unnumbered, so it was TBL that took what followed.
    ("2020-12-09", 9, [8], 10, [
        ("QTT", "8,10,2,9", 400999.0), ("QTT", "12/10", 31.0), ("TBL", "8/12/8", 12878.0),
        ("TBL", "8/12/10", 261.0), ("TBL", "2,6,12/2,8,10", 32548.0)]),
    # Five runners: no First 4 and no Quartet, so the double fell under the Trio.
    ("2023-03-19", 7, [3], 1, [("TRIO", "1,2,3", 15.0), ("TRIO", "7/1", 39.5)]),
]

# Races 5 to 7 of the meeting with an abandoned race 6: winners 12 and 9.
VOID_DAY = "2026-11-14"


def _store(conn, date: str, race_no: int, winners: list[int], second: int | None,
           rows: list[tuple]) -> None:
    upsert.upsert_races(conn, [{"race_date": date, "race_no": race_no, "venue": "ST",
                                "distance": 1200, "race_class": "Class 4"}])
    upsert.upsert_runners(conn, [
        {"race_date": date, "race_no": race_no, "horse_no": h, "horse_name": f"H{h}",
         "place": str(p)}
        for h, p in [*((w, 1) for w in winners), *([(second, 2)] if second else [])]])
    upsert.upsert_dividends(conn, [
        {"race_date": date, "race_no": race_no, "pool": p, "combination": c,
         "dividend_per_10": v}
        for p, c, v in [*(("WIN", str(w), 20.0) for w in winners), *rows]])


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "hkrd.db"
    conn = get_conn(path)
    init_db(conn)
    with transaction(conn):
        for race in STORED:
            _store(conn, *race)
        _store(conn, VOID_DAY, 5, [12], 9, [("QTT", "7/9", 1314.0), ("QTT", "4/7/9", 10991.0)])
        _store(conn, VOID_DAY, 6, [], None, [])
        _store(conn, VOID_DAY, 7, [9], 8, [])
    conn.close()
    return path


@pytest.fixture()
def hkjc(monkeypatch):
    """HKJC's all-results page as recorded, whatever date is asked for."""
    asked: list[str] = []

    def fake(url, params, session=None):
        asked.append(params["racedate"])
        return ALL_RESULTS

    monkeypatch.setattr(dv, "fetch_html", fake)
    return asked


def _rows(db, where: str = "1") -> set[tuple]:
    conn = get_conn(db)
    out = {tuple(r) for r in conn.execute(
        "SELECT race_date, race_no, pool, kind, combination, dividend_per_10 "
        f"FROM dividends WHERE {where}")}
    conn.close()
    return out


def test_a_database_from_before_the_column_gains_it_and_decides_nothing(db):
    """The one the season is run on. The rows keep the pool they were given until the
    owner runs the repair, and the survey reads them as they stand."""
    conn = get_conn(db)
    conn.execute("ALTER TABLE dividends DROP COLUMN kind")
    was = [tuple(r) for r in conn.execute("SELECT * FROM dividends ORDER BY 1, 2, 3, 4")]
    init_db(conn)
    init_db(conn)
    now = [tuple(r) for r in conn.execute("SELECT * FROM dividends ORDER BY 1, 2, 3, 4")]
    conn.close()
    assert now == [(*r, None) for r in was]
    assert len(rd.survey(db).misfiled) == 15


# ── refiling what is stored ──────────────────────────────────────────────────

def test_the_survey_names_every_misfiled_row_and_changes_none(db):
    before = _rows(db)
    d = rd.survey(db)
    assert len(d.misfiled) == 15 and not d.unplaced
    assert _rows(db) == before
    # A Quartet and a Trio on one race are what they say they are.
    assert not [r for r in d.misfiled if "/" not in r["combination"]]


def test_each_row_ends_under_its_own_pool_and_none_is_lost(db):
    amounts = {(d, n, c, v) for d, n, _, _, c, v in _rows(db)}
    assert rd.refile_stored(rd.survey(db).misfiled, db) == 15
    assert {(d, n, c, v) for d, n, _, _, c, v in _rows(db)} == amounts
    assert {r[2:] for r in _rows(db, "race_date = '2026-12-23' AND kind IS NOT NULL")} == {
        ("DBL", "main", "9/5", 135.5), ("DBL", "consolation", "1/8", 88.5),
        ("DBL", "consolation", "9/8", 156.0), ("TBL", "main", "10/9/5", 563.0),
        ("TBL", "consolation", "10/1/8", 700.0), ("TBL", "consolation", "10/9/8", 1050.0),
        ("SIXUP", "bonus", "9/6/8/10/1/5", 36909.0),
        ("SIXUP", "bonus", "9/6/8/10/9/5", 41950.0)}
    assert {r[2:] for r in _rows(db, "race_date = '2020-12-09' AND kind IS NOT NULL")} == {
        ("DBL", "consolation", "12/10", 31.0), ("TBL", "main", "8/12/8", 12878.0),
        ("TBL", "consolation", "8/12/10", 261.0), ("DT", "main", "2,6,12/2,8,10", 32548.0)}
    assert {r[2:] for r in _rows(db, "race_date = '2023-03-19' AND kind IS NOT NULL")} == {
        ("DBL", "consolation", "7/1", 39.5)}
    # No single race's pool holds a combination that spans races, and the real ones stay.
    assert not _rows(db, "pool NOT IN ('DBL','TBL','DT','TT','SIXUP') "
                         "AND instr(combination, '/') > 0")
    assert _rows(db, "pool = 'QTT'") == {
        ("2026-12-23", 9, "QTT", None, "5,8,9,12", 13848.0),
        ("2020-12-09", 9, "QTT", None, "8,10,2,9", 400999.0)}


def test_running_it_again_finds_nothing(db):
    rd.refile_stored(rd.survey(db).misfiled, db)
    after = _rows(db)
    assert rd.survey(db).misfiled == []
    assert rd.refile_stored([], db) == 0 and _rows(db) == after


def test_a_meeting_read_again_since_the_fix_keeps_hkjcs_own_row(db):
    """`nightly` and `reread_meetings` read recent meetings with the fixed parser, so
    HKJC's row can already be there beside the misfiled copy of it."""
    conn = get_conn(db)
    with transaction(conn):
        upsert.upsert_dividends(conn, [
            {"race_date": "2026-12-23", "race_no": 9, "pool": "DBL", "combination": "9/8",
             "dividend_per_10": 156.5, "kind": "consolation"}])
    conn.close()
    rd.refile_stored(rd.survey(db).misfiled, db)
    assert _rows(db, "combination = '9/8'") == {
        ("2026-12-23", 9, "DBL", "consolation", "9/8", 156.5)}


def test_a_row_with_no_winner_to_go_by_is_reported_and_left_alone(db):
    conn = get_conn(db)
    conn.execute("DELETE FROM dividends WHERE race_date = '2023-03-19' AND pool = 'WIN'")
    conn.close()
    d = rd.survey(db)
    assert [(r["race_date"], r["combination"]) for r in d.unplaced] == [("2023-03-19", "7/1")]
    assert "CANNOT BE PLACED: 2023-03-19 R7 TRIO 7/1" in d.render()
    rd.refile_stored(d.misfiled, db)
    assert _rows(db, "combination = '7/1'") == {("2023-03-19", 7, "TRIO", None, "7/1", 39.5)}


# ── reading what was never stored ────────────────────────────────────────────

def test_one_request_brings_the_whole_meeting(db, hkjc):
    rd.refile_stored(rd.survey(db).misfiled, db)
    assert VOID_DAY in rd.survey(db).dates
    assert [ok for ok, _ in rd.read_meetings([VOID_DAY], db)] == [True]
    assert hkjc == ["2026/11/14"]

    page = {(VOID_DAY, n, r["pool"], r["kind"], r["combination"], r["dividend_per_10"])
            for n, rows in dv.parse_resultsall(ALL_RESULTS).items() for r in rows}
    assert _rows(db, f"race_date = '{VOID_DAY}'") == page       # the refiled rows with it
    assert (VOID_DAY, 5, "DBL", "main", "7/12", 3259.0) in page
    assert (VOID_DAY, 6, "DBL", "main", "12/F", 321.0) in page  # settled on the void race
    # It has its doubles now, so it is not asked for again. The rest still are.
    assert VOID_DAY not in rd.survey(db).dates


def test_a_quartet_dropped_for_its_part_unit_is_asked_for_and_comes(db, monkeypatch):
    """2026-11-08 race 7, one of the five. Its double is on file, so the missing
    Quartet is the only thing that says the meeting has to be read again."""
    conn = get_conn(db)
    with transaction(conn):
        _store(conn, "2026-11-08", 7, [14], 10, [("F4", "9,10,12,14", 54387.0)])
        upsert.upsert_dividends(conn, [
            {"race_date": "2026-11-08", "race_no": 7, "pool": "DBL", "combination": "4/14",
             "dividend_per_10": 1743.0, "kind": "main"}])
    conn.close()
    d = rd.survey(db)
    assert d.no_quartet == {"2026-11-08": 1} and "2026-11-08" in d.dates
    assert "2026-11-08" not in d.no_main

    race = (FIXTURES / "dividends_20261108_st_r7.html").read_text(encoding="utf-8")
    table = race[race.index("<table"):race.index("</table>") + 8]
    monkeypatch.setattr(dv, "fetch_html", lambda url, params, session=None:
                        f"<div><div>Race 7</div><div>{table}</div></div>")
    assert [ok for ok, _ in rd.read_meetings(["2026-11-08"], db)] == [True]
    assert _rows(db, "race_date = '2026-11-08' AND pool = 'QTT'") == {
        ("2026-11-08", 7, "QTT", None, "14,10,9,12", 2350712.0)}
    assert rd.survey(db).no_quartet == {}


def test_another_meetings_page_is_refused_whole(db, hkjc):
    """HKJC answers a date it cannot serve with some other page. Its winners say so."""
    before = _rows(db)
    [(ok, said)] = rd.read_meetings(["2026-12-23"], db)
    assert not ok and "REFUSED" in said
    conn = get_conn(db)
    conn.execute("UPDATE runners SET horse_no = 3 WHERE race_date = ? AND race_no = 7 "
                 "AND place = 1", (VOID_DAY,))
    conn.close()
    [(ok, said)] = rd.read_meetings([VOID_DAY], db)
    assert not ok and "race 7 are [9] on the page and [3] on file" in said
    assert _rows(db) == before


def test_a_stored_row_hkjc_does_not_have_is_said_and_not_removed(db, hkjc):
    conn = get_conn(db)
    with transaction(conn):
        upsert.upsert_dividends(conn, [
            {"race_date": VOID_DAY, "race_no": 5, "pool": "DBL", "combination": "7/3",
             "dividend_per_10": 99.0, "kind": "consolation"}])
    conn.close()
    rd.refile_stored(rd.survey(db).misfiled, db)
    [(_, said)] = rd.read_meetings([VOID_DAY], db)
    assert "NOT ON HKJC'S PAGE: [(5, 'DBL', '7/3')]" in said
    assert _rows(db, "combination = '7/3'")


def test_a_race_the_archive_does_not_hold_is_not_invented(db, hkjc):
    """28 Dec 2022 ran nine races and seven are on file."""
    conn = get_conn(db)
    for table in ("dividends", "runners", "races"):
        conn.execute(f"DELETE FROM {table} WHERE race_date = ? AND race_no = 7", (VOID_DAY,))
    conn.close()
    rd.refile_stored(rd.survey(db).misfiled, db)
    [(ok, said)] = rd.read_meetings([VOID_DAY], db)
    assert ok and "no race 7 on file" in said
    assert not _rows(db, f"race_date = '{VOID_DAY}' AND race_no = 7")


def test_a_host_that_is_down_is_not_asked_for_every_meeting(db, monkeypatch):
    asked = []

    def fake(url, params, session=None):
        asked.append(params["racedate"])
        raise FetchError("no route to host")

    monkeypatch.setattr(dv, "fetch_html", fake)
    said = list(rd.read_meetings([f"2026-01-{d:02}" for d in range(1, 20)], db))
    assert len(asked) == rd.GIVE_UP_AFTER
    assert not any(ok for ok, _ in said) and "stopped" in said[-1][1]


# ── the command ──────────────────────────────────────────────────────────────

def test_without_fix_the_command_only_reports(db, hkjc, capsys):
    before = _rows(db)
    assert rd.main(["--db", str(db)]) == 0
    assert _rows(db) == before and hkjc == []
    assert "nothing changed" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        rd.main(["--db", str(db), "--fetch"])


def test_fix_refiles_and_only_fetch_asks_hkjc(db, hkjc, capsys):
    assert rd.main(["--db", str(db), "--fix"]) == 0
    assert hkjc == [] and "refiled 15 rows" in capsys.readouterr().out
    assert rd.main(["--db", str(db), "--fix", "--fetch", "--from", VOID_DAY,
                    "--to", VOID_DAY]) == 0
    assert hkjc == ["2026/11/14"]
