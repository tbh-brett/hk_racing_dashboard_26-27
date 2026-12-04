"""Horse Detective's race-day summary card, read off a saved image.

The fixture is real: `hd_summary_20261202.tsv` is what Windows' OCR
(zh-Hant-HK, `tools/ocr_windows.ps1`) read from the 2 Dec 2026 card, and
`roster_20261202.json` is the dashboard's roster for that meeting. OCR got
every name but dropped or garbled the font's 4, 8 and 9, read R as Q, and
lost 喜樂 off 喜樂之星 -- which is what these pin.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import extract_threads as et                                # noqa: E402
import read_threads_images as rti                           # noqa: E402
from _card import Card                                      # noqa: E402
from hkrd.derive import names                               # noqa: E402

FIX = Path(__file__).parent / "fixtures"
DATE = "2026-12-02"

# The card as printed, read by eye: four a race, numbers ascending.
PRINTED = {1: [3, 5, 6, 12], 2: [4, 6, 8, 12], 3: [1, 4, 5, 12],
           4: [6, 8, 9, 12], 5: [2, 3, 6, 7], 6: [4, 7, 9, 11],
           7: [3, 4, 5, 12], 8: [2, 3, 7, 11], 9: [4, 6, 9, 10]}


@pytest.fixture(scope="module")
def rec() -> dict:
    text = (FIX / "hd_summary_20261202.tsv").read_text(encoding="utf-8-sig")
    return rti.parse(rti.layout(rti.words_from_tsv(text)))


@pytest.fixture(scope="module")
def card() -> Card:
    return Card(json.loads((FIX / "roster_20261202.json")
                           .read_text(encoding="utf-8")))


def _by_race(sels):
    out: dict[int, list[int]] = {}
    for s in sels:
        out.setdefault(s["race_no"], []).append(s["horse_no"])
    return out


def test_the_title_names_the_meeting(rec):
    assert (rec["race_date"], rec["venue"]) == (DATE, "HV")


def test_each_key_pick_is_under_its_analyst(rec):
    assert [t["author"] for t in rec["top"]] == ["分析師", "王子"]
    # 「R7」 read as 「Q7」 still gives the race; 「R1」 was lost outright.
    assert [t["race_said"] for t in rec["top"]] == [None, 7]


def test_every_race_row_is_found_without_its_label(rec):
    assert len(rec["rows"]) == 9


def test_all_thirty_six_picks_land_on_the_printed_runners(rec, card):
    sels, held = et.summary_selections([rec], DATE, card, "2026-12-04T00:00Z")
    assert _by_race(sels) == PRINTED
    assert held == []


def test_the_key_picks_carry_their_analyst(rec, card):
    sels, _ = et.summary_selections([rec], DATE, card, "x")
    notes = {(s["race_no"], s["horse_no"]): s["note"] for s in sels}
    assert notes[(1, 5)].startswith("分析師重心")
    assert notes[(7, 4)].startswith("王子重心")
    assert notes[(1, 3)] == et._TABLE_NOTE


def test_a_name_cut_short_is_found_in_its_own_race(rec, card):
    """「6,」 then 「之星」: 喜樂 lost, the number cut off. The row's other
    names say race 1, and in race 1 「之星」 is only 喜樂之星."""
    sels, _ = et.summary_selections([rec], DATE, card, "x")
    s = next(s for s in sels if (s["race_no"], s["horse_no"]) == (1, 6))
    assert s["name_seen"] == "之星"


def test_every_pick_passes_the_imports_name_check(rec, card):
    sels, _ = et.summary_selections([rec], DATE, card, "x")
    zh = {(x["race_no"], x["horse_no"]): x["name_zh"] for x in card.runners}
    for s in sels:
        key = (s["race_no"], s["horse_no"])
        assert names.verdict(s["name_seen"], zh[key],
                             (n for k, n in zh.items() if k != key),
                             complete=True) is None, s


def test_a_number_that_names_another_runner_is_held(rec, card):
    bad = copy.deepcopy(rec)
    bad["rows"][0][0]["text"] = "4.萬眾開心"           # printed 3
    sels, held = et.summary_selections([bad], DATE, card, "x")
    assert (1, 4) not in {(s["race_no"], s["horse_no"]) for s in sels}
    assert (1, 3) not in {(s["race_no"], s["horse_no"]) for s in sels}
    assert [h["reason"] for h in held] == ["number_mismatch"]


def test_a_name_no_runner_has_is_held(rec, card):
    bad = copy.deepcopy(rec)
    bad["rows"][4][0]["text"] = "2,無此馬名"
    _, held = et.summary_selections([bad], DATE, card, "x")
    assert [(h["reason"], h["race_no"]) for h in held] == [("no_runner", 5)]


def test_another_meetings_card_is_not_used(rec, card):
    assert et.summary_selections([rec], "2026-12-06", card, "x") == ([], [])
