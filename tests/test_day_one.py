"""The day's strikes: three yeses, a split fixed before racing, a roll that starts off.

Under test, each because the easy version would quietly break the rule:

  * the strikes are the likeliest winners among the horses the owner TOOK that
    are noted (the owner's book, or a run note) and that the model has in its top
    three, one to a race, as many as are played;
  * a trial note alone is not that, and never hides it either: the tier of a horse
    with both reads NOTE;
  * the list, the stake, the number and the roll close with the day's first
    race: a take, a pass, a new score or a new stake after it changes nothing;
  * the roll is off until it is turned on; then a winner puts part of its PROFIT on
    the next strike that day, by how sure the owner was before racing; a loser
    rolls nothing, and a new day starts at the stake;
  * a roll waiting for a dividend says so and never guesses;
  * every stake is in HKJC's $10 units, and settles at the final dividends;
  * a horse can be taken with no price and no partners, and that is a banker
    taken, never a ticket struck.
"""
from __future__ import annotations

import datetime as dt
import os
import warnings
from pathlib import Path

import pytest

warnings.filterwarnings("ignore", category=DeprecationWarning)

from hkrd.jobs import day_one as job, decide_ticket, fetch_run_races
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
        for name in {name for runners in CARD.values() for _, name, _ in runners}:
            _book(conn, name)                                    # every horse is noted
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


def _book(conn, name, origin="owner", adopted=None):
    conn.execute("INSERT INTO blackbook (id, horse_name, added_date, status, reasoning, origin, "
                 "adopted_date) VALUES (?, ?, '2026-11-01', 'active', 'checked in the straight', "
                 "?, ?)", (f"bb_{name}", name, origin, adopted))


def _trial_note(conn, name):
    conn.execute("INSERT INTO trial_notes (horse_name, trial_date, trial_no, note, written_at) "
                 "VALUES (?, '2026-12-20', 1, 'moved well', '2026-12-20T08:00:00+00:00')", (name,))


def _run_note(conn, name, written="2026-12-21T08:00:00+00:00"):
    """A note on its last start, which was on 20 Dec."""
    conn.execute("INSERT OR IGNORE INTO races (race_date, race_no, venue, distance, off_time) "
                 "VALUES ('2026-12-20', 1, 'ST', 1200, '12:30')")
    conn.execute("INSERT INTO runners (race_date, race_no, horse_no, horse_name, place) "
                 "VALUES ('2026-12-20', 1, 1, ?, 5)", (name,))
    conn.execute("INSERT INTO run_notes VALUES (?, '2026-12-20', 1, 'never clear', ?)",
                 (name, written))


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
    _pay(conn, n, date=date, PLACE=places)


def _pay(conn, n, *, date=DAY, **pools):
    for pool, book in pools.items():
        for combo, v in (book or {}).items():
            combo = ",".join(map(str, combo)) if isinstance(combo, tuple) else str(combo)
            conn.execute("INSERT INTO dividends (race_date, race_no, pool, combination, "
                         "dividend_per_10) VALUES (?, ?, ?, ?, ?)", (date, n, pool, combo, v))


def _names(day):
    return [s["horse_name"] for s in day["strikes"]]


def _put(strike):
    return [(p["pool"], p["beside"], p["amount"]) for p in strike["parts"]]


# ── which horses ─────────────────────────────────────────────────────────────

def test_the_strikes_are_the_likeliest_winners_he_took_in_the_models_top_three(db):
    assert day_one.today(DAY, conn=db)["strikes"] == []          # nothing taken, nothing struck
    _take(3, 2)                                                  # 20%, #2
    _take(1, 1)                                                  # 30%, #1
    day = _take(2, 1)["day"]                                     # 22%, #2
    assert _names(day) == ["R1H1", "R2H1"]                       # the two likeliest, as they run
    assert [r["horse_name"] for r in day["next"]] == ["R3H2"]
    assert day["taken"] == 3 and not day["closed"]
    assert _names(job.set_plan(DAY, strikes=3)) == ["R1H1", "R2H1", "R3H2"]
    assert _names(job.set_plan(DAY, strikes=1)) == ["R1H1"]


