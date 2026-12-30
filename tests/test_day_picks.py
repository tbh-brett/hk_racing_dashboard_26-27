"""The horses waiting for a yes: the top of the Briefing and of the Desk.

Under test, each because getting it wrong would mislead at the moment of deciding:

  * the list is every noted horse the model has in its top three, the likeliest
    winner first, which is the order the bets are picked in;
  * a horse answered stays where it was, a withdrawn one leaves, and Kelvin's
    answer is never shown as the owner's;
  * a card the model has not rated says so, and is not an empty list;
  * the words shown are the owner's own, with where they came from, and never the
    system's in front of them;
  * a yes that cannot be a bet says why;
  * without the Bets password none of it leaves the server, while the Briefing
    itself still does.
"""
from __future__ import annotations

import pytest

from test_day_one import (DAY, _book, _names, _run, _run_note, _score, _take, _trial_note,
                          db)  # noqa: F401 -- `db` is the fixture

from hkrd.query import day_one, day_picks, desk_line, suggest


def _horses(conn):
    return [x["horse_name"] for x in day_picks.waiting(DAY, conn=conn)["horses"]]


def _line(conn, name):
    got = day_picks.waiting(DAY, conn=conn)
    return next(x for x in got["horses"] + got["others"] if x["horse_name"] == name)


def test_every_noted_horse_in_the_models_top_three_likeliest_first(db):
    assert _horses(db) == ["R2H2", "R1H1", "R3H1", "R2H1", "R1H2", "R3H2", "R1H3", "R3H3", "R2H3"]
    db.execute("DELETE FROM blackbook WHERE horse_name IN ('R2H2', 'R3H1')")
    _trial_note(db, "R3H1")                                      # a trial note alone is not the note
    got = day_picks.waiting(DAY, conn=db)
    assert [x["horse_name"] for x in got["horses"]][:2] == ["R1H1", "R2H1"]
    assert got["noted"] == 28 and got["rated_at"] == "now"


def test_the_two_highest_yeses_are_the_bets(db):
    """The page says so in a sentence, so the two orders must be one."""
    for name in ("R1H2", "R3H1", "R2H1"):
        _take(int(name[1]), int(name[3]))
    yes = [x["horse_name"] for x in day_picks.waiting(DAY, conn=db)["horses"] if x["decision"]]
    assert sorted(yes[:2]) == sorted(_names(day_one.today(DAY, conn=db)))


def test_an_answer_keeps_its_place_and_a_withdrawn_horse_leaves(db):
    before = _horses(db)
    _take(2, 2, decision="reject")
    _take(1, 1, confidence="strong", reason="drawn to lead")
    assert _horses(db) == before
    assert _line(db, "R2H2")["decision"]["decision"] == "rejected"
    said = _line(db, "R1H1")["decision"]
    assert (said["decision"], said["confidence"], said["reason"]) == ("accepted", "strong", "drawn to lead")
    db.execute("UPDATE runners SET place_code = 'WV' WHERE race_date = ? AND race_no = 1 AND "
               "horse_no = 1", (DAY,))
    assert _horses(db) == [x for x in before if x != "R1H1"]


def test_kelvins_answer_is_not_the_owners(db):
    _take(1, 1, account="kelvin")
    _take(1, 5, account="kelvin")
    assert _line(db, "R1H1")["decision"] is None
    assert day_picks.waiting(DAY, conn=db)["others"] == []


def test_a_card_the_model_has_not_rated_says_so(db):
    db.execute("DELETE FROM runner_gbm WHERE race_date = ?", (DAY,))
    got = day_picks.waiting(DAY, conn=db)
    assert got["rated_at"] is None and got["horses"] == [] and got["noted"] == 30


def test_a_yes_that_cannot_be_a_bet_says_why(db):
    db.execute("DELETE FROM blackbook WHERE horse_name = 'R3H1'")
    _take(1, 5)
    _take(3, 1)
    others = {x["horse_name"]: x["why_not"] for x in day_picks.waiting(DAY, conn=db)["others"]}
    assert others == {"R1H5": ["model_lower"], "R3H1": ["not_noted"]}
    db.execute("DELETE FROM runner_gbm WHERE race_date = ? AND race_no = 3", (DAY,))
    assert _line(db, "R3H1")["why_not"] == ["not_noted", "not_rated"]


# ── the words ────────────────────────────────────────────────────────────────

