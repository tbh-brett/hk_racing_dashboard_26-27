"""tools/extract_rtw — Racing To Win interviews, from real harvested videos.

Fixtures, all real:
  rtw_interview_20260916_excerpt.json   Meeting 04: HKJC's index, and 2:00-4:50
                                        of the speech-to-text (David Eustace on
                                        DAZZLING FIT, whole)
  rtw_interview_20260906_excerpt.json   Meeting 01: the index, and the first 50
                                        seconds, where KA YING RISING is heard
                                        as "Ying Star"
  rtw_interview_20261011.json           Meeting 10, whole: KING'S ARROW heard
                                        as "L Kingso", TITAN PEGASUS as "David
                                        Totten Pegs", and both once filed under
                                        BUSTLING CITY
  rtw_interview_20261004_excerpt.json   Meeting 08, 0:00-3:00: DEFINITIVE and
                                        LOCH TAY in one interview, and "Casper
                                        Himbrook" with no speaker mark
  rtw_interview_20261213.json           Meeting 28, whole: international day,
                                        twelve interviews three to a race, and
                                        every question cut
  rtw_cards.json                        those races' runners, jockeys, trainers
"""
from __future__ import annotations

import copy
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import extract_rtw as rtw                                   # noqa: E402
import extract_tips as ex                                   # noqa: E402
from hkrd.ingest import tips_payload                        # noqa: E402
from hkrd.jobs import import_tips                           # noqa: E402
from hkrd.store import upsert                               # noqa: E402
from hkrd.store.connect import get_conn, init_db, transaction  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
AT = "2026-09-22T00:00:00Z"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture()
def sep16() -> dict:
    return load("rtw_interview_20260916_excerpt.json")


@pytest.fixture()
def sep06() -> dict:
    return load("rtw_interview_20260906_excerpt.json")


@pytest.fixture()
def oct11() -> dict:
    return load("rtw_interview_20261011.json")


@pytest.fixture()
def oct04() -> dict:
    return load("rtw_interview_20261004_excerpt.json")


@pytest.fixture()
def dec13() -> dict:
    return load("rtw_interview_20261213.json")


@pytest.fixture(scope="module")
def cards() -> dict:
    return load("rtw_cards.json")


def about(quotes: list[dict], race_no: int, horse_no: int) -> list[dict]:
    return [q for q in quotes if (q["race_no"], q["horse_no"]) == (race_no,
                                                                   horse_no)]


# ── the index is the identity ────────────────────────────────────────────────

def test_the_description_index_gives_race_horse_and_speaker(sep16):
    def one(race, who, no, name):
        horse = {"horse_no": no, "horse_name": name}
        return {"race_no": race, "speaker": who, **horse, "horses": [horse]}
    assert rtw.index(sep16["description"]) == [
        one(3, "Karis Teetan", 6, "ROSEWOOD FLEETFOOT"),
        one(6, "David Eustace", 1, "DAZZLING FIT"),
        one(7, "Andrea Atzeni", 3, "HORSEPOWER"),
        one(8, "Andrea Atzeni", 11, "ARMOR GOLDEN EAGLE"),
    ]


def test_one_interview_can_cover_two_horses(oct04):
    """`David Eustace ( 6. DEFINITIVE & 8. LOCH TAY )`."""
    first = rtw.index(oct04["description"])[0]
    assert (first["race_no"], first["horse_no"]) == (3, 6)
    assert first["horses"] == [{"horse_no": 6, "horse_name": "DEFINITIVE"},
                               {"horse_no": 8, "horse_name": "LOCH TAY"}]


def test_every_interview_under_a_race_heading_is_listed(dec13):
    """13 Dec lists three interviews under each heading. Read as one a
    heading, eight of the twelve were never asked about at all."""
    listed = rtw.index(dec13["description"])
    assert len(listed) == 12
    assert [(x["race_no"], x["horse_no"]) for x in listed[:3]] == [
        (4, 4), (4, 5), (4, 6)]
    # "Ralph Becket ,  Trainer": the name is the speaker; the card gives
    # the role.
    assert listed[2]["speaker"] == "Ralph Becket"


