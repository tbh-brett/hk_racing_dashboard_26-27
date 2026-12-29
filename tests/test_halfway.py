"""The halfway check: the price and v2 averaged, before the late money.

What it must never do is mix the wrong price in: a price from the last minutes
given an early price's weight, a finished race's check rewritten by its final
price, an empty pool's 2.2, or a field with one runner unpriced shared out over
the rest. Each of those reads as an ordinary percentage on the page.
"""
from __future__ import annotations

import numpy as np
import pytest

from hkrd.derive.probability import devig, market_place_probability, place_from_win
from hkrd.jobs import fit_halfway
from hkrd.model import halfway as rule
from hkrd.query import gbm, halfway, market, raceday
from hkrd.store import upsert
from hkrd.store.connect import get_conn, init_db, transaction

DAY, PAST = "2026-12-29", "2026-11-01"
NAMES = ["ALPHA", "BRAVO", "CHARLIE", "DELTA", "ECHO", "FOXTROT", "GOLF", "HOTEL"]
V2 = [.30, .20, .15, .10, .10, .06, .05, .04]
PRICES = [9.9, 3.0, 4.0, 8.0, 12.0, 20.0, 25.0, 40.0]


@pytest.fixture()
def db(tmp_path):
    conn = get_conn(tmp_path / "h.db")
    init_db(conn)
    with transaction(conn):
        upsert.upsert_races(conn, [
            {"race_date": DAY, "race_no": 1, "venue": "ST", "surface": "Turf", "going": "G",
             "distance": 1400, "race_class": "4", "off_time": "20:00"},
            {"race_date": PAST, "race_no": 1, "venue": "ST", "surface": "AWT", "going": "G",
             "distance": 1200, "race_class": "4", "off_time": "13:00"}])
        upsert.upsert_runners(conn, [
            {"race_date": DAY, "race_no": 1, "horse_no": i + 1, "horse_name": n}
            for i, n in enumerate(NAMES)] + [
            # ALPHA's only win is on the all-weather; v2 has it far above the price.
            {"race_date": PAST, "race_no": 1, "horse_no": 1, "horse_name": "ALPHA",
             "place": "1", "win_odds": 5.0}])
        for i, (n, p) in enumerate(zip(NAMES, V2)):
            conn.execute(
                "INSERT INTO runner_gbm (race_date, race_no, horse_no, horse_name, stage, p_win, "
                "p_place, model_version, derive_version, inputs_key, scored_at) "
                "VALUES (?, 1, ?, ?, 'latest', ?, ?, 'gbm-t', 'd', 'k', '2026-12-28T05:00:00')",
                (DAY, i + 1, n, p, min(3 * p, .9)))
    yield conn
    conn.close()


def _price(conn, at: str, odds=PRICES, pool: float | None = 500_000, place=True) -> None:
    with transaction(conn):
        upsert.upsert_odds_snapshots(conn, [
            {"race_date": DAY, "race_no": 1, "horse_no": i + 1, "captured_at": at,
             "win_odds": o, "place_odds": (1 + o / 4 if place and o else None)}
            for i, o in enumerate(odds)])
        if pool is not None:                    # stored by a second request, seconds later
            upsert.upsert_pool_turnover(conn, [
                {"race_date": DAY, "race_no": 1, "pool": "WIN", "captured_at": at[:17] + "09",
                 "turnover": pool}])


def _check(conn):
    return halfway.for_race(DAY, 1, scores=gbm.scores(DAY, conn=conn), conn=conn)


# ── the arithmetic ──────────────────────────────────────────────────────────

def test_halfway_is_the_average_and_still_adds_to_one() -> None:
    price, v2 = devig(PRICES), np.array(V2)
    half = rule.mix(price, v2, "early")
    assert half == pytest.approx((price + v2) / 2)
    assert half.sum() == pytest.approx(1)
    late = rule.mix(price, v2, "late")
    assert late == pytest.approx((2 * price + v2) / 3)