def test_a_note_says_whether_a_race_or_a_trial_prompted_it(db):
    db.execute("UPDATE blackbook SET source_date = '2026-10-11', source_race_no = 9 "
               "WHERE horse_name = 'R1H1'")
    db.execute("UPDATE blackbook SET source_date = '2026-10-13' WHERE horse_name IN ('R2H1', 'R2H2')")
    db.execute("INSERT INTO trials (trial_date, trial_no, venue, horse_name) "
               "VALUES ('2026-10-13', 1, 'ST', 'R2H1')")
    first = {n: _line(db, n)["notes"][0] for n in ("R1H1", "R2H1", "R2H2", "R1H2")}
    assert {n: (x["kind"], x["of"], x["date"], x["race_no"]) for n, x in first.items()} == {
        "R1H1": ("book", "race", "2026-10-11", 9), "R2H1": ("book", "trial", "2026-10-13", None),
        "R2H2": ("book", None, "2026-10-13", None),              # no trial of its own that day
        "R1H2": ("book", None, "2026-11-01", None)}              # and no source: the day it was booked
    assert first["R1H1"]["text"] == "checked in the straight"


def test_the_owners_words_come_before_the_systems(db):
    db.execute("DELETE FROM blackbook WHERE horse_name = 'R1H1'")
    _book(db, "R1H1", origin="system")
    _run_note(db, "R1H1")
    notes = _line(db, "R1H1")["notes"]
    assert [(n["kind"], n["mine"]) for n in notes] == [("run", True), ("book", False)]
    assert notes[0]["text"] == "never clear" and notes[0]["date"] == "2026-12-20"


def test_the_desks_row_and_the_lists_are_one_line(db):
    _take(1, 1, confidence="fair")
    card = suggest.meeting(DAY, conn=db)["races"][0]["candidates"]
    row = next(t["line"] for t in card if t["banker"]["horse_no"] == 1)
    assert row == _line(db, "R1H1") == suggest.ticket(DAY, 1, 1, conn=db)["line"]
    assert desk_line.__all__ == ["line", "trial_days"]


# ── the bets, with their prices ──────────────────────────────────────────────

def test_an_open_bet_carries_its_prices_and_its_partners_names(db):
    _take(1, 3)
    for h, w in ((1, 4.2), (2, 5.4), (3, 7.2), (4, 9.0)):
        db.execute("INSERT INTO odds_snapshots VALUES (?, 1, ?, ?, ?, ?)",
                   (DAY, h, f"{DAY}T09:00:00", w, w / 3))
    db.execute("INSERT INTO odds_pairs (race_date, race_no, pool, horse_a, horse_b, captured_at, "
               "odds) VALUES (?, 1, 'QPL', 1, 3, ?, 5.5)", (DAY, f"{DAY}T09:00:00"))
    parts = day_one.today(DAY, conn=db)["strikes"][0]["parts"]
    assert [(p["pool"], p["name"], p["odds"]) for p in parts] == [
        ("WIN", None, 7.2), ("PLACE", None, pytest.approx(2.4)), ("QPL", "R1H1", 5.5),
        ("QPL", "R1H2", None)]                                   # that pair has no price yet
    db.execute("UPDATE runners SET place_code = 'WV' WHERE race_date = ? AND race_no = 1 AND "
               "horse_no = 1", (DAY,))
    parts = day_one.today(DAY, conn=db)["strikes"][0]["parts"]
    assert [p["name"] for p in parts[2:]] == ["R1H2", "R1H4"]    # a withdrawn horse is no partner
    _run(db, 1, (3, 2, 4))
    assert {p["odds"] for p in day_one.today(DAY, conn=db)["strikes"][0]["parts"]} == {None}


# ── the routes ───────────────────────────────────────────────────────────────

def test_a_decision_answers_with_the_line_as_it_now_stands(db):
    from fastapi.testclient import TestClient
    from hkrd.api.app import app
    client = TestClient(app)
    got = client.post(f"/api/tickets/{DAY}/1/1/decision", json={"decision": "accept", "bet": "place",
                                                               "confidence": "strong"}).json()
    assert got["ticket"]["line"]["decision"]["confidence"] == "strong"
    body = client.get(f"/api/tickets/{DAY}/day").json()
    assert body["picks"]["horses"][1] == got["ticket"]["line"]
    assert client.get(f"/api/tickets/{DAY}").json()["picks"] == body["picks"]


def test_the_picks_need_the_bets_password_and_the_briefing_does_not(db, monkeypatch):
    from fastapi.testclient import TestClient
    from hkrd.api import auth
    from hkrd.api.app import app
    monkeypatch.setattr(auth, "_open", False)
    monkeypatch.setattr(auth, "_password", "the-site-one")
    monkeypatch.setattr(auth, "_bets_password", "the-bets-one")
    client = TestClient(app, base_url="https://testserver")
    client.cookies.set(auth.COOKIE, auth._sign(4102444800, "the-site-one"))
    assert client.get("/pages/briefing.html").status_code == 200
    locked = client.get(f"/api/tickets/{DAY}/day")
    assert locked.status_code == 401 and "R1H1" not in locked.text