def test_a_number_without_its_full_stop_is_still_an_interview():
    """29 Nov: `Andrea Atzeni ( 8 HORSEPOWER )`. Dropped, its answers were
    filed under CHILL EASY, the interview after it in the index."""
    listed = rtw.index(
        "Race 5\nInterview : Andrea Atzeni ( 8 HORSEPOWER )\n   \n"
        "Race 7\nInterview : Andrea Atzeni ( 2. CHILL EASY )\n"
        "Race 8\nInterview : Caspar Fownes ( 2. PERFECT GENERAL & 6 THE HEIR )")
    assert [(x["race_no"], x["horse_no"], x["horse_name"]) for x in listed] == [
        (5, 8, "HORSEPOWER"), (7, 2, "CHILL EASY"), (8, 2, "PERFECT GENERAL")]
    assert listed[2]["horses"][1] == {"horse_no": 6, "horse_name": "THE HEIR"}


def test_an_interview_naming_no_horse_is_not_listed():
    """9 Dec opened with two International Jockeys' Championship interviews:
    no race, no runner, nobody's quote."""
    listed = rtw.index("INTERVIEW: JAMES McDONALD  (IJC)\n\n"
                       "Race 5\nInterview : David Eustace ( 12. RED BRICK "
                       "WARRIOR  )")
    assert [(x["race_no"], x["horse_no"]) for x in listed] == [(5, 12)]


def test_the_speaker_is_the_trainer_or_jockey_by_surname(sep16, cards):
    quotes, _ = rtw.interview_quotes(sep16, cards["2026-09-16"], AT)
    assert {q["role"] for q in about(quotes, 6, 1)} == {"trainer"}   # D Eustace
    assert {q["role"] for q in about(quotes, 7, 3)} == {"jockey"}    # A Atzeni


# ── only the answers are quotes ──────────────────────────────────────────────

def test_each_answer_is_a_quote_linked_to_where_it_starts(sep16, cards):
    quotes, _ = rtw.interview_quotes(sep16, cards["2026-09-16"], AT)
    eustace = about(quotes, 6, 1)
    assert [int(q["t_start"]) for q in eustace] == [141, 158, 191, 233]
    assert eustace[0]["quote"].startswith("Yeah, he's had a nice break.")
    assert eustace[0]["url"].endswith("watch?v=yNRqxbwx11Q&t=141s")
    assert {q["caption_kind"] for q in eustace} == {"asr"}


def test_the_presenters_questions_are_not_quotes(sep16, cards):
    quotes, _ = rtw.interview_quotes(sep16, cards["2026-09-16"], AT)
    assert not [q for q in quotes
                if q["quote"].startswith(("David", "Andrea", "Always nice",
                                          "He was at the mercy", "And "))]


def test_a_missed_speaker_mark_does_not_turn_a_question_into_a_quote(sep06):
    """Drop the `>>` before Zac's first answer, as speech-to-text sometimes
    does: question and answer run together, and the presenter's next line
    ("And if you rewind …") lands where an answer is due."""
    segs = copy.deepcopy(sep06["segments"])
    for s in segs:
        if s["text"].startswith(">> Yeah, it certainly does"):
            s["text"] = s["text"][3:]
    said = [" ".join(x["text"] for x in turn)
            for turn in rtw._answers(rtw._turns(segs))]
    assert len(said) == 1 and said[0].startswith(">> He's a bigger")


# ── finding each interview, or holding it ────────────────────────────────────

def test_the_first_interview_opens_the_video_when_its_name_is_misheard(
        sep06, cards):
    """KA YING RISING is "Ying Star" to the recogniser. It is first in the
    index, and the video opens with it."""
    quotes, _ = rtw.interview_quotes(sep06, cards["2026-09-06"], AT)
    ka_ying = about(quotes, 3, 1)
    assert [int(q["t_start"]) for q in ka_ying] == [9, 42]
    assert {q["confidence"] for q in ka_ying} == {rtw.OPENS_VIDEO}
    assert {q["speaker"] for q in ka_ying} == {"Zac Purton"}


def test_an_interview_not_found_is_held_not_guessed(sep06, cards):
    """The excerpt stops at 0:50; the other three interviews are not in it."""
    quotes, held = rtw.interview_quotes(sep06, cards["2026-09-06"], AT)
    assert {(q["race_no"], q["horse_no"]) for q in quotes} == {(3, 1)}
    assert [h["race_no"] for h in held] == [7, 9, 10]
    assert all("not named in any question" in h["raw"] for h in held)