def test_there_is_never_more_than_one_strike_in_a_race(db):
    _take(1, 1)
    day = _take(1, 2)["day"]
    assert _names(day) == ["R1H1"] and [r["horse_name"] for r in day["next"]] == ["R1H2"]


def test_a_horse_the_model_has_fourth_or_lower_is_taken_but_never_struck(db):
    day = _take(1, 4)["day"]
    assert day["taken"] == 1 and day["strikes"] == [] and day["next"] == []
    flags = {f["code"]: f for f in suggest.ticket(DAY, 1, 4, conn=db)["flags"]}
    assert flags["model_below_top"]["detail"] == "the model has it #4"
    assert "steadier, not richer" in flags["model_below_top"]["basis"]
    assert "model_below_top" not in {f["code"] for f in suggest.ticket(DAY, 1, 3, conn=db)["flags"]}


@pytest.mark.parametrize("notes, struck, said", [
    ([], False, "no note of yours on it"),
    (["trial"], False, "only a trial note of yours on it"),
    (["system"], False, "only the system's entry on it"),
    (["system", "trial"], False, "only a trial note of yours on it"),
    (["book"], True, None),
    (["adopted"], True, None),                                   # the system's, kept by the owner
    (["run"], True, None),
    (["system", "run"], True, None),                             # whoever booked it
    (["book", "trial"], True, None)])                            # reads NOTE, and still counts
def test_a_strike_needs_the_owners_note_and_a_trial_note_is_not_one(db, notes, struck, said):
    db.execute("DELETE FROM blackbook WHERE horse_name = 'R1H1'")
    for kind in notes:
        {"trial": _trial_note, "run": _run_note, "book": _book,
         "system": lambda c, n: _book(c, n, origin="system"),
         "adopted": lambda c, n: _book(c, n, origin="system", adopted="2026-12-01"),
         }[kind](db, "R1H1")
    day = _take(1, 1)["day"]
    assert day["taken"] == 1 and _names(day) == (["R1H1"] if struck else [])
    t = suggest.ticket(DAY, 1, 1, conn=db)
    flags = {f["code"]: f["detail"] for f in t["flags"]}
    assert flags.get("not_noted") == said
    assert bool(t["evidence"] and t["evidence"]["noted"]) is struck


def test_a_run_note_written_after_the_off_is_not_one(db):
    db.execute("DELETE FROM blackbook WHERE horse_name = 'R1H1'")
    _run_note(db, "R1H1", written=f"{DAY}T04:31:00+00:00")       # 12:31, a minute after it went
    assert _take(1, 1)["day"]["strikes"] == []


def test_passing_it_or_filing_it_to_kelvin_takes_it_off(db):
    _take(1, 1)
    _take(3, 2)
    assert _names(_take(1, 1, decision="reject")["day"]) == ["R3H2"]
    assert _take(3, 2, account="kelvin")["day"]["strikes"] == []


def test_an_unscored_horse_is_not_guessed_at(db):
    db.execute("DELETE FROM runner_gbm WHERE race_date = ? AND race_no = 1", (DAY,))
    assert _take(1, 1)["day"]["strikes"] == []


def test_a_withdrawn_horse_passes_its_strike_to_the_next(db):
    job.set_plan(DAY, strikes=1)
    _take(1, 1)
    _take(3, 2)
    db.execute("UPDATE runners SET place_code = 'WV' WHERE race_date = ? AND race_no = 1 "
               "AND horse_no = 1", (DAY,))
    day = day_one.today(DAY, conn=db)
    assert _names(day) == ["R3H2"] and day["next"][0]["withdrawn"]
    # a standby running under the number he took is another horse
    db.execute("UPDATE runners SET horse_name = 'STANDBY' WHERE race_date = ? AND race_no = 3 "
               "AND horse_no = 2", (DAY,))
    assert day_one.today(DAY, conn=db)["strikes"] == []


# ── taking a horse and nothing else ──────────────────────────────────────────

