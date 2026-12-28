"""Pool turnover and pair prices end on HKJC's shut, as the win prices do, and not
on the pair cadence.

On 2026-12-13 Sha Tin, R10 was due off at 18:15 and HKJC shut its pools at
18:19. Turnover rides the pair cadence, five minutes near the off, so its last
read was 18:15:02; the 18:19 tick that saw the shut was four minutes after it
and not due, and from 18:20 nothing was live. Every pool of R10 and the last
four minutes of its money were never read, while the win prices ran to 18:19:01.

The quinella and quinella-place prices had the same hole. On 2026-12-26 the last
pair price of ten races in eleven was one to four minutes older than the shut,
and 35% of the quinella-place money came in after it. The reply that reports the
shut carries those prices, so keeping them costs no request.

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
from hkrd.query import pools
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
    state["pools"] = (
        replies["odds_pools_live"]["data"]["raceMeetings"][0]["pmPools"])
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


# ── the pair pools end there too ─────────────────────────────────────────────

def _pairs_at(db, race_no: int = 4) -> list[str]:
    conn = get_conn(db)
    try:
        return [r[0] for r in conn.execute(
            "SELECT DISTINCT captured_at FROM odds_pairs "
            "WHERE race_no = ? ORDER BY captured_at", (race_no,))]
    finally:
        conn.close()


def _latest_pairs(db, pool: str = "QIN"):
    conn = get_conn(db)
    try:
        return pools.latest_pair_odds(DATE, 4, pool, conn=conn)
    finally:
        conn.close()


def test_the_tick_that_sees_the_shut_keeps_the_pair_prices(db, market):
    """The last pair price is the one a ticket is paid at, and it comes in the
    reply that already said the pool had shut."""
    state, tick = market
    _run_late(state, tick, db)
    # The ladder is what it was while the race sells: nothing since 18:15.
    assert _pairs_at(db) == [f"{DATE}T18:15:01"]
    asked = state["requests"].count("racing")

    report = tick("18:19", db)
    assert state["requests"].count("racing") == asked + 1, "it cost a request"
    assert report.pairs > 0 and "pair odds" in report.line()
    assert _pairs_at(db) == [f"{DATE}T18:15:01", f"{DATE}T18:19:01"]
    assert _pairs_at(db)[-1] >= _closed_at(db)
    prices, at = _latest_pairs(db)
    assert prices and at == f"{DATE}T18:19:01"

    tick("18:20", db)
    assert _pairs_at(db)[-1] == f"{DATE}T18:19:01", "a shut race was read again"


def test_the_pair_ladder_is_unchanged_while_a_race_sells(db, market):
    """Pairs are 88% of the rows and nothing deletes them, so the minutes before
    the shut still write win and place prices alone."""
    _, tick = market
    tick("18:15", db)
    for hhmm in ("18:16", "18:17", "18:18", "18:19"):
        report = tick(hhmm, db)
        assert report.win_place > 0 and report.pairs == 0, hhmm
    assert tick("18:20", db).pairs > 0


def test_closing_pairs_that_fall_on_a_pair_tick_are_counted_once(db, market):
    state, tick = market
    tick("18:15", db)
    state["shut"]()
    report = tick("18:20", db)          # five minutes on, so the ladder is due
    conn = get_conn(db)
    try:
        stored = conn.execute("SELECT count(*) FROM odds_pairs WHERE captured_at"
                              " = ?", (f"{DATE}T18:20:01",)).fetchone()[0]
    finally:
        conn.close()
    assert report.pairs == stored > 0


@pytest.mark.parametrize("nodes", ["none", "blank", "999"])
def test_a_shut_with_no_pair_prices_says_so_and_hides_nothing(db, market, nodes):
    """`latest_pair_odds` reads the last capture alone. A blank matrix kept as
    the last one would empty the pair panel of every race on the card."""
    state, tick = market
    _run_late(state, tick, db)
    before = _latest_pairs(db)
    for pool in state["pools"]:
        if pool["oddsType"] in ("QIN", "QPL"):
            if nodes == "none":
                pool["oddsNodes"] = []
            for node in pool["oddsNodes"]:
                node["oddsValue"] = "" if nodes == "blank" else "999"

    report = tick("18:19", db)
    assert sorted(report.closed) == list(RACES)
    assert report.win_place > 0 and report.pairs == 0
    assert "R4: shut with no pair prices in the reply" in report.notes
    assert _latest_pairs(db) == before


def test_a_race_is_not_marked_shut_when_its_pair_prices_could_not_be_kept(
        db, market, monkeypatch):
    """One transaction. A close recorded without them would never be asked
    about again, and the prices would be gone for good."""
    state, tick = market
    _run_late(state, tick, db)
    real = upsert.upsert_odds_pairs

    def fail(*a, **kw):
        raise RuntimeError("disk full")

    monkeypatch.setattr(upsert, "upsert_odds_pairs", fail)
    with pytest.raises(RuntimeError, match="disk full"):
        tick("18:19", db)
    conn = get_conn(db)
    try:
        assert conn.execute("SELECT count(*) FROM market_close").fetchone()[0] == 0
    finally:
        conn.close()

    monkeypatch.setattr(upsert, "upsert_odds_pairs", real)
    report = tick("18:20", db)
    assert sorted(report.closed) == list(RACES)
    assert _pairs_at(db)[-1] == f"{DATE}T18:20:01"
