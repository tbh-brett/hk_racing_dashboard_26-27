"""Racing To Win interviews — the connections, in their own words.

HKJC's own interview videos (playlist PLK8zYRjJwINk, `[Racing To Win
Interviews]: … | Meeting 04 | 16 Sep`) are English speech-to-text, so the
names in the TRANSCRIPT are unreliable. But the DESCRIPTION is an exact index,
typed by a person, and it names everything the join needs:

    Race 3
    INTERVIEW:  Karis Teetan ( 6. ROSEWOOD FLEETFOOT )

So identity never comes from the transcript. It comes from the index — race,
horse number, the horse's name as HKJC spells it, and who is talking — and the
dashboard checks that name against the runner at that number on its own card.
One interview can cover two horses: `David Eustace ( 6. DEFINITIVE & 8. LOCH
TAY )` on 4 Oct, and each answer then goes to the horse the conversation is on.

The transcript is only asked WHERE each interview is. The interviews run in
the index's order, and each opens with a question naming its horse ("Andrea,
you pick up the ride on Horse Power in race seven"), which speech-to-text gets
close enough to find — mostly. On 11 Oct it heard KING'S ARROW as "L Kingso"
and TITAN PEGASUS as "David Totten Pegs", so both were lost, and BUSTLING
CITY's interview ran on to the end of the video with their answers in it. The
same happened on 1 Oct ("Jerry Chilly" is CHILL EASY) and 4 Oct ("Casper
Himbrook" is HYMNBOOK). What those openings have in common is the first word:
the presenter opens every interview with the interviewee's first name. So an
interview not found by its horse alone is looked for, between its neighbours,
on a line that opens with that first name and comes reasonably close to the
horse. An interview found neither way is held, never guessed at, and no
interview runs longer than MAX_SECONDS, so a lost one is not silently filed
under the one before it.

Within an interview the turns alternate at the `>>` speaker marks: question,
answer, question, answer (see `_sides` for when speech-to-text misses a
mark). Each ANSWER is one quote, linked to the second it
starts — "I've sat on him yesterday and he actually felt really nice" is
worth one click to hear said. The questions are not quotes; the presenter is
not the connection.

Measured on the 30 interview videos of 6 Sep to 13 Dec: 125 interviews
indexed, 112 found. Not found: JUMBO TREASURE on 11 Oct (its question is not
in the video; the answer starts cold) and all twelve of 13 Dec, the
international-day video, which is answers with every question cut, so
nothing in it says whose answer is whose. Every speaker found matched the
runner's jockey or trainer by surname — "Nichola Yuen" is H Y Yuen, "Vincent
Ho" is C Y Ho.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

SOURCE = "rtw_interview"
EXTRACTOR = "rule:rtw-interview-v3"
CONFIDENCE = 0.90          # identity from HKJC's own index, text from ASR
OPENS_VIDEO = 0.80         # found by being first, not by its name
ADDRESSED = 0.80           # found by the first name and a near miss on the horse
FOUND_AT = 0.80            # how close the horse's name must come in the question
FOUND_LOOSE = 0.55         # … on a line opening with the interviewee's name:
                           # openings found this way came 0.60-0.75 close,
                           # other such lines in the videos 0.42 at most
FIRST_NAME = 0.80          # "Zack" is Zac, "Vince" Vincent; "did" is not David
QUESTION_LINES = 3         # the horse is named within a question's first lines
MAX_SECONDS = 240          # the longest measured ran 187s (BEAUTY SHOW, 9 Sep)
MIN_ANSWER = 25            # characters; "Yeah." is not a quote

# The index is a race heading and then EVERY interview under it, one a line.
# Read as "a heading, then one interview", it dropped the second and third,
# 8 of the 12 on 13 Dec, without a word. The full stop after the number is
# typed by hand and sometimes is not ("( 8 HORSEPOWER )"), and an interview
# without it was dropped too: one each on 1, 14 and 29 Nov. Each dropped
# one's answers ran on under the interview before it. A line naming no horse
# -- "JAMES McDONALD (IJC)", 9 Dec -- is no runner's and is left out.
_RACE = re.compile(r"^\s*Race\s+(\d{1,2})\s*$", re.I)
_ENTRY = re.compile(
    r"INTERVIEW\s*:\s*(.+?)\s*\(\s*(\d{1,2})\s*\.?\s*(.+?)\s*\)", re.I)
_ALSO = re.compile(r"\s*&\s*(\d{1,2})\s*\.?\s*")
_WORD = re.compile(r"[A-Za-z]+")
# What speech-to-text makes of a first name where it is not a near miss.
# Karis Teetan is "Carris", "Carries", "Caris", "Carrus": a C for his K every
# time, so a C before a, o or u is read as a K. James Orman is "Jimmy", which
# is what the presenter calls him -- 19 Oct "Jimmy Joyful Joy returns to
# Chartin" named the horse exactly and was still not taken for his, so MR
# INCREDIBLE's interview ran on with his three answers in it.
_CALLED = {"JAMES": ("JIMMY", "JIM")}
_HARD_C = re.compile(r"^C(?=[AOU])")


def _flat(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def _tidy(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def index(description: str) -> list[dict[str, Any]]:
    """The interviews the description lists, in order. `horse_no` and
    `horse_name` are the first horse; `horses` all of them. A visiting
    trainer is listed `Ralph Becket , Trainer`: the speaker is the name, and
    the card says which role he has."""
    out, race = [], None
    for line in (description or "").splitlines():
        heading = _RACE.match(line)
        if heading:
            race = int(heading.group(1))
            continue
        entry = _ENTRY.search(line)
        if not entry or race is None:
            continue
        who, no, names = entry.groups()
        parts = _ALSO.split(names)
        horses = [{"horse_no": int(no), "horse_name": _tidy(parts[0]).upper()}]
        horses += [{"horse_no": int(parts[i]),
                    "horse_name": _tidy(parts[i + 1]).upper()}
                   for i in range(1, len(parts) - 1, 2)]
        out.append({"race_no": race, "speaker": _tidy(who.split(",")[0]),
                    **horses[0], "horses": horses})
    return out


def _closeness(name: str, window: str) -> float:
    """How near a stretch of transcript comes to the horse's name, allowing
    for the recogniser's spacing ("Horse Power") and a letter or two."""
    target, text = _flat(name), _flat(window)
    if not target or not text:
        return 0.0
    if target in text:
        return 1.0
    n = len(target)
    return max(SequenceMatcher(None, target, text[i:i + n]).ratio()
               for i in range(0, max(1, len(text) - n + 1)))


