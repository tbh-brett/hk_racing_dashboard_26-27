"""jobs/nightly — what the scheduled run decides, and what it says when it fails.

The point of these is the DECISION, not the fetching. A scheduled scrape that
picks the wrong dates is invisible: the dashboard keeps serving last week and
looks exactly as it did when it was right.
"""
from __future__ import annotations

import datetime as dt

import pytest

from hkrd.ingest._client import FetchError, NotFound
from hkrd.ingest import racecard
from hkrd.jobs import nightly
from hkrd.store import job_log, upsert
from hkrd.store.connect import get_conn, init_db, transaction

TODAY = dt.date(2026, 8, 26)


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "nightly.db"
    monkeypatch.setenv("HKRD_DB", str(path))
    conn = get_conn(path)
    init_db(conn)
    conn.close()
    return path


def _meeting(db, date: str, venue: str, *, races: int = 3,
             results: bool = True, dividends: bool = True,
             sectionals: bool = True, comments: bool = True) -> None:
    """A meeting in whatever state of completeness the test needs.

    Four sources, not two. Results and dividends land within the hour; the
    sectional times and the comments on running do not, and a meeting called
    settled is never looked at again.
    """
    conn = get_conn(db)
    with transaction(conn):
        upsert.upsert_races(conn, [
            {"race_date": date, "race_no": n, "venue": venue, "distance": 1200,
             "course": "A", "surface": "Turf", "going": "G", "race_class": "4"}
            for n in range(1, races + 1)])
        upsert.upsert_runners(conn, [
            {"race_date": date, "race_no": n, "horse_no": h,
             "horse_name": f"HORSE {n}{h}",
             "place": str(h) if results else None,
             "section_times": "24.13; 22.33; 22.13" if sectionals else None}
            for n in range(1, races + 1) for h in (1, 2)])
        if dividends:
            upsert.upsert_dividends(conn, [
                {"race_date": date, "race_no": n, "pool": pool,
                 "combination": combo, "dividend": 25.0}
                for n in range(1, races + 1) for pool, combo in (("WIN", "1"), ("TRIO", "1,2,3"))])
        # HKJC serves this exact sentence for every runner until the stewards'
        # comments are published, so an unpublished meeting has rows and no
        # content. Storing it and calling the meeting settled is what left
        # 2026-09-06 with no tags on any runner.
        conn.executemany(
            "INSERT OR REPLACE INTO runner_comments (race_date, race_no, "
            "horse_no, comment_text, source) VALUES (?,?,?,?,'corunning')",
            [(date, n, h,
              "Chased the leader, kept on well." if comments
              else "No Comments on Running information for this horse.")
             for n in range(1, races + 1) for h in (1, 2)])
    conn.close()


def _plans(db, **kw) -> dict[str, nightly.Plan]:
    return {p.date: p for p in nightly.plan_window(db, today=TODAY, **kw)}


# ── the decision ─────────────────────────────────────────────────────────────

def test_a_settled_meeting_is_left_alone(db):
    """All four sources for every race means it will never change again.
    Re-fetching it is eleven requests of noise against a public site."""
    _meeting(db, "2026-08-23", "ST")
    p = _plans(db)["2026-08-23"]
    assert not p.act and p.venue == "ST" and "settled" in p.reason


def test_a_meeting_missing_sectionals_is_not_settled(db):
    """Section times are published after the result, and a meeting called
    settled is never looked at again. Testing only the fast sources is how
    every meeting since mid-July ended up with none."""
    _meeting(db, "2026-08-23", "ST", sectionals=False)
    p = _plans(db)["2026-08-23"]
    assert p.act and "without sectionals" in p.reason


def test_a_meeting_whose_comments_are_all_placeholders_is_not_settled(db):
    """HKJC serves "No Comments on Running information for this horse." for
    every runner until the stewards' comments are published. Rows exist and say
    nothing, and the tags derived from them are empty — which is how
    2026-09-06 finished with 119 comments and 0 tags."""
    _meeting(db, "2026-08-23", "ST", comments=False)
    p = _plans(db)["2026-08-23"]
    assert p.act and "without comments" in p.reason


