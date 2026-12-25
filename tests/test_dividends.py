"""HKJC dividends — what each pool actually paid.

The dividend table carries state down its rows: a pool label opens a section
and unlabelled rows continue it. Two things about that are easy to get wrong
in ways that produce plausible numbers, and both are pinned here.

Both went wrong at once until 25 Dec 2026. A pool that spans races is numbered,
"2ND DOUBLE", which was no label the parser knew: it skipped the main dividend
and stored the consolation as a Quartet. The second half of this file reads
HKJC's own pages, recorded that day, and asks for nothing over the network.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from hkrd.ingest import dividends as dv
from hkrd.ingest._client import FetchError, NotFound

FIXTURES = Path(__file__).parent / "fixtures"
FIXTURE = FIXTURES / "dividends.html"
RECORDED = sorted(p.stem.removeprefix("dividends_") for p in FIXTURES.glob("dividends_2*.html"))


@pytest.fixture()
def html():
    return FIXTURE.read_text(encoding="utf-8")


def test_quinella_place_is_not_filed_as_quinella(html):
    """"QUINELLA PLACE" starts with "QUINELLA". A shortest-first scan files
    every QPL dividend under QIN — silently, and with a number that looks
    entirely reasonable. The ordering IS the correctness."""
    rows = dv.parse_dividends(html)
    qpl = [r for r in rows if r["pool"] == "QPL"]
    qin = [r for r in rows if r["pool"] == "QIN"]
    assert len(qpl) == 3 and len(qin) == 1
    assert {r["combination"] for r in qpl} == {"1,6", "1,9", "6,9"}
    assert qin[0]["combination"] == "1,6"
    assert qin[0]["dividend_per_10"] == 1358.00


def test_an_unlabelled_row_continues_the_pool_above_it(html):
    """PLACE pays three, and only the first row names the pool."""
    rows = dv.parse_dividends(html)
    place = [r for r in rows if r["pool"] == "PLACE"]
    assert [r["combination"] for r in place] == ["1", "6", "9"]
    assert [r["dividend_per_10"] for r in place] == [24.50, 77.00, 33.50]


def test_a_footnote_is_not_read_as_a_dividend(html):
    """The old parser took the first two cells of ANY unlabelled row, so a
    note became a dividend under whichever pool preceded it."""
    rows = dv.parse_dividends(html)
    assert all("refund" not in r["combination"].lower() for r in rows)
    assert len(rows) == 11


def test_dividends_stay_per_ten_dollars(html):
    """The number stored should be the number on the ticket. Normalising here
    would put a derived value in the ingest layer, where two callers could
    disagree about the divisor."""
    rows = dv.parse_dividends(html)
    win = next(r for r in rows if r["pool"] == "WIN")
    assert win["dividend_per_10"] == 382.50


def test_a_thousands_separator_does_not_truncate_the_amount(html):
    """"34,829.00" read as 34.0 is a plausible dividend and a wrong one."""
    rows = dv.parse_dividends(html)
    tce = next(r for r in rows if r["pool"] == "TCE")
    assert tce["dividend_per_10"] == 34829.00


def test_a_page_with_no_dividend_table_raises(html):
    """An empty list and a misread table look identical downstream."""
    with pytest.raises(dv.DividendsError, match="no dividend table"):
        dv.parse_dividends("<html><body><p>nothing here</p></body></html>")


def test_a_table_with_no_win_row_raises(html):
    """Every race pays a WIN dividend. Its absence means the pool labels are
    being read wrongly, not that the race did not pay."""
    broken = html.replace("<td>WIN</td>", "<td>WYN</td>")
    with pytest.raises(dv.DividendsError, match="no WIN dividend"):
        dv.parse_dividends(broken, source="2026-07-15 HV R4")


def test_the_error_names_the_race_it_could_not_read(html):
    """A failure that does not say which meeting it was on cannot be acted
    on."""
    with pytest.raises(dv.DividendsError, match=r"2026-07-15 HV R4"):
        dv.parse_dividends("<html></html>", source="2026-07-15 HV R4")


def test_a_pool_label_the_table_does_not_use_is_not_invented(html):
    rows = dv.parse_dividends(html)
    assert {r["pool"] for r in rows} == {
        "WIN", "PLACE", "QIN", "QPL", "TRIO", "TCE", "F4"}


# ── HKJC's own pages: the pools that span races ──────────────────────────────

def _page(name: str) -> str:
    return (FIXTURES / f"dividends_{name}.html").read_text(encoding="utf-8")


def _spanning(html: str, notes: list[str] | None = None) -> list[tuple]:
    return [(r["pool"], r["kind"], r["combination"], r["dividend_per_10"])
            for r in dv.parse_dividends(html, notes=notes) if r["pool"] in dv.LEGS]


def _quartets(html: str) -> list[tuple]:
    return [(r["combination"], r["dividend_per_10"])
            for r in dv.parse_dividends(html) if r["pool"] == "QTT"]


def test_a_numbered_double_is_a_double_and_not_the_quartet_above_it():
    html = _page("20240908_st_r3")
    assert _spanning(html) == [("DBL", "main", "9/1", 429.00),
                               ("DBL", "consolation", "9/8", 72.00)]
    assert _quartets(html) == [("1,8,7,9", 2866.00)]


def test_double_and_triple_trios_are_read_with_every_horse_hkjc_names():
    """9 was withdrawn from race 5 and its bets rode on 7, the favourite, who
    won: `7,9` is either of them, and `12,13>7,9` is 12 and 13 with either. The
    Triple Trio's consolation has a label of its own, and a last leg in words."""
    assert _spanning(_page("20251123_st_r6")) == [
        ("DBL", "main", "7,9/1", 17.50),
        ("DBL", "consolation", "7,9/6", 91.00),
        ("DT", "main", "12,13>7,9/1,3,6", 3506.00),
        ("TT", "main", "7,8,11/12,13>7,9/1,3,6", 1401888.00),
        ("TT", "consolation", "7,8,11/12,13>7,9/F", 15484.00)]