def test_the_likely_price_moves_towards_v2_and_keeps_the_board_s_book() -> None:
    price, v2 = devig(PRICES), np.array(V2)
    book = sum(1 / o for o in PRICES)
    likely = rule.likely_price(price, v2, book, "early")
    assert (1 / likely).sum() == pytest.approx(book)
    assert likely[0] < PRICES[0]                # v2 has it at 30%, the price at 8%
    # The late money spreads a book out, so a favourite v2 is cooler on can hold
    # its price; it still finishes longer than if v2 had agreed with it.
    agreed = rule.likely_price(price, price, book, "early")
    assert agreed[1] < likely[1] and agreed[1] < PRICES[1] and agreed[7] > PRICES[7]
    # Less money is still to come late, so the same gap closes by less.
    assert likely[0] < rule.likely_price(price, v2, book, "late")[0] < PRICES[0]


@pytest.mark.parametrize("stage", ["early", "late"])
def test_every_range_holds_the_price_it_is_drawn_round(stage) -> None:
    for likely in (1.0, 3.2, 5.0, 9.9, 10.0, 34.0, 250.0):
        low, high = rule.usual_range(likely, stage)
        assert 1.0 <= low <= likely < high


def test_the_published_scores_say_what_the_page_says() -> None:
    """The page claims the mix beat both, for wins and places, at every moment."""
    for price, v2, half, pool, won, v2_place, half_place in rule.SCORES.values():
        assert half < min(price, v2) and half_place < min(pool, won, v2_place)
    for stage in rule.V2_SHARE:
        assert rule.MEASURED["miss_pct"][stage] < rule.MEASURED["board_miss_pct"][stage]


# ── which price is read ─────────────────────────────────────────────────────

def test_before_the_late_money_it_is_half_and_half(db) -> None:
    _price(db, f"{DAY}T08:00:01")
    c = _check(db)
    assert (c["stage"], c["v2_share_pct"], c["pool"]) == ("early", 50, 500_000)
    want = 100 * (devig(PRICES) + np.array(V2)) / 2
    assert [c["runners"][i + 1]["win_pct"] for i in range(8)] == pytest.approx(want, abs=.06)
    pool = market_place_probability([1 + o / 4 for o in PRICES], places=3)
    won = place_from_win(devig(PRICES), places=3)
    r = c["runners"][2]
    assert r["price_place_pct"] == pytest.approx(100 * (pool[1] + won[1]) / 2, abs=.06)
    assert r["place_pct"] == pytest.approx((r["price_place_pct"] + 60) / 2, abs=.11)


@pytest.mark.parametrize(("at", "stage", "share"), [
    ("19:49:00", "early", 50), ("19:50:00", "late", 33), ("19:59:30", "late", 33)])
def test_the_last_ten_minutes_lean_to_the_price(db, at, stage, share) -> None:
    _price(db, f"{DAY}T{at}")
    c = _check(db)
    assert (c["stage"], c["v2_share_pct"]) == (stage, share)


def test_the_last_ten_minutes_are_the_card_s_own() -> None:
    assert market.LATE_MINUTES == 10            # what `late` was measured inside


@pytest.mark.parametrize("ended", ["past the off", "shut", "result in"])
def test_after_the_off_it_keeps_what_it_said_before_the_late_money(db, ended) -> None:
    _price(db, f"{DAY}T19:30:00")
    before = _check(db)["runners"]
    late = [4.0, *PRICES[1:]]
    _price(db, f"{DAY}T19:56:00", late)
    assert _check(db)["runners"][1]["price"] == 4.0
    if ended == "past the off":
        _price(db, f"{DAY}T20:01:00", late)
    with transaction(db):
        if ended == "shut":
            upsert.upsert_market_close(db, [{"race_date": DAY, "race_no": 1,
                                             "closed_at": f"{DAY}T19:58:00"}])
        if ended == "result in":
            db.execute("UPDATE runners SET win_odds = 4.0 WHERE race_date = ?", (DAY,))
    c = _check(db)
    assert (c["stage"], c["captured_at"]) == ("done", f"{DAY}T19:30:00")
    assert c["runners"] == before


# ── when there is nothing to say ────────────────────────────────────────────

def test_no_price_says_how_to_get_one(db) -> None:
    c = _check(db)
    assert c["runners"] == {} and "click ODDS" in c["note"]


def test_an_almost_empty_pool_is_refused(db) -> None:
    _price(db, "2026-12-28T12:30:00", pool=9_000)
    c = _check(db)
    assert c["runners"] == {} and "$9,000" in c["note"]