def _void_race(db, date: str, race_no: int) -> None:
    """A race on the card that was never run: no result, no dividend."""
    conn = get_conn(db)
    with transaction(conn):
        upsert.upsert_races(conn, [
            {"race_date": date, "race_no": race_no, "venue": "ST",
             "distance": 1200, "course": "A", "surface": "Turf", "going": "G",
             "race_class": "4"}])
    conn.close()


def test_a_void_race_does_not_keep_the_comments_from_being_asked_for(db):
    """14 Nov 2026: 11 races carded, 10 run. Counted, the void race kept the
    meeting unsettled, so it never reached the comments-only path and its
    comments on running were never fetched. Once past the main window it is
    asked about for those alone."""
    _meeting(db, "2026-08-10", "ST", comments=False)        # TODAY - 16
    _void_race(db, "2026-08-10", 4)
    p = _plans(db)["2026-08-10"]
    assert p.act and p.comments_only


def test_a_void_race_with_comments_in_is_settled(db):
    _meeting(db, "2026-08-23", "ST")                        # TODAY - 3
    _void_race(db, "2026-08-23", 4)
    p = _plans(db)["2026-08-23"]
    assert not p.act and "settled, 3 races" in p.reason


def test_a_double_settled_on_a_void_race_does_not_make_it_a_race_that_ran(db):
    """HKJC pays the double and the Six Up that end on an abandoned race, on that
    race's page (14 Nov 2026 race 6: `12/F`). Read as "this race has paid", the
    one race with no result would keep the whole meeting unsettled again."""
    _meeting(db, "2026-08-23", "ST")
    _void_race(db, "2026-08-23", 4)
    conn = get_conn(db)
    with transaction(conn):
        upsert.upsert_dividends(conn, [
            {"race_date": "2026-08-23", "race_no": 4, "pool": "DBL",
             "combination": "12/F", "dividend_per_10": 321.0, "kind": "main"}])
    conn.close()
    p = _plans(db)["2026-08-23"]
    assert not p.act and "settled, 3 races" in p.reason


def test_the_four_pools_stored_during_the_meeting_are_not_the_whole_table(db):
    """`fetch_run_races` stores win, place, quinella and quinella place minutes after
    each race, for the desk. Read as "this race has paid", the evening's scrape
    would never come for the tierce, the trio, the doubles or the Six Up."""
    _meeting(db, "2026-08-25", "ST", dividends=False)
    conn = get_conn(db)
    with transaction(conn):
        upsert.upsert_dividends(conn, [
            {"race_date": "2026-08-25", "race_no": n, "pool": pool, "combination": combo,
             "dividend_per_10": 25.0} for n in (1, 2, 3)
            for pool, combo in (("WIN", "1"), ("PLACE", "1"), ("QIN", "1,2"), ("QPL", "1,2"))])
    conn.close()
    p = _plans(db)["2026-08-25"]
    assert p.act and not p.comments_only and "3 without dividends" in p.reason


def test_a_race_still_waiting_on_last_nights_results_is_not_void(db):
    """The day after, a race with no result is a result still to fetch."""
    _meeting(db, "2026-08-25", "ST")                        # TODAY - 1
    _void_race(db, "2026-08-25", 4)
    p = _plans(db)["2026-08-25"]
    assert p.act and "without results" in p.reason


def test_a_race_hkjc_called_off_is_not_waited_for_even_the_same_night(db):
    """The rule above has to wait two days, because nothing said why the race had no
    result. HKJC's own word does (`store/no_result`)."""
    from hkrd.store import no_result
    _meeting(db, "2026-08-25", "ST")
    _void_race(db, "2026-08-25", 4)
    assert _plans(db)["2026-08-25"].act
    conn = get_conn(db)
    with transaction(conn):
        no_result.declare(conn, "2026-08-25", 4, "abandoned")
    conn.close()
    p = _plans(db)["2026-08-25"]
    assert not p.act and "settled, 3 races" in p.reason