def test_a_strike_needs_no_price_and_no_partners(db):
    with pytest.raises(suggest.TicketError, match="no price has been captured"):
        _take(1, 1, bet="ticket")
    out = _take(1, 1, confidence="strong", reason="drawn to lead")
    assert out["decision"]["decision"] == "accepted" and out["decision"]["partners"] == []
    assert out["decision"]["unit_stake"] is None and out["decision"]["confidence"] == "strong"
    assert _put(out["day"]["strikes"][0]) == [("WIN", None, 80.0), ("PLACE", None, 160.0),
                                              ("QPL", None, 40.0), ("QPL", None, 40.0)]
    with pytest.raises(suggest.TicketError, match="no partners"):
        _take(1, 1, partners=[2, 3])
    with pytest.raises(suggest.TicketError, match="bet must be"):
        _take(1, 1, bet="quinella")


def test_the_desks_record_counts_the_banker_and_no_ticket(db):
    _take(1, 1)
    _shut(db, 1)
    _run(db, 1, (2, 1, 3, 4), places={2: 18.0, 1: 14.0, 3: 24.0})
    _pay(db, 1, QIN={(1, 2): 60.0})
    rec = ticket_record.record(DAY, conn=db)
    got = next(r for r in rec["rows"] if r["banker"]["horse_no"] == 1)["decision"]
    assert got["partners"] == [] and "returned" not in got
    struck = next(t for t in rec["tickets"] if t["label"].startswith("TAKEN"))
    assert rec["counts"]["decided"] == 1 and struck["bets"] == 0


# ── what goes on each ────────────────────────────────────────────────────────

@pytest.mark.parametrize("total, win, place, pair", [
    (320, 80, 160, 40), (40, 10, 20, 10), (487, 120, 240, 60), (100, 30, 50, 10)])
def test_every_part_is_in_tens(total, win, place, pair):
    assert day_one.amounts(total) == {"WIN": win, "PLACE": place, "QPL": pair}


def test_a_field_too_small_for_a_quinella_place_gives_it_to_place(db):
    db.execute("UPDATE runners SET place_code = 'WV' WHERE race_date = ? AND race_no = 1 "
               "AND horse_no > 6", (DAY,))
    assert _put(_take(1, 1)["day"]["strikes"][0]) == [("WIN", None, 80.0), ("PLACE", None, 240.0)]


def test_the_quinella_place_is_with_the_two_shortest_priced_others(db):
    _take(1, 3)
    for h, o in PLACE.items():
        db.execute("INSERT INTO odds_snapshots VALUES (?, 1, ?, ?, ?, ?)",
                   (DAY, h, f"{DAY}T09:00:00", 3 * o, o))
    assert [p["beside"] for p in day_one.today(DAY, conn=db)["strikes"][0]["parts"]] == [
        None, None, 1, 2]
    assert [b["horse_no"] for b in suggest.ticket(DAY, 1, 1, conn=db)["beside"]] == [2, 3]


# ── the roll ─────────────────────────────────────────────────────────────────

@pytest.fixture()
def rolling(db):
    job.set_plan(DAY, roll=True)


def _won(db, n=1, **kw):
    """Race n won by its #1: $80 at 4.2, $160 at 1.4, $40 on the pair with #2 at 3."""
    _shut(db, n, **kw)
    _run(db, n, (1, 2, 4, 3), places={1: 14.0, 2: 18.0, 4: 30.0}, **kw)
    _pay(db, n, WIN={1: 42.0}, QPL={(1, 2): 30.0, (1, 4): 55.0, (2, 4): 90.0}, **kw)


PROFIT = 80 * 4.2 + 160 * 1.4 + 40 * 3.0 - 320                   # 360


@pytest.mark.parametrize("sure, share", [("strong", 1 / 2), ("fair", 1 / 3), ("weak", 1 / 4),
                                         (None, 1 / 4)])
def test_a_winner_rolls_part_of_its_profit_by_how_sure_he_is_of_the_next(db, rolling, sure, share):
    _take(1, 1, confidence="weak")
    _take(3, 2, confidence=sure)
    _won(db)
    first, second = day_one.today(DAY, conn=db)["strikes"]
    assert (first["staked"], first["back"], first["profit"]) == (320.0, 680.0, PROFIT)
    assert second["roll"] == {"race_no": 1, "share": share, "profit": PROFIT}
    want = day_one.amounts(320 + share * PROFIT)
    assert second["staked"] == want["WIN"] + want["PLACE"] + 2 * want["QPL"] > 320


