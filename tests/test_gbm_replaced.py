"""A standby on a scored number: HKJC gives it the number of the horse it
replaces, and a score read by number alone is the old horse's under the new
one's name (22 Nov 2026 race 2: CURLING SWEET at S AND S GLORY's 18.7%)."""
from __future__ import annotations

import json

import numpy as np
from test_gbm import HORSES, _scores, _scoring_db

from hkrd.jobs import score_gbm
from hkrd.query import gbm as gbm_q
from hkrd.store import gbm as store
from hkrd.store import sim as sim_store
from hkrd.store.connect import get_conn, init_db, transaction

STANDBY = HORSES[12]          # raced in the archive, not on the card


def _replace(db, date: str, horse_no: int = 5) -> None:
    conn = get_conn(db)
    with transaction(conn):
        conn.execute("UPDATE runners SET horse_name = ? WHERE race_date = ? AND horse_no = ?",
                     (STANDBY, date, horse_no))
    conn.close()


def test_a_standby_on_a_scored_number_shows_no_chance_until_it_is_scored(tmp_path) -> None:
    db, date = _scoring_db(tmp_path / "s.db")
    score_gbm.score(date, db)
    _replace(db, date)
    conn = get_conn(db)
    try:
        # not the old horse's 1-in-12 under the new name, and no one else's
        # chance shared out against a field that is not the one running
        assert gbm_q.scores(date, conn=conn) == {}
        assert gbm_q.changed(date, 1, conn=conn) == [{"horse_no": 5, "horse_name": STANDBY}]
        note = gbm_q.race_notes(date, 1, conn=conn)["changed_note"]
        assert STANDBY in note and "at 5" in note
        # the simulation waits for it: no v2 chance for the new horse
        sim = {r["horse_no"]: r for r in sim_store.card(conn, date)["runners"]}
        assert sim[5]["p_win"] is None and sim[6]["p_win"] is not None
        # the record never pairs the old horse's chance with the new one's result
        assert 5 not in set(store.shown(conn, [date])["horse_no"])
    finally:
        conn.close()


def test_scored_again_the_standby_has_its_own_first_read(tmp_path) -> None:
    db, date = _scoring_db(tmp_path / "s.db")
    score_gbm.score(date, db)
    conn = get_conn(db)
    with transaction(conn):                      # the old horse's first read, marked
        conn.execute("UPDATE runner_gbm SET p_win = 0.5 WHERE race_date = ? AND horse_no = 5 "
                     "AND stage = 'card'", (date,))
    conn.close()
    card_before = _scores(db, date, "card").set_index("horse_no")
    _replace(db, date)
    got = score_gbm.score(date, db)              # its name is in the fingerprint
    assert got.scored and not got.errors
    latest = _scores(db, date).set_index("horse_no")
    card = _scores(db, date, "card").set_index("horse_no")
    assert latest.loc[5, "horse_name"] == card.loc[5, "horse_name"] == STANDBY
    # the old horse's first read is gone; the standby's is its first score
    assert card.loc[5, "p_win"] == latest.loc[5, "p_win"] != 0.5
    # everyone else keeps the first read made when the card landed
    keep = ["p_win", "scored_at", "horse_name"]
    assert card.drop(index=5)[keep].equals(card_before.drop(index=5)[keep])
    conn = get_conn(db)
    try:
        shown = gbm_q.scores(date, conn=conn)
    finally:
        conn.close()
    assert len(shown) == 12 and shown[(1, 5)]["horse_name"] == STANDBY
    assert shown[(1, 5)]["card_pct"] == shown[(1, 5)]["model_pct"]


def test_the_route_says_why_a_race_has_no_chances(tmp_path, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from hkrd.api.app import app
    db, date = _scoring_db(tmp_path / "s.db")
    score_gbm.score(date, db)
    _replace(db, date)
    monkeypatch.setenv("HKRD_DB", str(db))
    r = TestClient(app).get(f"/api/model/gbm/{date}/1")
    assert r.status_code == 404 and STANDBY in r.json()["detail"]


def test_the_migration_names_every_score_and_mends_first_reads_of_replaced_horses(
        tmp_path) -> None:
    """A database from before the column: every score takes the name of the
    runner at its number, and a first read three or more starts from the read
    at the off was another horse's. One a start away is the same horse with
    the archive repaired in between, and stays."""
    db, date = _scoring_db(tmp_path / "s.db")
    score_gbm.score(date, db)
    conn = get_conn(db)
    before = dict(conn.execute("SELECT horse_no, p_win FROM runner_gbm WHERE race_date = ? "
                               "AND stage = 'card'", (date,)).fetchall())

    def first_read(horse_no: int, starts: int, p_win: float) -> None:
        facts = json.loads(conn.execute(
            "SELECT facts_json FROM runner_gbm WHERE race_date = ? AND horse_no = ? "
            "AND stage = 'card'", (date, horse_no)).fetchone()[0])
        conn.execute("UPDATE runner_gbm SET facts_json = ?, p_win = ? WHERE race_date = ? "
                     "AND horse_no = ? AND stage = 'card'",
                     (json.dumps({**facts, "n_prior": facts["n_prior"] + starts}), p_win,
                      date, horse_no))
    with transaction(conn):
        first_read(5, 9, 0.5)          # a standby on the number since
        first_read(6, -3, 0.4)
        first_read(7, 1, 0.25)         # a start found by a repair since
        conn.execute("ALTER TABLE runner_gbm DROP COLUMN horse_name")
    init_db(conn)
    rows = conn.execute("SELECT horse_no, stage, horse_name, p_win FROM runner_gbm "
                        "WHERE race_date = ?", (date,)).fetchall()
    names = dict(conn.execute("SELECT horse_no, horse_name FROM runners WHERE race_date = ?",
                              (date,)).fetchall())
    conn.close()
    got = {(r["horse_no"], r["stage"]): r for r in rows}
    assert all(r["horse_name"] == names[r["horse_no"]] for r in rows)
    for n in (5, 6):
        assert got[(n, "card")]["p_win"] == got[(n, "latest")]["p_win"] not in (0.5, 0.4)
    assert got[(7, "card")]["p_win"] == 0.25
    others = [n for n, s in got if s == "card" and n not in (5, 6, 7)]
    assert len(others) == 9
    assert np.allclose([got[(n, "card")]["p_win"] for n in others], [before[n] for n in others])