def test_a_meeting_missing_dividends_is_picked_up(db):
    _meeting(db, "2026-08-24", "HV", dividends=False)
    p = _plans(db)["2026-08-24"]
    assert p.act and "without dividends" in p.reason


def test_a_card_with_no_results_is_picked_up(db):
    _meeting(db, "2026-08-25", "ST", results=False, dividends=False)
    p = _plans(db)["2026-08-25"]
    assert p.act and "without results" in p.reason


def test_tomorrows_card_is_refetched_because_horses_get_scratched(db):
    _meeting(db, "2026-08-27", "HV", results=False, dividends=False)
    p = _plans(db)["2026-08-27"]
    assert p.act and p.venue == "HV"


def test_a_date_the_database_has_never_seen_has_no_venue_so_both_are_probed(db):
    p = _plans(db)["2026-08-22"]
    assert p.act and p.venue is None


def test_a_card_days_ahead_is_asked_for_before_the_day_before(db):
    """HKJC puts a card up two to three days early. Looking one day ahead left
    the 6 Dec 2026 card unfetched from Thursday to Saturday."""
    p = _plans(db)["2026-08-30"]                 # TODAY + 4
    assert p.act and p.venue is None


def test_a_card_stored_days_ahead_waits_for_the_day_before(db):
    """Once a far card is stored it is not re-read five times a day for three
    days: tomorrow's re-read, as before, picks up the scratchings."""
    _meeting(db, "2026-08-29", "ST", results=False, dividends=False)
    p = _plans(db)["2026-08-29"]                 # TODAY + 3
    assert not p.act and p.venue == "ST" and "carded" in p.reason


def test_the_window_is_the_days_asked_for(db):
    plans = _plans(db, back=2, ahead=1)
    assert sorted(plans) == ["2026-08-24", "2026-08-25", "2026-08-26",
                             "2026-08-27"]


def test_planning_makes_no_requests(db, monkeypatch):
    """A plan is a database read. If it reaches the network, a dry run is a
    scrape and the operator has no way to ask what tonight would do."""
    def explode(*a, **k):
        raise AssertionError("plan_window made an HTTP request")
    monkeypatch.setattr(racecard, "fetch_race", explode)
    monkeypatch.setattr(racecard, "fetch_meeting", explode)
    _meeting(db, "2026-08-24", "HV", dividends=False)
    assert nightly.run(db, today=TODAY, dry_run=True).plans


# ── the probe ────────────────────────────────────────────────────────────────

def test_a_404_means_no_meeting(db, monkeypatch):
    monkeypatch.setattr(racecard, "fetch_race",
                        lambda *a, **k: (_ for _ in ()).throw(NotFound("404")))
    assert nightly.probe("2026-08-22", "ST")[0] == "none"


def test_a_page_that_will_not_parse_is_not_the_same_as_no_meeting(db, monkeypatch):
    """A non-race day is `none`: HKJC serves an error panel for it and
    `racecard.fetch_race` raises NotFound. A page that is neither a card nor
    that panel is the third shape, and it stays distinguishable from both."""
    monkeypatch.setattr(racecard, "fetch_race", lambda *a, **k: (
        _ for _ in ()).throw(racecard.RacecardError("no race card table found")))
    assert nightly.probe("2026-08-22", "ST")[0] == "unparsed"


def test_an_empty_card_table_is_no_meeting(db, monkeypatch):
    monkeypatch.setattr(racecard, "fetch_race",
                        lambda *a, **k: {"race": {}, "runners": []})
    assert nightly.probe("2026-08-22", "ST")[0] == "none"


def test_a_card_with_runners_is_a_meeting(db, monkeypatch):
    monkeypatch.setattr(racecard, "fetch_race",
                        lambda *a, **k: {"race": {}, "runners": [{}, {}, {}]})
    verdict, detail = nightly.probe("2026-08-22", "ST")
    assert verdict == "card" and "3 declared" in detail


# ── what it says when it goes wrong ──────────────────────────────────────────