def test_a_dead_heat_in_the_last_leg_pays_two_main_dividends():
    """1 and 9 dead-heated. The second row is not a consolation for being second:
    HKJC's own data calls both of them Winning."""
    assert _spanning(_page("20261223_hv_r8")) == [
        ("DBL", "main", "10/1", 143.00), ("DBL", "main", "10/9", 217.50)]


def test_a_dead_heat_in_an_earlier_leg_doubles_both_kinds():
    """The same dead heat one race later: two main dividends, then the two
    consolations, in the double and the treble. The Six Up's extra rows are its
    bonus for six winners, and the row under the label is the main dividend."""
    assert _spanning(_page("20261223_hv_r9")) == [
        ("DBL", "main", "1/5", 82.50), ("DBL", "main", "9/5", 135.50),
        ("DBL", "consolation", "1/8", 88.50), ("DBL", "consolation", "9/8", 156.00),
        ("TBL", "main", "10/1/5", 292.00), ("TBL", "main", "10/9/5", 563.00),
        ("TBL", "consolation", "10/1/8", 700.00), ("TBL", "consolation", "10/9/8", 1050.00),
        ("DT", "main", "1,2,9/5,8,9", 29518.00),
        ("SIXUP", "main", "1,9/5,6/1,8/8,10/1,9/5,8", 3424.00),
        ("SIXUP", "bonus", "9/6/8/10/1/5", 36909.00),
        ("SIXUP", "bonus", "9/6/8/10/9/5", 41950.00)]


def test_a_void_race_still_settles_the_pools_that_end_on_it():
    """Race 6 of 14 Nov 2026 was abandoned. Its own pools read REFUND, so there
    is no WIN dividend and nothing is wrong with the page; the double and the Six
    Up that ended on it were paid all the same, with F for its leg."""
    notes: list[str] = []
    rows = dv.parse_dividends(_page("20261114_st_r6"), notes=notes)
    assert _spanning(_page("20261114_st_r6")) == [
        ("DBL", "main", "12/F", 321.00),
        ("SIXUP", "main", "2,12/6,9/4,5/7,13/9,12/F", 644063.00)]
    assert len(rows) == 2 and not notes