def test_the_evening_before_works_and_says_the_pool_is_thin(db) -> None:
    _price(db, "2026-12-28T21:04:00", pool=109_873)
    c = _check(db)
    assert c["stage"] == "early" and c["thin"] and len(c["runners"]) == 8
    _price(db, "2026-12-28T22:04:00", pool=262_000)
    assert not _check(db)["thin"]


def test_an_unknown_pool_is_trusted_on_the_day_and_not_before_it(db) -> None:
    _price(db, "2026-12-28T13:00:00", pool=None)
    assert _check(db)["runners"] == {}
    _price(db, f"{DAY}T08:00:00", pool=None)
    assert len(_check(db)["runners"]) == 8


@pytest.mark.parametrize("missing", [None, 999.0])
def test_one_unpriced_runner_refuses_the_race_and_is_named(db, missing) -> None:
    _price(db, f"{DAY}T08:00:00", [*PRICES[:4], missing, *PRICES[5:]])
    c = _check(db)
    assert c["runners"] == {} and c["note"] == "ECHO has no win price yet."


def test_a_scratched_horse_holds_no_chance_in_either_half(db) -> None:
    _price(db, f"{DAY}T08:00:00")
    with transaction(db):
        db.execute("UPDATE runners SET place_code = 'WV-A' WHERE race_date = ? AND horse_no = 2",
                   (DAY,))
    got = _check(db)["runners"]
    assert 2 not in got and len(got) == 7
    for k in ("win_pct", "price_pct", "v2_pct"):
        assert sum(r[k] for r in got.values()) == pytest.approx(100, abs=.4)


def test_without_a_place_pool_the_place_is_read_from_the_win_price_and_says_so(db) -> None:
    _price(db, f"{DAY}T08:00:00", place=False)
    r = _check(db)["runners"][2]
    won = 100 * place_from_win(devig(PRICES), places=3)[1]
    assert r["pool_place_pct"] is None and r["price_place_pct"] == pytest.approx(won, abs=.06)
    assert r["place_pct"] == pytest.approx((won + 60) / 2, abs=.11)
    assert "No place prices yet" in r["place_note"]


# Happy Valley race 5 on 29 Dec 2026, win prices as they stood, and the place
# prices at 08:00 and at 09:00, when COUNTRY PRIDE (2) went from 1.4 to 1.0.
R5_WIN = [9.2, 4.1, 10, 40, 6.6, 10, 16, 5.4, 45, 37, 9.6, 14]
R5_MODEL = [17.2, 19.9, 4.6, 1.6, 10.5, 4.6, 3.0, 12.6, 1.0, 0.4, 21.7, 3.0]
R5_PLACE = {"08:00": [2.9, 1.4, 2.8, 9.7, 3.4, 3.1, 3.9, 2.1, 6.8, 7.7, 3.5, 4.5],
            "09:00": [3.6, 1.0, 3.5, 12, 4.4, 3.8, 4.7, 2.7, 8.9, 10, 4.5, 5.8]}


def test_one_big_place_bet_no_longer_carries_the_place_figure_with_it() -> None:
    field = [{"horse_no": i + 1, "horse_name": f"H{i + 1}", "model_pct": m,
              "place_pct": min(2.64 * m, 90.0)} for i, m in enumerate(R5_MODEL)]
    was, now = ({n: r for n, r in halfway.reading(
        [{"horse_no": i + 1, "win_odds": w, "place_odds": p}
         for i, (w, p) in enumerate(zip(R5_WIN, R5_PLACE[at]))], field, "early").items()}
        for at in ("08:00", "09:00"))
    jump = now[2]["pool_place_pct"] - was[2]["pool_place_pct"]
    assert jump > 20                             # what the place pool did in an hour
    assert now[2]["place_pct"] - was[2]["place_pct"] == pytest.approx(jump / 4, abs=.2)
    assert now[2]["win_place_pct"] == was[2]["win_place_pct"]
    assert was[2]["place_note"] is None
    assert f"{now[2]['pool_place_pct']:.0f}%" in now[2]["place_note"]
    # SPARKLING FELLOW (5) is named too: long for a place against its win price
    # already, and the same bet took a share of the pool from every other horse.
    assert {n for n, r in now.items() if r["place_note"]} == {2, 5}
    # The win half never read the place pool, and still does not.
    assert [r["win_pct"] for r in now.values()] == [r["win_pct"] for r in was.values()]