def test_a_window_where_nothing_parsed_is_reported_not_swallowed(db, monkeypatch):
    """Five quiet nights and a changed layout look identical from here. The
    job says so rather than exiting 0 on an empty window."""
    monkeypatch.setattr(racecard, "fetch_race", lambda *a, **k: (
        _ for _ in ()).throw(racecard.RacecardError("no race card table found")))
    report = nightly.run(db, today=TODAY, derive=False)
    assert not report.ok
    assert "would not parse" in report.errors[0]


def test_a_quiet_night_is_not_an_error(db, monkeypatch):
    monkeypatch.setattr(racecard, "fetch_race",
                        lambda *a, **k: (_ for _ in ()).throw(NotFound("404")))
    report = nightly.run(db, today=TODAY, derive=False)
    assert report.ok
    assert report.one_line() == "nothing outstanding"


def test_a_meeting_the_database_knows_about_that_returns_nothing_is_an_error(
        db, monkeypatch):
    """This is the failure that must never be quiet: the card was scraped on
    Tuesday, so we KNOW Wednesday raced, and Wednesday night came back empty."""
    _meeting(db, "2026-08-25", "ST", results=False, dividends=False)

    from hkrd.jobs import scrape_meeting as scrape_job
    monkeypatch.setattr(scrape_job, "scrape_meeting",
                        lambda date, venue, **k: scrape_job.ScrapeReport(
                            date=date, venue=venue,
                            errors=["results: HTTP 503"]))
    monkeypatch.setattr(racecard, "fetch_race",
                        lambda *a, **k: (_ for _ in ()).throw(NotFound("404")))

    report = nightly.run(db, today=TODAY, derive=False)
    assert not report.ok
    assert any("2026-08-25 ST" in e and "no races" in e for e in report.errors)


def test_a_transport_failure_does_not_read_as_no_meeting(db, monkeypatch):
    monkeypatch.setattr(racecard, "fetch_race", lambda *a, **k: (
        _ for _ in ()).throw(FetchError("failed after 3 attempts")))
    assert nightly.probe("2026-08-22", "ST")[0] == "unparsed"


# ── the record it leaves ─────────────────────────────────────────────────────

def test_the_run_is_recorded_before_it_finishes(db):
    """An interrupted run and a run that never started must not look alike."""
    conn = get_conn(db)
    init_db(conn)
    try:
        with job_log.running("nightly", db):
            mid = job_log.last_run(conn, "nightly")
            assert mid is not None
            assert mid["ok"] is None and mid["finished_at"] is None
    finally:
        conn.close()


def test_a_failure_is_recorded_as_a_failure(db):
    conn = get_conn(db)
    init_db(conn)
    try:
        with job_log.running("nightly", db) as outcome:
            outcome["ok"] = False
            outcome["detail"] = "1 error(s): results: HTTP 503"
        row = job_log.last_run(conn, "nightly")
        assert row["ok"] is False and "503" in row["detail"]
    finally:
        conn.close()


def test_a_raised_exception_still_closes_the_row(db):
    conn = get_conn(db)
    init_db(conn)
    try:
        with pytest.raises(ValueError):
            with job_log.running("nightly", db):
                raise ValueError("scraper blew up")
        row = job_log.last_run(conn, "nightly")
        assert row["ok"] is False and "scraper blew up" in row["detail"]
    finally:
        conn.close()


# ── the card, which is a result, and which gets ranked ───────────────────────

def _card_only_scrape(monkeypatch, declared: int = 12):
    """What `scrape_meeting` returns for a meeting that has not been run: the
    declared field stored, and not one race of results."""
    from hkrd.jobs import scrape_meeting as scrape_job
    monkeypatch.setattr(scrape_job, "scrape_meeting",
                        lambda date, venue, **k: scrape_job.ScrapeReport(
                            date=date, venue=venue, declared=declared))
    monkeypatch.setattr(racecard, "fetch_race",
                        lambda *a, **k: (_ for _ in ()).throw(NotFound("404")))