def test_a_void_leg_is_the_same_letter_however_hkjc_spells_it():
    """`F/9` in a double and "Any Combination" in a Triple Trio are one thing,
    and HKJC's note under the table says so."""
    assert _spanning(_page("20261114_st_r7")) == [
        ("DBL", "main", "F/9", 217.00),
        ("DT", "main", "F/6,9>3,8", 680.00), ("DT", "main", "F/9>3,8,13", 192.00),
        ("TT", "main", "2,9,12/F/6,9>3,8", 2486802.00),
        ("TT", "main", "2,9,12/F/9>3,8,13", 18060.00)]


@pytest.mark.parametrize("name,printed,combination,per_10", [
    ("20261108_st_r7", "235,071.20/$1.0", "14,10,9,12", 2350712.00),
    ("20241222_st_r1", "226,778.10/$1.0", "12,7,1,11", 2267781.00)])
def test_a_dividend_declared_for_part_of_a_unit_is_stored_for_ten_dollars(
        name, printed, combination, per_10):
    """HKJC declares to the part held when nobody held a whole $10 unit, and
    prints that part. Read as an amount it was nothing, so the race had no
    Quartet; stored without its unit it would be ten times too small. Of the five
    production lost this way four are among the six largest on file, so this is
    not losing a few at random."""
    html = _page(name)
    assert printed in html
    assert _quartets(html) == [(combination, per_10)]


def test_a_triple_trio_nobody_won_has_a_consolation_and_no_main_dividend():
    html = _page("20261108_st_r7")
    assert [r for r in _spanning(html) if r[0] == "TT"] == [
        ("TT", "consolation", "8,10,13/4,12,13/F", 867.00)]


def test_the_labels_of_2019_are_the_same_pools():
    """One treble a meeting, and no number on it. The composite win between them
    has lettered combinations and is left alone."""
    assert _spanning(_page("20190901_st_r10")) == [
        ("DBL", "main", "1/5", 759.00), ("DBL", "consolation", "1/7", 307.00),
        ("TBL", "main", "10/1/5", 16126.00), ("TBL", "consolation", "10/1/7", 4454.00),
        ("DT", "main", "1,4,8/1,5,7", 274101.00),
        ("SIXUP", "main", "6,11/1,4/3,6/2,10/1,8/5,7", 8058.00),
        ("SIXUP", "bonus", "6/4/3/10/1/5", 5249475.00)]


@pytest.mark.parametrize("name", RECORDED)
def test_nothing_on_a_recorded_page_is_left_out_unsaid(name):
    notes: list[str] = []
    rows = dv.parse_dividends(_page(name), notes=notes)
    assert rows and not notes
    # A combination has as many legs as its pool, on every row of every page.
    assert all(r["combination"].count("/") + 1 == dv.LEGS.get(r["pool"], 1) for r in rows)


# ── a label it does not know ─────────────────────────────────────────────────

def _without_rowspans(html: str) -> str:
    return re.sub(r' rowspan="\d+"', "", html)


@pytest.mark.parametrize("spans", [str, _without_rowspans], ids=["as recorded", "no rowspan"])
def test_a_label_the_parser_does_not_know_closes_the_pool_above_it(spans):
    """The next pool HKJC invents must not become the consolation of the last."""
    notes: list[str] = []
    html = spans(_page("20240908_st_r3").replace("2ND DOUBLE", "2ND QUADRELLA"))
    rows = dv.parse_dividends(html, source="2024-09-08 ST R3", notes=notes)
    assert not [r for r in rows if r["combination"] in ("9/1", "9/8")]
    assert [r["combination"] for r in rows if r["pool"] == "QTT"] == ["1,8,7,9"]
    assert len(notes) == 1 and "2ND QUADRELLA" in notes[0] and "2024-09-08 ST R3" in notes[0]