def test_a_loser_rolls_nothing_and_a_new_day_starts_again(db, rolling):
    _take(1, 2, confidence="strong")
    _take(3, 2, confidence="strong")
    _shut(db, 1)
    _run(db, 1, (4, 5, 6), places={4: 30.0, 5: 36.0, 6: 45.0})
    first, second = day_one.today(DAY, conn=db)["strikes"]
    assert first["back"] == 0.0 and first["profit"] == -320.0
    assert second["roll"] is None and second["staked"] == 320.0
    _won(db, 3)
    _take(1, 1, date=NEXT, confidence="strong")
    assert day_one.today(NEXT, conn=db)["strikes"][0]["staked"] == 320.0


def test_a_roll_waits_for_the_dividend_and_says_so(db, rolling):
    _take(1, 1, confidence="strong")
    _take(3, 2, confidence="strong")
    _shut(db, 1)
    _run(db, 1, (1, 2, 4))                                       # placings in, dividends not
    first, second = day_one.today(DAY, conn=db)["strikes"]
    assert first["ran"] and first["back"] is None
    assert second["roll"] == {"race_no": 1, "share": 1 / 2, "profit": None}
    assert second["staked"] == 320.0


def test_the_roll_starts_off(db):
    _take(1, 1)
    _take(3, 2, confidence="strong")
    _won(db)
    first, second = day_one.today(DAY, conn=db)["strikes"]
    assert first["profit"] == PROFIT and second["roll"] is None and second["staked"] == 320.0
    got = day_one.score(conn=db)["strikes"]
    assert got["flat"] == got["rolled"] == PROFIT


def test_the_roll_stays_as_it_was_left(db, rolling):
    assert day_one.today(NEXT, conn=db)["plan"]["roll"] is True
    job.set_plan(DAY, roll=False)
    assert day_one.today(NEXT, conn=db)["plan"]["roll"] is False


def test_there_is_no_cap_on_a_roll(db, rolling):
    _take(1, 1)
    _take(3, 2, confidence="strong")
    _shut(db, 1)
    _run(db, 1, (1, 2, 4), places={1: 90.0, 2: 18.0, 4: 30.0})
    _pay(db, 1, WIN={1: 990.0}, QPL={(1, 2): 300.0})
    first, second = day_one.today(DAY, conn=db)["strikes"]
    assert first["profit"] == 80 * 99 + 160 * 9 + 40 * 30 - 320
    assert second["staked"] == pytest.approx(320 + first["profit"] / 2, abs=20)


# ── when it closes ───────────────────────────────────────────────────────────

def test_nothing_after_the_first_race_moves_a_strike(db):
    _take(2, 1, confidence="weak")
    _take(3, 2)
    _shut(db, 1)
    assert _names(_take(3, 1)["day"]) == ["R2H1", "R3H2"]         # 30%, but too late
    day = _take(2, 1, confidence="strong")["day"]                # surer, too late
    assert day["strikes"][0]["confidence"] == "weak" and day["closed"]
    assert _names(_take(2, 1, decision="reject")["day"]) == ["R2H1", "R3H2"]
    _score(db, DAY, 3, 3, 0.9)                                   # and a new score
    assert _names(day_one.today(DAY, conn=db)) == ["R2H1", "R3H2"]


def test_how_it_is_played_is_fixed_by_the_first_race_and_carries_to_the_next_day(db):
    assert day_one.today(DAY, conn=db)["plan"] == {
        "stake": 320.0, "strikes": 2, "roll": False, "source": "usual", "set_for": None}
    job.set_plan(DAY, stake=160)
    assert job.set_plan(DAY, strikes=3)["plan"] == {                # the stake is kept
        "stake": 160.0, "strikes": 3, "roll": False, "source": "today", "set_for": DAY}
    _shut(db, 1)
    with pytest.raises(job.DayClosed, match=r"\$160 a strike stands"):
        job.set_plan(DAY, stake=5000)
    assert day_one.today(DAY, conn=db)["plan"]["stake"] == 160.0
    assert day_one.today(NEXT, conn=db)["plan"]["source"] == "last"
    assert day_one.today(NEXT, conn=db)["plan"]["strikes"] == 3


