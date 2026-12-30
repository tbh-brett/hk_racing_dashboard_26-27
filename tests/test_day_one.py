"""One bet a day: his horses, the model's cut, a stake fixed before racing.

Under test, each because the easy version would quietly break the rule:

  * the day's one is the likeliest winner among the horses HE TOOK that the
    model has in its top three -- never a horse he did not take, never one below;
  * the list and the stake close with the day's first race: a take, a pass, a
    new score or a new stake after it changes nothing;
  * a horse can be taken with no price and no partners, and that is a banker
    taken, never a ticket struck;
  * a withdrawn horse passes the bet to the next one;
  * the record settles at the final place dividend, waits for one, and never
    counts a day from before it began.
"""
from __future__ import annotations

import datetime as dt
import warnings

import pytest

warnings.filterwarnings("ignore", category=DeprecationWarning)

from hkrd.jobs import day_one as job, decide_ticket
from hkrd.query import day_one, suggest, ticket_record
from hkrd.store.connect import get_conn, init_db, transaction

DAY = "2027-01-01"
NEXT = "2027-01-06"
# race -> [(number, name, the model's chance of winning)], ten runners each.
CARD = {n: [(h, f"R{n}H{h}", p) for h, p in enumerate(
    (0.30, 0.20, 0.14, 0.10, 0.08, 0.06, 0.05, 0.04, 0.02, 0.01), start=1)]
    for n in (1, 2, 3)}
CARD[2] = [(h, name, p) for (h, name, _), p in zip(
    CARD[2], (0.22, 0.40, 0.13, 0.07, 0.05, 0.04, 0.03, 0.03, 0.02, 0.01))]
PLACE = {h: o for h, o in enumerate((1.4, 1.8, 2.4, 3.0, 3.6, 4.5, 6.0, 8.0, 12.0, 20.0), 1)}


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "day.db"
    monkeypatch.setenv("HKRD_DB", str(path))
    conn = get_conn(path)
    init_db(conn)
    with transaction(conn):
        _card(conn, DAY)
        _card(conn, NEXT)
    yield conn
    conn.close()


def _card(conn, date):
    for n, runners in CARD.items():
        conn.execute("INSERT INTO races (race_date, race_no, venue, distance, off_time) "
                     "VALUES (?, ?, 'ST', 1200, ?)", (date, n, f"1{n + 1}:30"))
        for h, name, p in runners:
            conn.execute("INSERT INTO runners (race_date, race_no, horse_no, horse_name) "
                         "VALUES (?, ?, ?, ?)", (date, n, h, name))
            _score(conn, date, n, h, p)


def _score(conn, date, n, h, p):
    conn.execute("INSERT OR REPLACE INTO runner_gbm (race_date, race_no, horse_no, stage, p_win, "
                 "p_place, model_version, derive_version, inputs_key, scored_at, horse_name) "
                 "SELECT ?, ?, ?, 'latest', ?, ?, 'm', 'd', 'k', 'now', horse_name FROM runners "
                 "WHERE race_date = ? AND race_no = ? AND horse_no = ?",
                 (date, n, h, p, min(0.9, 2 * p), date, n, h))


def _take(n, h, date=DAY, **kw):
    return decide_ticket.decide(date, n, h, decision=kw.pop("decision", "accept"),
                                bet=kw.pop("bet", "place"), **kw)


def _shut(conn, n, date=DAY):
    conn.execute("INSERT INTO market_close VALUES (?, ?, ?, 'STOP_SELL')",
                 (date, n, f"{date}T1{n + 1}:31:00"))


def _run(conn, n, order, *, date=DAY, places=None):
    """A result, the last prices before it, and the place dividends per $10."""
    for h, o in PLACE.items():
        conn.execute("INSERT INTO odds_snapshots VALUES (?, ?, ?, ?, ?, ?)",
                     (date, n, h, f"{date}T1{n + 1}:29:00", 3 * o, o))
        conn.execute("UPDATE runners SET win_odds = ? WHERE race_date = ? AND race_no = ? "
                     "AND horse_no = ?", (3 * o, date, n, h))
    for place, h in enumerate(order, start=1):
        conn.execute("UPDATE runners SET place = ? WHERE race_date = ? AND race_no = ? "
                     "AND horse_no = ?", (place, date, n, h))
    for h, v in (places or {}).items():
        conn.execute("INSERT INTO dividends (race_date, race_no, pool, combination, "
                     "dividend_per_10) VALUES (?, ?, 'PLACE', ?, ?)", (date, n, str(h), v))


def _name(day):
    return day["one"] and day["one"]["horse_name"]


# ── which horse ──────────────────────────────────────────────────────────────