@pytest.mark.parametrize(("runners", "places"), [(12, 3), (7, 3), (6, 2)])
def test_the_place_half_adds_to_the_places_paid(runners, places) -> None:
    odds = [2.5, 4.0, 6.0, 9.0, 12, 15, 20, 25, 30, 40, 50, 60][:runners]
    v2 = 100 * devig(odds[::-1])
    field = [{"horse_no": i + 1, "horse_name": f"H{i + 1}", "model_pct": float(v2[i]),
              "place_pct": 100 * places / runners} for i in range(runners)]
    got = halfway.reading([{"horse_no": i + 1, "win_odds": o, "place_odds": 1 + o / 5}
                           for i, o in enumerate(odds)], field, "early")
    for k in ("win_place_pct", "price_place_pct", "place_pct"):
        assert sum(r[k] for r in got.values()) == pytest.approx(100 * places, abs=1.0)


def test_no_score_is_said(db) -> None:
    _price(db, f"{DAY}T08:00:00")
    c = halfway.for_race(DAY, 1, scores={}, conn=db)
    assert c["runners"] == {} and "not scored" in c["note"]


def test_an_all_weather_winner_is_marked_on_turf_only(db) -> None:
    _price(db, f"{DAY}T08:00:00")
    got = _check(db)["runners"]
    assert "all-weather" in got[1]["note"] and all(got[n]["note"] is None for n in range(2, 9))
    with transaction(db):
        db.execute("UPDATE races SET surface = 'AWT' WHERE race_date = ?", (DAY,))
    assert _check(db)["runners"][1]["note"] is None


# ── on the card ─────────────────────────────────────────────────────────────

def test_the_card_carries_it_beside_the_two_numbers_it_averages(db) -> None:
    _price(db, f"{DAY}T08:00:00")
    card = raceday.build_card(DAY, 1, conn=db)
    assert card["halfway"]["stage"] == "early" and "runners" not in card["halfway"]
    for r in card["runners"]:
        assert r["halfway"]["win_pct"] == pytest.approx(
            (r["model"]["model_pct"] + r["win_pct"]) / 2, abs=.11)


def test_a_card_with_no_market_still_builds(db) -> None:
    card = raceday.build_card(DAY, 1, conn=db)
    assert card["halfway"]["note"] and all(r["halfway"] is None for r in card["runners"])


# ── measuring it again ──────────────────────────────────────────────────────

def test_the_job_reads_what_the_page_reads_at_every_moment(db, capsys) -> None:
    clocks = ["08:00:00", "12:00:00", "16:00:00", "18:00:00", "19:00:00", "19:30:00",
              "19:50:00", "19:57:00"]
    for at in clocks:
        _price(db, f"{DAY}T{at}")
    with transaction(db):
        upsert.upsert_market_close(db, [{"race_date": DAY, "race_no": 1,
                                         "closed_at": f"{DAY}T20:02:00"}])
        for i, final in enumerate(PRICES):
            db.execute("UPDATE runners SET place = ?, win_odds = ? WHERE race_date = ? AND "
                       "horse_no = ?", (i + 1, final, DAY, i + 1))
    d = fit_halfway.readings(db, DAY)
    assert len(d) == 8 * 8 and list(d.minutes.unique()) == [720, 480, 240, 120, 60, 30, 10, 3]
    page = _check(db)["runners"][1]              # the last price before the late money
    row = d[(d.minutes == 30) & (d.horse_no == 1)].iloc[0]
    assert (row.win_pct, row.likely) == (page["win_pct"], page["likely"])
    got = fit_halfway.measure(d)
    assert got["races"] == 1 and set(got["scores"]) == set(rule.SCORES)
    # A race short of one moment is left out whole, so every row is the same races.
    with transaction(db):
        db.execute("DELETE FROM odds_snapshots WHERE captured_at < ?", (f"{DAY}T09:00",))
    assert fit_halfway.readings(db, DAY).empty