def _found(name: str, window: str) -> bool:
    return _closeness(name, window) >= FOUND_AT


def _named(item: dict, window: str) -> float:
    return max(_closeness(h["horse_name"], window) for h in item["horses"])


def _addressed(text: str, speaker: str) -> bool:
    """The line opens with the interviewee's first name, as the presenter
    opens each interview: "Brenton, you pick up …", "Zack Beauty Show …",
    "L Kingso …" (Lyle), "Carris a full middle runner" (Karis), "Jimmy …"
    (James). A lone "A" or "I" is a word, not an initial."""
    word = _WORD.search(text or "")
    first = (speaker or "").split()
    if not word or not first:
        return False
    w, f = word.group(0).upper(), first[0].upper()
    if len(w) == 1:
        return w == f[0] and w not in "AI"
    if w in _CALLED.get(f, ()):
        return True
    w, f = _HARD_C.sub("K", w), _HARD_C.sub("K", f)
    return w[0] == f[0] and SequenceMatcher(None, w, f).ratio() >= FIRST_NAME


def _marked(seg: dict) -> bool:
    return seg["text"].lstrip().startswith(">>")


def _opens(segs: list[dict], i: int, speaker: str) -> bool:
    """A line a question can open on: the top of the video, a `>>` speaker
    mark, or a line addressing the interviewee — which is where it opens
    when the recogniser missed the mark ("Jamie Lahour returns …" on 4 Oct
    follows Caspar Fownes's last answer with no `>>`)."""
    return i == 0 or _marked(segs[i]) or _addressed(segs[i]["text"], speaker)


