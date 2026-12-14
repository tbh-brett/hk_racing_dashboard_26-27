"""Statement blocks the parser used to misfile, and what a corrected reading
does to a ledger that already holds the wrong one.

Every block below is copied from the owner's own statements (Sep-Oct 2026),
account details left out. Read by the earlier parser, ref 3914 was dropped
($200 that left the account and never reached the ledger), ref 3873 was
filed as OTHER in race 5 with twelve horses from three races, ref 3779 was
filed in the quinella pool it was not struck into, and every Forecast was
OTHER.
"""
from __future__ import annotations

import pytest

from hkrd.ingest import statement
from hkrd.jobs import import_statement
from hkrd.store.bet_edits import delete_bet
from hkrd.store.connect import get_conn, init_db, transaction

SEP = "*" * 40


def _stmt(*blocks: str) -> str:
    head = ("Account Records - Download version for reference only\n"
            "From 23/09/2026 To 04/10/2026\n"
            "Betting Account No.: 00000000\n"
            "Balance: $0.00\n")
    body = f"\n{SEP}\n".join(b.strip("\n") for b in blocks)
    return f"{head}{SEP}\n{body}\n{SEP}\n- End -\n"


NOTED_STAKE = """\
3914
04/10/2026 16:40
Sha Tin
Sunday
All Up
2X1
Quinella - Quinella Place
Win - Place

Race 9
10 ALL ROUND WINNER
Banker with
1 DRAGON AIR FORCE +
2 CORLEONE +
4 THRIVING BROTHERS +
5 NEZHA +
6 STORMI +
7 KEEFY +
8 BLOSSOMY +
9 KING DANCE +
11 TURIN MASCOT +
12 QUANTUM LEGEND

Race 10
10 INVINCIBLE STEED

$5(FIELD)

$200.00"""

TRIPLE_TRIO = """\
3873
04/10/2026 11:57
Sha Tin
Sunday
Triple Trio
Race 5
6 NIGHT PUROSANGUE +
8 FIREFOOT
Banker with
2 HAPPY UNIVERSE +
4 VIVACIOUS WIN +
7 CHILL KAKA +
12 BULL ATTITUDE

Race 6
2 GRAND PATCH +
8 HERO RISING
Banker with
3 POSITIVE SMILE +
6 MR COOL +
9 SHOTGUN +
14 VIEW ALL THINGS

Race 7
9 MIGHTY FIGHTER +
14 QUICK CONTRIBUTION
Banker with
2 CALIFORNIA WAVES +
3 LADY'S LOVE +
8 GOLDEN WIN +
12 POLAR PATCH

$2

$128.00"""

QUINELLA_PLACE = """\
3779
27/09/2026 13:44
Sha Tin
Sunday
Quinella - Place
Race 3
4 STORMY KNIGHT
Banker with
1 FOREVER FANCY +
2 DOUBLE BINGO +
5 LEAN MASTER +
11 DRACO

$10


$40.00"""

FORECAST_BOX = """\
3739
23/09/2026 20:05
Happy Valley
Wednesday
Forecast
Multiple
Race 4
4 BROWNNEEDSFURTHER +
6 CLOUD NINE

$10


$20.00
$221.00"""

FORECAST_BANKER = """\
3740
23/09/2026 20:05
Happy Valley
Wednesday
Forecast
Banker Multiple
Race 4
4 BROWNNEEDSFURTHER
Banker with
6 CLOUD NINE +
8 CHANCHENG SPARKLE +
9 INVICTUS +
11 PODIUM

$10


$80.00
$221.00"""


def _one(block: str) -> dict:
    recs, report = statement.parse_text(_stmt(block))
    assert not report.unparsed, report.unparsed
    assert len(recs) == 1, [r["bet_type"] for r in recs]
    return recs[0]


# ── reading the block ────────────────────────────────────────────────────────

def test_a_unit_stake_with_a_word_after_it_is_still_the_stake():
    rec = _one(NOTED_STAKE)
    assert rec["stake_hkd"] == 200.0
    # Read by its first leg's pool, as every all-up is.
    assert rec["bet_type"] == "ALLUP_QQP"
    assert [leg["race_number"] for leg in rec["legs"]] == [9, 10]
    assert rec["legs"][0]["banker"] == 10


def test_a_triple_trio_is_one_ticket_over_three_races():
    rec = _one(TRIPLE_TRIO)
    assert rec["bet_type"] == "TT" and rec["stake_hkd"] == 128.0
    assert [leg["race_number"] for leg in rec["legs"]] == [5, 6, 7]
    # Two horses above each "Banker with" line, so both are bankers.
    assert [leg["bankers"] for leg in rec["legs"]] == [[6, 8], [2, 8], [9, 14]]
    # An all-up's single `banker` is only ever ONE horse.
    assert all(leg["banker"] is None for leg in rec["legs"])
    assert rec["legs"][1]["selections"] == [3, 6, 9, 14]


def test_quinella_dash_place_is_the_place_pool_alone():
    rec = _one(QUINELLA_PLACE)
    assert rec["bet_type"] == "QPL_BANKER"
    assert rec["stake_hkd"] == 40.0 and rec["banker"] == 4