def test_refreshing_an_upcoming_card_is_not_an_error(db, monkeypatch):
    """A card scrape stores the field and counts no races, and this used to be
    logged as "the database has this meeting but the scrape returned no races"
    -- seven runs in a row from 2026-09-11 to race morning on 09-13, every one
    a successful fetch that picked up the scratchings. A declared field is a
    result."""
    tomorrow = (TODAY + dt.timedelta(days=1)).isoformat()
    _meeting(db, tomorrow, "HV", results=False, dividends=False)
    _card_only_scrape(monkeypatch)

    report = nightly.run(db, today=TODAY, derive=False)
    assert report.ok, report.errors
    assert any(tomorrow in s and "card" in s and "declared" in s
               for s in report.scraped)


def test_an_upcoming_card_is_scored_for_sarr(db, monkeypatch):
    """The dateless derive only reaches races with finishing times, so an
    upcoming card was ranked only when someone pressed Card in the header.
    2026-09-13 had ranks on race day because it was scored by hand."""
    from hkrd.jobs import derive_all
    tomorrow = (TODAY + dt.timedelta(days=1)).isoformat()
    _meeting(db, tomorrow, "HV", results=False, dividends=False)
    _card_only_scrape(monkeypatch)

    calls = []

    class Out:
        errors: list = []
        written = {"runner_sarr": 24}

    monkeypatch.setattr(derive_all, "run",
                        lambda db=None, **k: calls.append(k) or Out())

    report = nightly.run(db, today=TODAY)
    assert {"date": tomorrow, "only": ("sarr",)} in calls
    assert any(tomorrow in c and "SARR" in c for c in report.scored_cards)
    assert "SARR" in report.one_line()


def test_the_card_is_rescored_every_time_it_lands(db, monkeypatch):
    """Not once. The job refetches a card through to race day, which is how
    replacements arrive, and a card scored once leaves a replacement with a
    blank that looks exactly like a debutant's."""
    from hkrd.jobs import derive_all
    tomorrow = (TODAY + dt.timedelta(days=1)).isoformat()
    _meeting(db, tomorrow, "HV", results=False, dividends=False)
    _card_only_scrape(monkeypatch)

    calls = []

    class Out:
        errors: list = []
        written = {"runner_sarr": 24}

    monkeypatch.setattr(derive_all, "run",
                        lambda db=None, **k: calls.append(k) or Out())
    nightly.run(db, today=TODAY)
    nightly.run(db, today=TODAY)
    assert sum(1 for c in calls if c.get("date") == tomorrow) == 2


def test_a_settled_meeting_with_scratchings_is_not_rescored(db):
    """Every settled meeting carries scratched runners with no finishing time.
    Testing for THOSE would rescore every recent meeting every night; the test
    is a race nobody has run."""
    _meeting(db, "2026-08-23", "ST")
    conn = get_conn(db)
    with transaction(conn):
        upsert.upsert_runners(conn, [
            {"race_date": "2026-08-23", "race_no": 1, "horse_no": 9,
             "horse_name": "SCRATCHED", "place": None}])
    conn.close()
    assert nightly._unrun(db, "2026-08-23") is False


def test_a_card_nobody_has_run_is_unrun(db):
    _meeting(db, "2026-08-27", "HV", results=False, dividends=False)
    assert nightly._unrun(db, "2026-08-27") is True


def test_one_card_that_will_not_score_does_not_stop_the_others(db, monkeypatch):
    from hkrd.jobs import derive_all
    _meeting(db, "2026-08-27", "HV", results=False, dividends=False)
    _meeting(db, "2026-08-28", "ST", results=False, dividends=False)

    def boom(db=None, **k):
        if k.get("date") == "2026-08-27":
            raise RuntimeError("history would not load")

        class Out:
            errors: list = []
            written = {"runner_sarr": 6}
        return Out()

    monkeypatch.setattr(derive_all, "run", boom)
    report = nightly.NightlyReport()
    nightly._score_cards(report, ["2026-08-27", "2026-08-28"], db=db)
    assert any("2026-08-27" in e and "SARR" in e for e in report.errors)
    assert any("2026-08-28" in c for c in report.scored_cards)