def test_the_one_is_the_likeliest_winner_he_took_in_the_models_top_three(db):
    assert day_one.today(DAY, conn=db)["one"] is None            # nothing taken, nothing bet
    _take(1, 1)                                                  # 30%, #1
    day = _take(3, 2)["day"]                                     # 20%, #2
    assert _name(day) == "R1H1" and [r["horse_name"] for r in day["next"]] == ["R3H2"]
    day = _take(2, 1)["day"]                                     # 22%, #2: between them
    assert [r["horse_name"] for r in day["next"]] == ["R2H1", "R3H2"]
    assert day["one"]["model_rank"] == 1 and day["taken"] == 3 and not day["closed"]


def test_a_horse_the_model_has_fourth_or_lower_is_taken_but_never_the_one(db):
    day = _take(1, 4)["day"]
    assert day["taken"] == 1 and day["one"] is None and day["next"] == []
    flags = {f["code"]: f for f in suggest.ticket(DAY, 1, 4, conn=db)["flags"]}
    assert flags["model_below_top"]["detail"] == "the model has it #4"
    assert "model_below_top" not in {f["code"] for f in suggest.ticket(DAY, 1, 3, conn=db)["flags"]}


def test_passing_it_or_filing_it_to_kelvin_takes_it_off(db):
    _take(1, 1)
    _take(3, 2)
    assert _name(_take(1, 1, decision="reject")["day"]) == "R3H2"
    assert _take(3, 2, account="kelvin")["day"]["one"] is None


def test_an_unscored_horse_is_not_guessed_at(db):
    db.execute("DELETE FROM runner_gbm WHERE race_date = ? AND race_no = 1", (DAY,))
    assert _take(1, 1)["day"]["one"] is None


def test_a_withdrawn_horse_passes_the_bet_to_the_next(db):
    _take(1, 1)
    _take(3, 2)
    db.execute("UPDATE runners SET place_code = 'WV' WHERE race_date = ? AND race_no = 1 "
               "AND horse_no = 1", (DAY,))
    day = day_one.today(DAY, conn=db)
    assert _name(day) == "R3H2" and day["next"][0]["withdrawn"]
    # a standby running under the number he took is another horse
    db.execute("UPDATE runners SET horse_name = 'STANDBY' WHERE race_date = ? AND race_no = 3 "
               "AND horse_no = 2", (DAY,))
    assert day_one.today(DAY, conn=db)["one"] is None


# ── taking a horse and nothing else ──────────────────────────────────────────

def test_a_place_bet_needs_no_price_and_no_partners(db):
    with pytest.raises(suggest.TicketError, match="no price has been captured"):
        _take(1, 1, bet="ticket")
    out = _take(1, 1, confidence="strong", reason="drawn to lead")
    assert out["decision"]["decision"] == "accepted" and out["decision"]["partners"] == []
    assert out["decision"]["unit_stake"] is None and out["decision"]["confidence"] == "strong"
    with pytest.raises(suggest.TicketError, match="no partners"):
        _take(1, 1, partners=[2, 3])
    with pytest.raises(suggest.TicketError, match="bet must be"):
        _take(1, 1, bet="quinella")


def test_the_desks_record_counts_the_banker_and_no_ticket(db):
    _take(1, 1)
    _shut(db, 1)
    _run(db, 1, (2, 1, 3, 4), places={2: 18.0, 1: 14.0, 3: 24.0})
    db.execute("INSERT INTO dividends (race_date, race_no, pool, combination, dividend_per_10) "
               "VALUES (?, 1, 'QIN', '1,2', 60.0)", (DAY,))
    rec = ticket_record.record(DAY, conn=db)
    got = next(r for r in rec["rows"] if r["banker"]["horse_no"] == 1)["decision"]
    assert got["partners"] == [] and "returned" not in got
    struck = next(t for t in rec["tickets"] if t["label"].startswith("TAKEN"))
    assert rec["counts"]["decided"] == 1 and struck["bets"] == 0


# ── when it closes ───────────────────────────────────────────────────────────

def test_nothing_after_the_first_race_moves_the_horse(db):
    _take(2, 1)
    _take(3, 2)
    _shut(db, 1)
    assert _name(_take(3, 1)["day"]) == "R2H1"                   # 30%, but too late
    day = _take(2, 1, decision="reject")["day"]                  # a change of mind, too late
    assert _name(day) == "R2H1" and day["closed"]
    _score(db, DAY, 3, 2, 0.9)                                   # and a new score
    assert _name(day_one.today(DAY, conn=db)) == "R2H1"


def test_the_stake_is_fixed_by_the_first_race_and_carries_to_the_next_day(db):
    assert day_one.today(DAY, conn=db)["stake"] == {
        "amount": day_one.STAKE, "source": "usual", "set_for": None}
    assert job.set_stake(DAY, 100)["stake"]["amount"] == 100.0
    assert job.set_stake(DAY, 150)["stake"] == {"amount": 150.0, "source": "today",
                                               "set_for": DAY}
    _shut(db, 1)
    with pytest.raises(job.DayClosed, match=r"stands at \$150"):
        job.set_stake(DAY, 5000)
    assert day_one.today(DAY, conn=db)["stake"]["amount"] == 150.0
    assert day_one.today(NEXT, conn=db)["stake"] == {"amount": 150.0, "source": "last",
                                                    "set_for": DAY}


