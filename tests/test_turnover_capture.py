"""Pool turnover ends on HKJC's shut, as the prices do, not on the pair cadence.

On 2026-12-13 Sha Tin, R10 was due off at 18:15 and HKJC shut its pools at
18:19. Turnover rides the pair cadence, five minutes near the off, so its last
read was 18:15:02; the 18:19 tick that saw the shut was four minutes after it
and not due, and from 18:20 nothing was live. Every pool of R10 and the last
four minutes of its money were never read, while the win prices ran to 18:19:01.

These replay that shape against the recorded pools reply: a race running late,
selling past its scheduled off, then shut.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from hkrd.ingest import odds as odds_ingest
from hkrd.ingest import turnover as turnover_ingest
from hkrd.jobs import scrape_odds
from hkrd.store import upsert
from hkrd.store.connect import get_conn, init_db, transaction

FIXTURES = Path(__file__).parent / "fixtures"
DATE = "2026-09-05"          # the date the recorded replies are about
VENUE = "ST"
RACES = (1, 2, 4)            # the races the recorded reply carries
OFF = "18:15"


def _at(hhmm: str) -> dt.datetime:
    return dt.datetime.fromisoformat(f"{DATE}T{hhmm}:00")


def _replies() -> dict[str, dict]:
    """The recorded replies, relabelled from the simulcast S1 to ST."""
    out = {}
    for name in ("odds_meetings", "odds_pools_live"):
        text = (FIXTURES / f"{name}.json").read_text(encoding="utf-8")
        text = text.replace('"venueCode": "S1"', f'"venueCode": "{VENUE}"')
        out[name] = json.loads(text.replace("20260905S1", f"20260905{VENUE}"))
    return out


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "turnover.db"
    conn = get_conn(path)
    init_db(conn)
    with transaction(conn):
        upsert.upsert_races(conn, [
            {"race_date": DATE, "race_no": n, "venue": VENUE, "course": "A",
             "surface": "Turf", "going": "G", "distance": 1800,
             "off_time": OFF} for n in RACES])
    conn.close()
    return path


@pytest.fixture()
def market(monkeypatch):
    """The odds endpoint from the recorded replies, and a turnover read
    stamped two seconds into the tick, as the real one lands.

    Returns (state, tick): `state` holds the request log, a switch to shut the
    pools and a switch to make the turnover read fail."""
    replies = _replies()
    state = {"requests": [], "turnover_reads": [], "fail_turnover": False,
             "now": None}
    by_op = {"racingChanges": "odds_meetings", "racing": "odds_pools_live"}

    def fetch_json(url, payload, **kw):
        state["requests"].append(payload["operationName"])
        return replies[by_op[payload["operationName"]]]

    def fetch_turnover(date, venue, *, session=None, expect_id=None):
        state["turnover_reads"].append(state["now"])
        if state["fail_turnover"]:
            raise odds_ingest.OddsError("odds endpoint: 503")
        at = (state["now"] + dt.timedelta(seconds=2)).isoformat()
        return [{"race_date": date, "race_no": n, "pool": pool,
                 "captured_at": at, "turnover": 1000.0, "merged_into": None}
                for n in RACES for pool in ("WIN", "PLA", "QIN", "QPL")]

    real_fetch_meeting = odds_ingest.fetch_meeting

    def fetch_meeting(*a, **kw):
        # The real parse of the recorded reply, on the tick's clock rather than
        # the wall's, so the cadence ladder sees the minutes go by.
        snaps = real_fetch_meeting(*a, **kw)
        for snap in snaps:
            snap["scraped_at"] = (state["now"] + dt.timedelta(seconds=1)).isoformat()
        return snaps

    monkeypatch.setattr(odds_ingest, "fetch_json", fetch_json)
    monkeypatch.setattr(odds_ingest, "fetch_meeting", fetch_meeting)
    monkeypatch.setattr(turnover_ingest, "fetch_turnover", fetch_turnover)

    def shut() -> None:
        for pool in replies["odds_pools_live"]["data"]["raceMeetings"][0]["pmPools"]:
            pool["status"] = pool["sellStatus"] = "STOP_SELL"

    def tick(hhmm: str, db) -> scrape_odds.OddsRun:
        state["now"] = _at(hhmm)
        # Unattended, as cron runs it: the ladder and the shut list apply.
        return scrape_odds.run(db=str(db), today=dt.date.fromisoformat(DATE),
                               now=state["now"])

    state["shut"] = shut
    return state, tick


def _turnover_at(db) -> list[str]:
    conn = get_conn(db)
    try:
        return [r[0] for r in conn.execute(
            "SELECT DISTINCT captured_at FROM odds_pool_turnover "
            "WHERE race_no = 4 ORDER BY captured_at")]
    finally:
        conn.close()


def _closed_at(db, race_no: int = 4) -> str:
    conn = get_conn(db)
    try:
        return conn.execute(
            "SELECT closed_at FROM market_close WHERE race_date = ? "
            "AND race_no = ?", (DATE, race_no)).fetchone()[0]
    finally:
        conn.close()


def _run_late(state, tick, db) -> None:
    """Off due 18:15, still selling to 18:18, shut seen at 18:19."""
    for hhmm in ("18:15", "18:16", "18:17", "18:18"):
        tick(hhmm, db)
    state["shut"]()


def test_the_tick_that_sees_the_shut_reads_the_settled_pool(db, market):
    state, tick = market
    _run_late(state, tick, db)
    # The cadence is unchanged while the race sells: one read at 18:15, and
    # none in the four minutes after it that the pair ladder does not cover.
    assert _turnover_at(db) == [f"{DATE}T18:15:02"]

    report = tick("18:19", db)
    assert sorted(report.closed) == list(RACES)
    assert report.pairs == 0, "the pair cadence itself is not what changed"
    assert report.turnover > 0
    assert report.owed == list(RACES)
    stamps = _turnover_at(db)
    assert stamps == [f"{DATE}T18:15:02", f"{DATE}T18:19:02"]
    assert stamps[-1] >= _closed_at(db), "the last read must follow the shut"


def test_a_shut_race_with_its_settled_pool_is_not_asked_about_again(db, market):
    state, tick = market
    _run_late(state, tick, db)
    tick("18:19", db)
    before = len(state["requests"])

    report = tick("18:20", db)
    assert report.attempted == 0 and report.owed == []
    assert len(state["requests"]) == before, "a finished meeting reached HKJC"
    assert state["turnover_reads"][-1] == _at("18:19")


def test_a_failed_read_at_the_shut_is_asked_again_for_turnover_only(db, market):
    """The close is already recorded, so the prices are over; only the pool is
    still owed, and the retry must not re-price a race that has been run."""
    state, tick = market
    _run_late(state, tick, db)
    state["fail_turnover"] = True
    first = tick("18:19", db)
    assert any(n.startswith("turnover:") for n in first.notes)
    assert _turnover_at(db) == [f"{DATE}T18:15:02"]

    state["fail_turnover"] = False
    pools_asked = state["requests"].count("racing")
    report = tick("18:20", db)
    assert report.attempted == 0 and report.win_place == 0
    assert report.owed == list(RACES)
    assert state["requests"].count("racing") == pools_asked, "re-priced a shut race"
    assert _turnover_at(db)[-1] == f"{DATE}T18:20:02"
    assert "turnover only" in report.line()

    conn = get_conn(db)
    try:
        ok = conn.execute("SELECT ok FROM job_runs WHERE job = 'scrape_odds' "
                          "ORDER BY rowid DESC LIMIT 1").fetchone()["ok"]
    finally:
        conn.close()
    assert ok == 1

    tick("18:21", db)
    assert state["turnover_reads"][-1] == _at("18:20"), "owed only once read"


def test_a_settled_pool_never_read_is_given_up_with_the_clock_backstop(
        db, market):
    """Owed for as long as the clock would follow a race whose shut nobody saw,
    and not a request a minute for the rest of the evening after that."""
    state, tick = market
    _run_late(state, tick, db)
    state["fail_turnover"] = True
    tick("18:19", db)
    tick("18:49", db)
    assert state["turnover_reads"][-1] == _at("18:49")

    reads = len(state["turnover_reads"])
    report = tick("18:50", db)
    assert report.owed == [] and len(state["turnover_reads"]) == reads


def test_turnover_switched_off_owes_nothing(db, market):
    state, tick = market
    _run_late(state, tick, db)
    state["now"] = _at("18:19")
    report = scrape_odds.run(db=str(db), today=dt.date.fromisoformat(DATE),
                             now=state["now"], turnover=False)
    assert report.owed == [] and report.turnover == 0
    assert state["turnover_reads"][-1] == _at("18:15")