def test_setting_the_stake_reads_the_model_again(db):
    job.set_plan(DAY, strikes=1)
    _take(1, 1)
    _take(3, 2)
    _score(db, DAY, 3, 2, 0.35)
    _score(db, DAY, 3, 1, 0.10)
    assert _names(day_one.today(DAY, conn=db)) == ["R1H1"]        # as he saw them
    assert _names(job.set_plan(DAY, stake=320)) == ["R3H2"]


@pytest.mark.parametrize("bad", [{"stake": 0}, {"stake": 30}, {"stake": float("nan")},
                                 {"stake": float("inf")}, {"stake": "lots"}, {"strikes": 0},
                                 {"strikes": 4}, {}])
def test_a_plan_that_cannot_be_played_is_refused(db, bad):
    with pytest.raises(ValueError):
        job.set_plan(DAY, **bad)
    assert db.execute("SELECT count(*) FROM day_stake").fetchone()[0] == 0


def test_a_day_old_table_gains_its_columns(tmp_path):
    conn = get_conn(tmp_path / "old.db")
    conn.execute("CREATE TABLE day_stake (race_date TEXT PRIMARY KEY, stake REAL NOT NULL, "
                 "set_at TEXT NOT NULL)")
    conn.execute("INSERT INTO day_stake VALUES (?, 120, 'x')", (DAY,))
    init_db(conn)
    init_db(conn)
    assert tuple(conn.execute("SELECT stake, strikes, roll FROM day_stake").fetchone()) == (120, 2, 0)
    conn.close()


# ── the record ───────────────────────────────────────────────────────────────

def test_the_record_settles_flat_and_rolled_at_the_final_dividends(db, rolling):
    empty = day_one.score(conn=db)["strikes"]
    assert (empty["n"], empty["waiting"], empty["per_dollar"], empty["flat"]) == (0, 0, None, 0)
    _take(1, 1, confidence="strong")
    _take(3, 2, confidence="fair")
    _shut(db, 3)
    assert day_one.score(conn=db)["strikes"]["waiting"] == 2
    _won(db)
    _run(db, 3, (2, 5, 6), places={2: 18.0, 5: 36.0, 6: 45.0})
    _pay(db, 3, WIN={2: 54.0}, QPL={(2, 5): 70.0})
    got = day_one.score(conn=db)
    second = 80 * 5.4 + 160 * 1.8 - 320                          # #5 is not one of its two
    assert (got["strikes"]["n"], got["strikes"]["placed"]) == (2, 2)
    assert got["strikes"]["flat"] == PROFIT + second
    assert got["strikes"]["per_dollar"] == round((640 + PROFIT + second) / 640, 2)
    rolled = day_one.today(DAY, conn=db)["strikes"][1]["profit"]
    assert got["strikes"]["rolled"] == PROFIT + rolled and rolled > second
    assert 1.0 < got["strikes"]["expected"] < 2.0 and got["strikes"]["thin"]
    sure = {s["confidence"]: (s["n"], s["placed"]) for s in got["sure"]}
    assert sure == {"strong": (1, 1), "fair": (1, 1), "weak": (0, 0)}
    db.execute("UPDATE runners SET win_odds = NULL WHERE race_date = ? AND race_no = 3", (DAY,))
    got = day_one.score(conn=db)["strikes"]                      # nothing whole to measure against
    assert (got["n"], got["expected"], got["ae"]) == (2, None, None)


def test_a_day_before_the_record_began_is_not_counted(db):
    early = (dt.date.fromisoformat(day_one.START) - dt.timedelta(days=3)).isoformat()
    with transaction(db):
        _card(db, early)
    _take(1, 1, date=early)
    _won(db, date=early)
    assert _names(day_one.today(early, conn=db)) == ["R1H1"]
    assert day_one.score(conn=db)["strikes"]["n"] == 0


# ── the dividends, during the meeting ────────────────────────────────────────