def test_a_misheard_horse_is_found_by_the_interviewees_first_name(
        oct11, cards):
    """11 Oct: "L Kingso" is Lyle Hewitson on KING'S ARROW and "David Totten
    Pegs" David Eustace on TITAN PEGASUS. Neither comes close enough to the
    horse alone; the presenter's first word, the interviewee's name, does."""
    quotes, _ = rtw.interview_quotes(oct11, cards["2026-10-11"], AT)
    assert [int(q["t_start"]) for q in about(quotes, 5, 11)] == [194, 283]
    assert [int(q["t_start"]) for q in about(quotes, 10, 2)] == [
        302, 322, 367, 388]
    assert {q["speaker"] for q in about(quotes, 5, 11)} == {"Lyle Hewitson"}
    assert {q["confidence"] for q in about(quotes, 10, 2)} == {rtw.ADDRESSED}


def test_no_interview_runs_on_into_the_next(oct11, cards):
    """BUSTLING CITY held ten answers to the end of the video, KING'S ARROW's
    and TITAN PEGASUS's among them. It ends where Lyle's question opens."""
    quotes, _ = rtw.interview_quotes(oct11, cards["2026-10-11"], AT)
    assert [int(q["t_start"]) for q in about(quotes, 4, 2)] == [
        71, 110, 133, 160]
    assert [int(q["t_start"]) for q in about(quotes, 3, 4)] == [5, 30, 53]


def test_an_interview_with_no_question_is_held_and_its_answer_dropped(
        oct11, cards):
    """JUMBO TREASURE's question is not in the video: Derek Leung's answer
    starts cold after TITAN PEGASUS's last. It is held, and his words are
    filed under no one — least of all TITAN PEGASUS."""
    quotes, held = rtw.interview_quotes(oct11, cards["2026-10-11"], AT)
    assert [h["race_no"] for h in held] == [11]
    assert "no line opens with Derek" in held[0]["raw"]
    assert not [q for q in quotes if "good draw finally" in q["quote"]
                or "Cody" in q["quote"]]


def test_no_interview_runs_longer_than_the_longest_measured(
        oct11, cards, monkeypatch):
    """A backstop for an interview lost after this one: answers past
    MAX_SECONDS are held, not filed under the one still open."""
    monkeypatch.setattr(rtw, "MAX_SECONDS", 60)
    quotes, held = rtw.interview_quotes(oct11, cards["2026-10-11"], AT)
    assert [int(q["t_start"]) for q in about(quotes, 4, 2)] == [71, 110]
    assert any(h["race_no"] == 4 and "2 answer(s) more than 60s" in h["raw"]
               for h in held)


def test_an_opening_with_no_speaker_mark_is_found(oct04, cards):
    """"Casper Himbrook comes to Chartin …" follows David Eustace's last
    answer with no `>>`. HYMNBOOK starts there, and Eustace's answer stays
    his."""
    quotes, held = rtw.interview_quotes(oct04, cards["2026-10-04"], AT)
    assert [int(q["t_start"]) for q in about(quotes, 8, 9)] == [
        91, 114, 132, 150]
    assert {q["role"] for q in about(quotes, 8, 9)} == {"trainer"}
    # LAHORE opens at 2:48 the same way ("Jamie Lahour returns …"); SOLID
    # STATE is after the excerpt ends.
    assert [int(q["t_start"]) for q in about(quotes, 10, 14)] == [173]
    assert [h["race_no"] for h in held] == [11]


def test_each_answer_goes_to_the_horse_the_conversation_is_on(oct04, cards):
    """"We'll start with Loct Tay …", then "Definitive of course returns to
    the dirt …": two horses, one interview, each answer under its own."""
    quotes, _ = rtw.interview_quotes(oct04, cards["2026-10-04"], AT)
    assert [int(q["t_start"]) for q in about(quotes, 3, 8)] == [7, 27]
    assert [int(q["t_start"]) for q in about(quotes, 3, 6)] == [51, 72]
    assert {q["horse_said"] for q in about(quotes, 3, 8)} == {"LOCH TAY"}


def test_a_name_deep_in_an_answer_does_not_open_an_interview():
    """1 Oct: "… so I need to give / him some pressure" comes within a
    letter or two of THE HEIR, eight lines into Jerry Chau's answer. Only a
    question's first lines are read for the horse."""
    segs = [{"t": float(i), "text": text} for i, text in enumerate([
        "Jerry Chilly returns to Chartin on",
        ">> Yes, the first trial he just",
        "um very easy and just didn't didn't um",
        "put the pressure on him and the second",
        "try I I get on him and and because um",
        "just two try and race so I need to give",
        "him some pressure but he he respond",
        "really well and I very happy with that.",
        ">> Harry the air makes his second start of",
        "the season.",
        ">> Certainly he ran a very good race last time and he is in form."])]
    listed = rtw.index("Race 9\nInterview : Jerry Chau ( 3. CHILL EASY )\n"
                       "Race 11\nInterview : Harry Bentley ( 2. THE HEIR )")
    assert rtw._locate(listed, segs) == [0, 8]