def test_setting_the_stake_reads_the_model_again(db):
    _take(1, 1)
    _take(3, 2)
    _score(db, DAY, 3, 2, 0.35)
    _score(db, DAY, 3, 1, 0.10)
    assert _name(day_one.today(DAY, conn=db)) == "R1H1"          # as he saw them
    assert _name(job.set_stake(DAY, 120)) == "R3H2"


@pytest.mark.parametrize("stake", [0, -20, float("nan"), float("inf"), "lots"])
def test_a_stake_that_is_not_money_is_refused(db, stake):
    with pytest.raises(ValueError):
        job.set_stake(DAY, stake)
    assert db.execute("SELECT count(*) FROM day_stake").fetchone()[0] == 0


# ── the record ───────────────────────────────────────────────────────────────

def test_the_record_settles_at_the_place_dividend(db):
    assert day_one.score(conn=db)["one"] == {
        "days": 0, "waiting": 0, "placed": 0, "expected": None, "ae": None, "ae_lo": None,
        "ae_hi": None, "thin": True, "per_dollar": None}
    _take(2, 1, confidence="strong")
    _take(3, 2, confidence="fair")
    _take(1, 1, date=NEXT, confidence="strong")
    for n in (1, 2, 3):
        _shut(db, n)
        _shut(db, n, date=NEXT)
    assert day_one.score(conn=db)["one"]["waiting"] == 2         # listed, not run
    _run(db, 2, (4, 1, 2, 3))
    waiting = day_one.score(conn=db)["one"]
    assert (waiting["days"], waiting["waiting"]) == (0, 2)       # run, no dividends yet
    db.execute("INSERT INTO dividends (race_date, race_no, pool, combination, dividend_per_10) "
               "VALUES (?, 2, 'PLACE', '1', 19.0)", (DAY,))
    _run(db, 3, (5, 6, 7, 2), places={5: 36.0, 6: 45.0, 7: 60.0})
    _run(db, 1, (4, 5, 6, 1), date=NEXT, places={4: 30.0, 5: 36.0, 6: 45.0})
    got = day_one.score(conn=db)
    assert (got["one"]["days"], got["one"]["placed"], got["one"]["per_dollar"]) == (2, 1, 0.95)
    assert 1.0 < got["one"]["expected"] < 2.0 and got["one"]["thin"]
    sure = {s["confidence"]: (s["n"], s["placed"]) for s in got["sure"]}
    assert sure == {"strong": (2, 1), "fair": (1, 0), "weak": (0, 0)}
    one = day_one.today(DAY, conn=db)["one"]
    assert one["ran"] and one["paid"] == 1.9 and one["gone"]


def test_a_day_before_the_record_began_is_not_counted(db):
    early = (dt.date.fromisoformat(day_one.START) - dt.timedelta(days=3)).isoformat()
    with transaction(db):
        _card(db, early)
    _take(1, 1, date=early)
    _shut(db, 1, date=early)
    _run(db, 1, (1, 2, 3), date=early, places={1: 14.0, 2: 18.0, 3: 24.0})
    assert _name(day_one.today(early, conn=db)) == "R1H1"
    assert day_one.score(conn=db)["one"]["days"] == 0


# ── the routes ───────────────────────────────────────────────────────────────

@pytest.fixture()
def client(db):
    from fastapi.testclient import TestClient
    from hkrd.api.app import app
    return TestClient(app)


def test_the_card_carries_the_day_and_its_record(client):
    body = client.get(f"/api/tickets/{DAY}").json()
    assert body["day"]["first_off"] == "12:30" and body["day"]["one"] is None
    assert body["score"]["since"] == day_one.START and body["score"]["found"]["days"] == 24
    got = client.post(f"/api/tickets/{DAY}/1/1/decision", json={"decision": "accept",
                                                              "bet": "place"})
    assert got.status_code == 200 and got.json()["day"]["one"]["horse_name"] == "R1H1"


def test_the_stake_route_refuses_with_real_status_codes(client, db):
    url = f"/api/tickets/{DAY}/stake"
    assert client.post(url, json={"stake": 120}).json()["stake"]["amount"] == 120.0
    assert client.post(url, json={}).status_code == 422
    assert client.post(url, json={"stake": 0}).status_code == 422
    assert client.post("/api/tickets/2031-01-01/stake", json={"stake": 5}).status_code == 404
    _shut(db, 1)
    late = client.post(url, json={"stake": 5000})
    assert late.status_code == 409 and "stands at $120" in late.json()["detail"]