@pytest.mark.parametrize("spans", [str, _without_rowspans], ids=["as recorded", "no rowspan"])
def test_a_row_whose_label_has_gone_is_not_given_to_the_pool_above(spans):
    """`9/8` straight under the Quartet, which is how it used to be read. The
    Quartet covers one row and this is the second; and where the table does not
    say, two legs are not a Quartet. It is named either way."""
    html = _page("20240908_st_r3")
    labelled = re.search(r'<tr class="">\s*<td[^>]*>2ND DOUBLE</td>.*?</tr>\s*', html, re.S)
    notes: list[str] = []
    rows = dv.parse_dividends(spans(html.replace(labelled[0], "")), notes=notes)
    assert not [r for r in rows if "/" in r["combination"]]
    assert [r["combination"] for r in rows if r["pool"] == "QTT"] == ["1,8,7,9"]
    assert len(notes) == 1


# ── the same rows without their labels ───────────────────────────────────────

@pytest.mark.parametrize("name", RECORDED)
def test_refiling_by_shape_agrees_with_every_label_hkjc_printed(name):
    """What the repair goes by for rows that were stored under the wrong label.
    A Triple Trio's consolation is the one thing only its label tells, and the
    old pattern refused "Any Combination", so none was ever stored."""
    rows = dv.parse_dividends(_page(name))
    winners = {int(r["combination"]) for r in rows if r["pool"] == "WIN"}
    for r in rows:
        if r["pool"] in dv.LEGS and (r["pool"], r["kind"]) != ("TT", "consolation"):
            assert dv.refile(r["combination"], winners) == (r["pool"], r["kind"]), r


def test_what_the_legs_cannot_settle_is_not_guessed_at():
    assert dv.refile("1/2/3/4", {4}) is None         # no pool spans four races
    assert dv.refile("1,8,7,9", {1}) is None         # this one spans none
    # With no winner on file every double would read as a consolation.
    assert dv.refile("9/1", set()) is None and dv.refile("10/6/2", set()) is None
    # These do not turn on who won the last leg.
    assert dv.refile("12/F", set()) == ("DBL", "main")
    assert dv.refile("3,6,11/5,8,9", set()) == ("DT", "main")


# ── a whole meeting ──────────────────────────────────────────────────────────

def test_the_all_results_page_has_every_race_and_no_overseas_one():
    """One request for the meeting, and the same tables as the races' own pages.
    The overseas race on it is also headed "Race 1"."""
    notes: list[str] = []
    html = (FIXTURES / "resultsall_20261114.html").read_text(encoding="utf-8")
    assert "Overseas Races(S1 AUSTRALIA) - Race 1" in html
    got = dv.parse_resultsall(html, source="2026-11-14", notes=notes)
    assert sorted(got) == [5, 6, 7] and not notes
    assert got[6] == dv.parse_dividends(_page("20261114_st_r6"))
    assert got[7] == dv.parse_dividends(_page("20261114_st_r7"))


def test_a_race_that_cannot_be_read_is_named_and_one_not_there_is_not(monkeypatch):
    """Race 2's table is there and has no WIN row: said. Race 3 is past the end
    of the card, which HKJC answers with a page and no table: nothing to say."""
    pages = {"1": _page("20240908_st_r3"),
             "2": _page("20240908_st_r3").replace(">WIN<", ">WYN<"),
             "3": "<html><body>No information.</body></html>"}

    def fake(url, params, session=None):
        if params["RaceNo"] not in pages:
            raise NotFound("404")
        return pages[params["RaceNo"]]

    monkeypatch.setattr(dv, "fetch_html", fake)
    notes: list[str] = []
    got = dv.fetch_meeting("2024-09-08", "ST", notes=notes)
    assert sorted(got) == [1]
    assert any("2024-09-08 ST R2" in n and "no WIN dividend" in n for n in notes)
    assert not any("R3" in n for n in notes)


def test_an_unreachable_host_ends_the_card(monkeypatch):
    asked = []

    def fake(url, params, session=None):
        asked.append(params["RaceNo"])
        raise FetchError("no route to host")

    monkeypatch.setattr(dv, "fetch_html", fake)
    assert dv.fetch_meeting("2024-09-08", "ST") == {} and asked == ["1"]