def test_a_video_of_answers_only_is_held_whole(dec13):
    """13 Dec cut every question, so nothing in it says whose answer is
    whose. Taking its top as the first interview filed Moreira's, Beckett's,
    Hayes's and Sangster's answers under ARROW EAGLE."""
    quotes, held = rtw.interview_quotes(dec13, [], AT)
    assert quotes == []
    assert len(held) == 12
    assert all("not named in any question" in h["raw"] for h in held)


def test_a_nickname_opens_the_interview():
    """19 Oct: "Jimmy Joyful Joy returns to Chartin" with no `>>`. Not taken
    for James Orman, MR INCREDIBLE's interview ran on with his answers."""
    segs = [{"t": float(i), "text": text} for i, text in enumerate([
        "Brett Mr Incredible returns to Chartin on Monday.",
        ">> Yeah, he's still got a lot to learn. Um so hopefully there'll",
        "be a bit of speed in the race and can",
        "afford us that opportunity to give him a",
        "chance.",
        "Jimmy Joyful Joy returns to Chartin on",
        "Monday and I can imagine you're looking",
        ">> Yeah, I am. I'm excited to get back on him. He's a nice horse."])]
    listed = rtw.index("Race 9\nInterview : Brett Crawford ( 1. MR INCREDIBLE )\n"
                       "Race 10\nInterview : James Orman ( 7. JOYFUL JOY )")
    assert rtw._locate(listed, segs) == [0, 5]


@pytest.mark.parametrize("line, speaker, addressed", [
    ("Zack Beauty Show knocked on the door", "Zac Purton", True),
    (">> L Kingso steps onto the dirt", "Lyle Hewitson", True),
    ("Vince unfortunate son picked up a hot", "Vincent Ho", True),
    ("did you make of that?", "David Eustace", False),
    (">> And a bit more generally for you", "Andrea Atzeni", False),
    ("I think he'll get a mile", "Ivan Ng", False),
    (">> Carris a full middle runner. a massive", "Karis Teetan", True),
    ("Caris, Mr. Incredible may have not got", "Karis Teetan", True),
    ("Jimmy Yong Bright comes out for his Hong", "James Orman", True),
    ("Certainly an exciting horse for you", "Karis Teetan", False),
    ("Carry on from there", "Karis Teetan", False),
])
def test_the_line_addressing_the_interviewee(line, speaker, addressed):
    assert rtw._addressed(line, speaker) is addressed


# ── through the extractor and into the dashboard ─────────────────────────────

def test_the_payload_passes_the_contract_and_the_card_check(sep16, cards,
                                                            tmp_path):
    raw = tmp_path / "raw"
    (raw / "rtw").mkdir(parents=True)
    shutil.copy(FIXTURES / "rtw_interview_20260916_excerpt.json",
                raw / "rtw" / "yNRqxbwx11Q.json")
    field = cards["2026-09-16"]
    roster = {"races": [{"race_no": r, "runners": [x for x in field
                                                   if x["race_no"] == r]}
                        for r in sorted({x["race_no"] for x in field})],
              "runners": len(field), "named": 0}
    payload = ex.extract("2026-09-16", raw, roster)
    assert tips_payload.parse(payload).sources == ["rtw_interview"]

    db = tmp_path / "tips.db"
    conn = get_conn(db)
    init_db(conn)
    with transaction(conn):
        upsert.upsert_races(conn, [{"race_date": "2026-09-16", "race_no": r,
                                    "venue": "HV", "distance": 1200}
                                   for r in sorted({x["race_no"]
                                                    for x in field})])
        upsert.upsert_runners(conn, [
            {"race_date": "2026-09-16", "race_no": x["race_no"],
             "horse_no": x["horse_no"], "horse_name": x["horse_name"]}
            for x in field])
    conn.close()
    got = import_tips.run(payload, db=db)
    # The index's English names are the card's: the card check refuses
    # nothing. The one held row is the extractor's own — ARMOR GOLDEN EAGLE,
    # whose interview is after the excerpt ends.
    assert got.quotes == len(payload["quotes"])
    assert dict(got.reasons) == {"unparsed": 1}
    assert "ARMOR GOLDEN EAGLE" in payload["quarantine"][0]["raw"]
