"""tools/extract_rtw_preview — the pundit's selections out of a race preview.

`rtw_preview_20260923_excerpt.json` is the real speech-to-text of the closing
95 seconds of races 3 and 6 of the 23 Sep Happy Valley preview, where Paul
Lally reads his picks out as numbers; `roster_20260923.json` is that night's
card as the dashboard served it.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import _spoken_picks as spoken                              # noqa: E402
import extract_rtw_preview as pv                            # noqa: E402
from _card import Card                                      # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def card() -> Card:
    return Card(load("roster_20260923.json"))


# ── the numbers, as speech-to-text writes them ───────────────────────────────

@pytest.mark.parametrize("said, tokens", [
    ("I 113 four and six.", ["113", "four", "six"]),
    ("So 493 and one.", ["493", "one"]),
    ("Anyway, 93 8 and 12.", ["93", "8", "12"]),
    ("So we ended up with 82 11 and five.", ["82", "11", "five"]),
    ("the likely leader in the race with the 10 pound claim 9683.", ["9683"]),
    ("He's drawn 11 and should lead.", []),
])
def test_only_the_numbers_a_sentence_ends_with_are_selections(said, tokens):
    assert pv.numbers_said(said) == tokens


def test_run_together_numbers_split_against_the_field():
    """「113」 in a field of twelve can only be 11 then 3. 「14612」 in a
    field of fourteen reads two ways as four picks — which is why the horses
    named have to settle it (race 6 below)."""
    assert spoken.readings(["113", "four", "six"], set(range(1, 13))) == \
        {(11, 3, 4, 6): 0}
    assert set(spoken.readings(["14612"], set(range(1, 15)))) == \
        {(1, 4, 6, 12), (14, 6, 1, 2)}


def test_a_number_can_appear_only_once():
    assert spoken.readings(["1", "1", "2", "3"], set(range(1, 15))) == {}


def test_the_last_number_said_is_never_dropped():
    """「11, 10 and five」 heard after a lost 1 is not 11-10-5 and a miss."""
    assert spoken.readings(["1", "2", "3", "4", "five"], set(range(1, 15))) \
        == {(2, 3, 4, 5): 1}


def test_numbers_are_found_where_the_sentence_runs_on():
    got = spoken.number_runs("2 8 11 and three eachway playing the second.")
    assert [tokens for tokens, _, _ in got] == [["2", "8", "11", "three"]]


def test_a_distance_is_not_a_selection():
    assert spoken.number_runs("up to the 1400 meters for the first time") == []


# ── the races the old rule read wrong ────────────────────────────────────────

HARD = json.loads((Path(__file__).parent / "fixtures"
                   / "rtw_preview_numbers.json").read_text(encoding="utf-8"))
# The numbers and the names disagree, or the recogniser lost a digit and two
# readings are as good as each other: a person reads these.
HELD = {("2026-12-20", 1), ("2026-10-04", 9)}


@pytest.mark.parametrize("race", HARD, ids=lambda r: f"{r['race_date']} "
                                                     f"R{r['race_no']}")
def test_a_hard_race_is_read_right_or_held(race):
    """Speech-to-text of the closing talk, and the picks read by eye."""
    order, _t, why = pv.picks_in(pv.sentences(race["segments"]),
                                 race["runners"])
    if (race["race_date"], race["race_no"]) in HELD:
        assert order is None and why
    else:
        assert order == race["picks"]


# ── the picks, out of the real chapters ──────────────────────────────────────

@pytest.fixture(scope="module")
def picks(card) -> dict[int, list[dict]]:
    _quotes, picks, held = pv.preview(
        load("rtw_preview_20260923_excerpt.json"), card, "x")
    assert held == []
    out: dict[int, list[dict]] = {}
    for p in picks:
        out.setdefault(p["race_no"], []).append(p)
    return out


def test_race_6_is_the_numbers_read_out_in_order(picks):
    """「14612 … Jumbo blessing for Paul」: four picks, JUMBO BLESSING on
    top, which is how the ambiguity with 14-6-12 is settled."""
    assert [p["horse_no"] for p in picks[6]] == [1, 4, 6, 12]
    assert picks[6][0]["pick_rank"] == 1


def test_a_horse_name_ending_in_a_number_is_not_a_selection(picks):
    """「Uh Rainbow 7 2483.」 — the 7 belongs to RAINBOW SEVEN; the picks
    are 2-4-8-3, and 「He goes on top shooting to top」 confirms #2."""
    assert [p["horse_no"] for p in picks[3]] == [2, 4, 8, 3]


def test_the_selector_is_named(picks):
    assert {p["tipster"] for ps in picks.values() for p in ps} == \
        {"Paul Lally"}


def test_only_the_closing_words_are_kept(card):
    quotes, _picks, _held = pv.preview(
        load("rtw_preview_20260923_excerpt.json"), card, "x")
    assert quotes and all(q["race_no"] in (3, 6) for q in quotes)
    assert all(len(q["quote"]) < 400 for q in quotes)
    assert all(q["role"] == "presenter" for q in quotes)


def test_two_quotes_on_one_second_of_a_video_get_two_keys():
    # 16 Sep, 13TzmT9DJ_Q: the words under R3 #5 and R3 #1 both began at
    # 772s, and the import refused the meeting for the duplicate key.
    from extract_rtw_preview import unique_seconds
    q = lambda no, t: {"video_id": "v", "t_start": t, "horse_no": no,
                       "url": f"https://www.youtube.com/watch?v=v&t={int(t)}s"}
    got = unique_seconds([q(5, 772.0), q(1, 772.4), q(2, 773.0), q(9, 900.0)])
    assert [int(x["t_start"]) for x in got] == [772, 773, 774, 900]
    assert got[1]["url"].endswith("&t=773s")
    assert unique_seconds([q(5, 772.0), q(1, 772.4)])[1]["t_start"] == 773.0