def _question(segs: list[dict], i: int) -> str:
    """The opening line and the next few, up to the next speaker mark: the
    horse is named early ("David, you got a stable debut running / for you
    at Happy Valley tomorrow, / winning diamond …"), and a name breaks
    across lines. A name deep in an ANSWER is not an opening — "give / him
    some pressure" comes within a letter or two of THE HEIR."""
    lines = [segs[i]["text"]]
    for s in segs[i + 1:i + QUESTION_LINES]:
        if _marked(s):
            break
        lines.append(s["text"])
    return " ".join(lines)


def _locate(listed: list[dict], segs: list[dict]) -> list[int | None]:
    """The line each interview starts on, or None where it cannot be found."""
    starts: list[int | None] = [None] * len(listed)
    after = 0
    for k, item in enumerate(listed):
        hit = next((i for i in range(after, len(segs))
                    if _opens(segs, i, item["speaker"])
                    and _named(item, _question(segs, i)) >= FOUND_AT), None)
        if hit is not None:
            starts[k], after = hit, hit + 1

    shaped = any(s is not None for s in starts) or (
        listed and segs and _addressed(segs[0]["text"], listed[0]["speaker"]))
    if listed and starts[0] is None and segs and 0 not in starts and shaped:
        # The first interview IS the start of the video. "Zac, … the
        # highest rated horse in the world, Ying Star" is KA YING RISING,
        # and no spelling rule will find it; its place in the index will.
        # That rests on the video being question and answer, so it needs
        # a sign of it: the top addressing the interviewee ("Zac, …"), or
        # another interview found by its horse ("Tory Express" on 14 Oct is
        # Karis on PRESTIGE RICKY, and the rest of that video is found). The
        # international-day video of 13 Dec has neither: it is answers with
        # every question cut, it opens mid-answer ("He lost a bit his form
        # …"), and taken as ARROW EAGLE's it filed six other people's
        # answers under him.
        starts[0] = 0
        listed[0]["found_by"] = OPENS_VIDEO

    for k, item in enumerate(listed):
        if starts[k] is not None:
            continue
        lo = max((s + 1 for s in starts[:k] if s is not None), default=0)
        hi = min((s for s in starts[k + 1:] if s is not None),
                 default=len(segs))
        best = max(((_named(item, _question(segs, i)), -i)
                    for i in range(lo, hi)
                    if _addressed(segs[i]["text"], item["speaker"])),
                   default=None)
        if best and best[0] >= FOUND_LOOSE:
            starts[k] = -best[1]
            item["found_by"] = ADDRESSED
    return starts


def _surname(name: str) -> str:
    """The family name, with an apprentice's claim taken off first: a race
    card writes the rider as "C L Chau (-2)", a results page as "C L Chau"."""
    parts = re.sub(r"\(.*?\)", " ", name or "").split()
    return parts[-1].upper() if parts else ""


def _role(speaker: str, runner: dict | None,
          everyone: list[dict]) -> str | None:
    """jockey or trainer, by surname: the card says 'H Y Yuen (-10)', the
    index says 'Nichola Yuen'. The runner's own connections first; then
    anyone at the meeting, for a jockey interviewed about a horse he has
    since lost."""
    surname = _surname(speaker)
    if not surname:
        return None
    for pool in ([runner] if runner else [], everyone):
        for role in ("jockey", "trainer"):
            if any(_surname(x.get(role) or "") == surname
                   for x in pool if x):
                return role
    return None


def _turns(segs: list[dict]) -> list[list[dict]]:
    turns: list[list[dict]] = []
    for s in segs:
        if s["text"].lstrip().startswith(">>") or not turns:
            turns.append([])
        turns[-1].append(s)
    return turns


# The presenter chains questions with "And …" / "As you say …"; not one of
# the answers in the four interviews measured opens that way. Speech-to-text
# sometimes misses a change of speaker, and a missed `>>` turns the strict
# alternation the wrong way round for the rest of the interview.
_QUESTION_OPENS = re.compile(r"^(and|as)\b", re.I)