def test_a_races_dividends_come_in_after_its_placings(db, monkeypatch):
    asked = []

    def page(date, venue, race_no, *, session=None, notes=None):
        asked.append(race_no)
        if len(asked) == 1:
            raise fetch_run_races.dividends_ingest.NoDividendTable("not out")
        return [{"pool": "PLACE", "combination": "1", "dividend_per_10": 14.0, "kind": None},
                {"pool": "QPL", "combination": "1,2", "dividend_per_10": 30.0, "kind": None},
                {"pool": "TCE", "combination": "1,2,4", "dividend_per_10": 900.0, "kind": None}]

    monkeypatch.setattr(fetch_run_races.dividends_ingest, "fetch_race", page)
    path = Path(os.environ["HKRD_DB"])
    _shut(db, 1)
    assert fetch_run_races.fetch_paid(DAY, path).paid == [] and asked == []   # no placings yet
    _run(db, 1, (1, 2, 4))
    first = fetch_run_races.fetch_paid(DAY, path)
    assert first.paid == [] and "not up yet" in first.render()
    assert fetch_run_races.fetch_paid(DAY, path).render() == "dividends R1"
    assert {r[0] for r in db.execute("SELECT pool FROM dividends")} == {"PLACE", "QPL"}
    assert fetch_run_races.fetch_paid(DAY, path).paid == [] and asked == [1, 1]   # and once only


# ── the routes ───────────────────────────────────────────────────────────────

@pytest.fixture()
def client(db):
    from fastapi.testclient import TestClient
    from hkrd.api.app import app
    return TestClient(app)


def test_the_card_carries_the_day_and_its_record(client):
    body = client.get(f"/api/tickets/{DAY}").json()
    assert body["day"]["first_off"] == "12:30" and body["day"]["strikes"] == []
    assert body["score"]["since"] == day_one.START and body["score"]["found"]["strikes"] == 57
    got = client.post(f"/api/tickets/{DAY}/1/1/decision", json={"decision": "accept",
                                                              "bet": "place"})
    assert got.status_code == 200 and _names(got.json()["day"]) == ["R1H1"]


def test_the_day_can_be_asked_for_alone_while_a_meeting_is_on(client, db):
    _take(1, 1)
    body = client.get(f"/api/tickets/{DAY}/day").json()
    assert set(body) == {"day", "score", "picks"} and _names(body["day"]) == ["R1H1"]
    assert client.get("/api/tickets/yesterday/day").status_code == 422


def test_the_stake_route_refuses_with_real_status_codes(client, db):
    url = f"/api/tickets/{DAY}/stake"
    assert client.post(url, json={"stake": 160, "roll": True}).json()["plan"]["roll"] is True
    assert client.post(url, json={}).status_code == 422
    assert client.post(url, json={"stake": 0}).status_code == 422
    assert client.post("/api/tickets/2031-01-01/stake", json={"stake": 50}).status_code == 404
    _shut(db, 1)
    late = client.post(url, json={"stake": 5000})
    assert late.status_code == 409 and "$160 a strike stands" in late.json()["detail"]


def test_a_strike_in_an_abandoned_race_is_money_back_and_no_test(db):
    """HKJC refunds every bet on the race alone. Read as a race still to come, the
    day would never have settled; read as a loss, the record would be wrong."""
    from hkrd.store import no_result
    _take(1, 1, confidence="strong")
    _take(2, 2)
    _shut(db, 1)
    _shut(db, 2)
    _run(db, 2, [2, 1, 3], places={2: 18.0, 1: 14.0, 3: 24.0})
    _pay(db, 2, WIN={2: 54.0}, QPL={(1, 2): 30.0, (2, 3): 40.0})
    with transaction(db):
        no_result.declare(db, DAY, 1, "abandoned")
    off, ran = day_one.today(DAY, conn=db)["strikes"]
    assert (off["refunded"], off["back"], off["profit"]) == ("abandoned", off["staked"], 0.0)
    assert all(p["back"] == p["amount"] for p in off["parts"])
    assert ran["refunded"] is None and ran["back"] > 0
    got = day_one.score(conn=db)["strikes"]
    assert (got["n"], got["waiting"], got["placed"]) == (1, 0, 1)