def test_a_forecast_box_and_a_forecast_banker_are_forecasts():
    box, banked = _one(FORECAST_BOX), _one(FORECAST_BANKER)
    assert (box["bet_type"], box["stake_hkd"]) == ("FCT_BOX", 20.0)
    assert (banked["bet_type"], banked["stake_hkd"]) == ("FCT_BM", 80.0)
    assert banked["banker"] == 4
    assert banked["selections"] == [6, 8, 9, 11]


# ── a ledger that holds the earlier reading ──────────────────────────────────

@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "s.db"
    conn = get_conn(path)
    init_db(conn)
    conn.close()
    return path


def _old_reading(conn, bet_id: str, ref: str, date: str, race_no: int,
                 bet_type: str, stake: float, horses: list[int]) -> None:
    """A bet as the earlier parser wrote it."""
    with transaction(conn):
        conn.execute(
            "INSERT INTO bets (bet_id, bookie_ref, account, race_date, "
            "race_no, bet_type, stake, returned, pnl, status, hit, "
            "settle_method, source) VALUES (?,?,'brett',?,?,?,?,0,?,"
            "'settled',0,'bookie_statement','statement')",
            (bet_id, ref, date, race_no, bet_type, stake, -stake))
        conn.executemany(
            "INSERT INTO bet_selections (bet_id, race_no, horse_no, leg_no, "
            "is_banker) VALUES (?,?,?,0,0)",
            [(bet_id, race_no, h) for h in horses])


def test_a_corrected_reading_keeps_the_bet_it_corrects(tmp_path, db):
    """The id comes from (reference, date, type). Re-typed, ref 3779 would
    have minted a second bet beside the first: one $40 debit counted twice."""
    conn = get_conn(db)
    _old_reading(conn, "old3779", "3779", "2026-09-27", 3, "QIN_BANKER",
                 40.0, [4, 1, 2, 5, 11])
    conn.close()

    src = tmp_path / "s.txt"
    src.write_text(_stmt(QUINELLA_PLACE), encoding="utf-8")
    report = import_statement.run(src, db=db)

    conn = get_conn(db)
    rows = conn.execute("SELECT bet_id, bet_type, stake FROM bets").fetchall()
    conn.close()
    assert report.new_bets == 0
    assert [tuple(r) for r in rows] == [("old3779", "QPL_BANKER", 40.0)]


def test_a_re_typed_ticket_takes_its_new_shape_not_a_merge(tmp_path, db):
    """Ref 3873 was written as one race holding twelve horses. Its selections
    are replaced by three legs, not added to."""
    conn = get_conn(db)
    _old_reading(conn, "old3873", "3873", "2026-10-04", 5, "OTHER", 128.0,
                 [2, 4, 7, 12, 8, 3, 6, 9, 14])
    conn.close()

    src = tmp_path / "s.txt"
    src.write_text(_stmt(TRIPLE_TRIO), encoding="utf-8")
    import_statement.run(src, db=db)

    conn = get_conn(db)
    bet = conn.execute("SELECT bet_type, race_no FROM bets "
                       "WHERE bet_id = 'old3873'").fetchone()
    sels = conn.execute("SELECT race_no, horse_no, leg_no, is_banker "
                        "FROM bet_selections WHERE bet_id = 'old3873' "
                        "ORDER BY leg_no, horse_no").fetchall()
    total = conn.execute("SELECT count(*) FROM bets").fetchone()[0]
    conn.close()
    assert total == 1
    assert (bet["bet_type"], bet["race_no"]) == ("TT", None)
    assert len(sels) == 18 and {r["leg_no"] for r in sels} == {1, 2, 3}
    assert [(r["race_no"], r["horse_no"]) for r in sels if r["is_banker"]] == [
        (5, 6), (5, 8), (6, 2), (6, 8), (7, 9), (7, 14)]


def test_a_bet_deleted_under_its_old_type_stays_deleted(tmp_path, db):
    """19 Oct ref 4149 was deleted by hand while it read as OTHER. Read again
    as a Forecast, it must not come back under the new type."""
    conn = get_conn(db)
    _old_reading(conn, "old3739", "3739", "2026-09-23", 4, "OTHER", 20.0,
                 [4, 6])
    delete_bet(conn, "old3739", reason="test")
    conn.close()

    src = tmp_path / "s.txt"
    src.write_text(_stmt(FORECAST_BOX), encoding="utf-8")
    report = import_statement.run(src, db=db)

    conn = get_conn(db)
    n = conn.execute("SELECT count(*) FROM bets").fetchone()[0]
    conn.close()
    assert n == 0 and report.left_deleted == 1


def test_a_block_that_was_never_read_is_written_new(tmp_path, db):
    """Nothing to adopt: ref 3914 never reached the ledger at all."""
    src = tmp_path / "s.txt"
    src.write_text(_stmt(NOTED_STAKE), encoding="utf-8")
    report = import_statement.run(src, db=db)
    conn = get_conn(db)
    row = conn.execute("SELECT bet_type, stake, all_up_formula FROM bets"
                       ).fetchone()
    conn.close()
    assert report.new_bets == 1
    assert (row["bet_type"], row["stake"]) == ("ALLUP_QQP", 200.0)
    assert row["all_up_formula"].upper() == "2X1"