def _sides(turns: list[list[dict]]) -> list[tuple[list[dict], bool]]:
    """Each turn, and whether it is the interviewee speaking.

    Question, answer, question, answer — except that a turn where an answer
    is due but which opens like a question IS a question, and the answer is
    then the turn after it.
    """
    out, answer_due = [], False
    for turn in turns:
        text = " ".join(s["text"] for s in turn).lstrip("> ").strip()
        answer = answer_due and not _QUESTION_OPENS.match(text)
        out.append((turn, answer))
        answer_due = not answer
    return out


def _answers(turns: list[list[dict]]) -> list[list[dict]]:
    """The turns that are the interviewee speaking."""
    return [turn for turn, answer in _sides(turns) if answer]


def interview_quotes(rec: dict, runners: list[dict], fetched_at: str
                     ) -> tuple[list[dict], list[dict]]:
    """(quotes, quarantine) for one interview video."""
    url = f"https://www.youtube.com/watch?v={rec['video_id']}"
    segs = rec.get("segments") or []
    listed = index(rec.get("description") or "")
    if not listed:
        return [], [{"source": SOURCE, "race_date": rec["race_date"],
                     "race_no": None, "reason": "unparsed", "url": url,
                     "raw": f"no interview index in the description of "
                            f"{rec.get('title')}", "fetched_at": fetched_at}]

    starts = _locate(listed, segs)
    quotes, held = [], []
    by_no = {(x["race_no"], x["horse_no"]): x for x in runners}

    def hold(item: dict, why: str) -> None:
        held.append({"source": SOURCE, "race_date": rec["race_date"],
                     "race_no": item["race_no"], "reason": "unparsed",
                     "url": url, "fetched_at": fetched_at, "raw": why})

    for k, (item, start) in enumerate(zip(listed, starts)):
        horses = " & ".join(f"#{h['horse_no']} {h['horse_name']}"
                            for h in item["horses"])
        label = f"{item['speaker']} on {horses} (race {item['race_no']})"
        first = item["speaker"].split()[0] if item["speaker"] else "?"
        if start is None:
            hold(item, f"{label}: the horse is not named in any question in "
                       f"the transcript, and no line opens with {first}")
            continue
        end = next((s for s in starts[k + 1:] if s is not None), len(segs))
        limit = segs[start]["t"] + MAX_SECONDS
        runner = by_no.get((item["race_no"], item["horse_no"]))
        role = _role(item["speaker"], runner, runners)
        if role is None:
            hold(item, f"{label}: speaker is no jockey or trainer on this "
                       f"card")
            continue
        on, late = item["horses"][0], 0
        for turn, answer in _sides(_turns(segs[start:end])):
            text = _tidy(" ".join(s["text"] for s in turn)).lstrip("> ")
            # With two horses in one interview, the one the conversation
            # is on: the last of them named by either side.
            named = [h for h in item["horses"] if len(item["horses"]) > 1
                     and _found(h["horse_name"], text)]
            if len(named) == 1:
                on = named[0]
            if not answer or len(text) < MIN_ANSWER:
                continue
            t = turn[0]["t"]
            if t > limit:
                late += 1
                continue
            quotes.append({
                "source": SOURCE, "video_id": rec["video_id"], "t_start": t,
                "url": f"{url}&t={int(t)}s", "race_no": item["race_no"],
                "horse_no": on["horse_no"], "horse_said": on["horse_name"],
                "speaker": item["speaker"], "role": role,
                "caption_kind": "asr", "quote": text, "quote_en": None,
                "topic": None, "stance": None,
                "confidence": item.get("found_by", CONFIDENCE),
                "extracted_by": EXTRACTOR, "fetched_at": fetched_at})
        if late:
            hold(item, f"{label}: {late} answer(s) more than {MAX_SECONDS}s "
                       f"after the interview opened — longer than any "
                       f"interview runs, so not attributed")
    return quotes, held
