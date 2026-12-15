"""Turn stewards' prose into tags. Pure functions — text in, tags out.

The vocabulary below was derived from frequency analysis over 10,852 real
incident texts across 87 meetings, not assumed. The counts in each comment are
the share of texts containing that phrase, at the time of writing.

The most important distinction it encodes is between trouble and routine.
`veterinary` appears in 23.5% of texts and `sampling` in 20%, which makes them
the two most common phrases in the corpus — and both are ordinary post-race
admin. Design brief 07 §2 is explicit that a passed examination is not the same
as a horse barred pending a trial: if everything renders identically the badge
becomes noise and gets ignored. So routine tags carry kind="routine" and the UI
is expected to treat them quietly.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from hkrd.ingest import lane_words

__all__ = ["DERIVE_VERSION", "Tag", "TAG_RULES", "NAMED_VET", "VET_TAGS",
           "VET_CATEGORY", "GATE", "tag_comment", "gate_reads", "shown", "tag_rows"]

DERIVE_VERSION = "tags-1.3"      # 1.1: `disappointing`
#                                  1.2: `no_clear_running`
#                                  1.3: `wide` not read off the gate (the
#                                       models still count it, as gate:wide)

#: A tag read off the gate: written for the models measured with it, never
#: shown (`ingest/lane_words.GATE`).
GATE = lane_words.GATE


@dataclass(frozen=True)
class Tag:
    name: str
    kind: str        # trouble | vet | routine | style | lane
    polarity: int    # +1 excuse (ran better than it looks), -1 negative, 0 neutral
    confidence: float


# (name, kind, polarity, pattern). Ordered roughly by corpus frequency.
TAG_RULES: tuple[tuple[str, str, int, str], ...] = (
    # ── trip trouble: the tags that matter, per design brief 01 ──────────────
    ("bumped",          "trouble", +1, r"\bbump(ed|ing)?\b"),                 # 18.8%
    ("wide",            "trouble", +1, r"\bwide\b|\bdeep\b"),                 # 15.3%
    ("shifted_out",     "trouble",  0, r"\bshifted out\b|\blaid out\b"),      # 14.3%
    ("shifted_in",      "trouble",  0, r"\bshifted in\b|\blaid in\b"),        # 11.7%
    ("steadied",        "trouble", +1, r"\bsteadied\b|\btaken back\b"),       # 10.8%
    ("contact",         "trouble", +1, r"\bmade contact\b|\bcontacted\b"),    # 10.6%
    ("crowded",         "trouble", +1, r"\bcrowded\b|\btightened\b"),         #  8.3%
    ("without_cover",   "trouble", +1, r"\bwithout cover\b|\bno cover\b"),    #  7.7%
    ("held_up",         "trouble",  0, r"\bheld up\b|\brestrained\b"),        #  6.6%
    ("raced_keenly",    "trouble", -1, r"\braced keenly\b|\bover[- ]raced\b"),#  4.7%
    ("checked",         "trouble", +1, r"\bcheck(ed|ing)\b"),                 #  2.9%
    ("eased",           "trouble", -1, r"\beased\b"),                         #  2.6%
    ("hampered",        "trouble", +1, r"\bhamper(ed|ing)\b"),                #  1.8%
    ("short_of_room",   "trouble", +1, r"\bshort of room\b|\bdenied a run\b|"
                                       r"\bno clear run\b"),
    # The stewards' own words for a horse that could not get a run, which
    # `short_of_room` never read: "had (some) difficulty obtaining clear
    # running" (931 texts), "unable to obtain clear run(ning)" (500), "was
    # disappointed for clear running" (333), "did not obtain clear running"
    # (114), and the race call's "no clear running" (294), which `no clear
    # run` misses because \b does not fall inside a word. 2,177 texts on 1,685
    # runs, 561 of which carried no other trouble tag and read as clean on the
    # page -- LUCKY BALERION's on 2026-10-19 was one (measured 16 Nov 2026).
    #
    # A tag of its own, not more `short_of_room`, because `short_of_room` is
    # what the model counts (store/gbm TROUBLE_TAGS) and counting these made
    # it slightly WORSE. Walk-forward 2021-22 to 2025-26, nine seeds averaged
    # into one model: -0.0010 +- 0.0004 a race (t -2.4), which the gate
    # refuses. Their next starts won 125 where the model expected 112 without
    # the count and 115 with it: it lifts the ones that lose as much as the
    # ones that win. Kept apart it is neutral (+0.0003 +- 0.0004). So the page
    # shows the fact, and the model, the Screen and the auto-blackbook read
    # what they were measured on until someone measures this for them.
    #
    # Only the forms that say the run was NOT there: "shifted out to obtain
    # clear running" is the cure, tagged by what was done, and "held up for
    # clear running" is `held_up`'s.
    ("no_clear_running", "trouble", +1, r"\bno clear running\b|"
                                        r"\bdenied (?:for )?(?:a )?(?:clear )?running\b|"
                                        r"\bdenied (?:for )?(?:a )?clear run\b|"
                                        r"\bdisappointed for (?:a |this |that )?(?:clear )?"
                                        r"run(?:ning)?\b|"
                                        r"(?:\b(?:difficulty|trouble)(?: in| to)?|"
                                        r"\b(?:difficult|unable|failed|not able|not being able)"
                                        r" to|\b(?:could|did|had|has)(?: not|n't|n’t))"
                                        r" (?:obtain|secur|find|get|establish)\w*"
                                        r" (?:a )?clear run(?:ning)?\b"),
    # Start descriptors. HKJC phrases these several ways and they were the
    # largest genuine gap in the first pass: "Jumped awkwardly" (61),
    # "Slow to begin" (48) and "Jumped only fairly" (209) all went untagged.
    ("awkwardly_away",  "trouble", +1, r"\bawkwardly away\b|\bslowly away\b|"
                                       r"\bbegan awkwardly\b|\bjumped awkwardly\b|"
                                       r"\bslow to begin\b|\blost ground (at the )?start\b"),
    ("jumped_fairly",   "trouble",  0, r"\bjumped only fairly\b|\bbegan only fairly\b"),
    ("stumbled",        "trouble", +1, r"\bstumbl(ed|ing)\b|\bclipped heels\b"),
    ("greenly",         "trouble",  0, r"\braced greenly\b|\bgreen\b"),
    ("weakened",        "trouble", -1, r"\bweakened\b|\bone[- ]paced\b"),
    # The stewards' own verdict that a run was below the horse's form, and the
    # one they question the rider about: "could offer no explanation for the
    # horse's disappointing performance", "did not respond to his riding and
    # was disappointing". 405 of 19,102 incident texts (2.1%). It had no tag,
    # so a run whose only other note was the routine examination that follows
    # it -- which is most of them -- read as a clean trip on every page, when
    # it is the one run in the row the stewards stopped to ask about.
    ("disappointing",   "trouble", -1, r"\bdisappointing\b"),

    # ── routine: common, and deliberately not trouble ────────────────────────
    ("sampling",        "routine",  0, r"\bsent for sampling\b|\bsampling\b"), # 20.0%
    # The house phrasing is "did not show any significant findings", not the
    # "no abnormalities" the first pass assumed -- which left 794 routine vet
    # notes untagged and indistinguishable from a real finding.
    ("vet_routine",     "routine",  0, r"\bveterinar\w+ (examination|inspection)\b"
                                       r"(?=.*\b(did not show|no significant|"
                                       r"no abnormalit\w+|passed)\b)"),
    ("no_report",       "routine",  0, r"^\s*no report\.?\s*$"),
    # ── veterinary findings, named ───────────────────────────────────────────
    #
    # THERE IS NO VET SCRAPE IN THE ARCHIVE — `vet_records` holds zero rows —
    # so every piece of veterinary information the dashboard has comes from
    # the stewards' text, and until now it arrived as one undifferentiated
    # `vet_finding`. "Bled from both nostrils" and "lame in its left fore" are
    # not the same fact about a horse and must not render as the same badge.
    #
    # Frequencies below are over the 10,775 incident texts in the archive.
    # Each is checked against the routine rule above: a passed examination
    # never matches any of these.
    ("bled",            "vet",     -1, r"\bbled\b|\bepistaxis\b|"
                                       r"blood in (the |its |the horse.s )?trachea"),  # 1.7%
    ("roarer",          "vet",     -1, r'"?\broarer\b|\brespiratory noise\b|'
                                       r"\bmaking a noise\b"),                 # 1.0%
    ("lame_fore",       "vet",     -1, r"lame[^.;]{0,30}\b(fore|front)\b"),    # 0.9%
    ("lame_hind",       "vet",     -1, r"lame[^.;]{0,30}\bhind\b"),            # 0.2%
    ("arrhythmia",      "vet",     -1, r"irregular heart|\barrhythmi\w+|"
                                       r"\bheart (rhythm|rate)\b"),            # 0.3%
    ("mucus",           "vet",     -1, r"\bmucus\b"),                          # 0.1%
    ("barred",          "vet",     -1, r"\bbarred\b|not be permitted to race|"
                                       r"\bstood down\b"),                     # 0.1%
    # The catch-all stays, for a finding none of the above names. It is what
    # tells you the vocabulary has a gap rather than the horse being fine.
    ("vet_finding",     "vet",     -1, r"\bveterinar\w+\b(?!.*no abnormalit)"
                                       r".*\b(bled|bleeding|lame|injur\w+|"
                                       r"cardiac|fractur\w+|barred)\b"),
)

_COMPILED = tuple((n, k, p, re.compile(pat, re.I)) for n, k, p, pat in TAG_RULES)

# The rules that read a lane, and so are read with the gate and "inside 200M"
# blanked out (`ingest/lane_words`, the trip table's own pattern). "Taken back
# from a wide draw, raced at rear on rail" is a rail trip; read whole it was
# `wide`, and the model counts `wide`. Measured on Fly's copy of 7 Dec: 3,282
# of the 31,962 runs it counted as wide (10.3%) said "wide" only about the
# gate, or in "to avoid being caught wide" (found by the race reconstructions
# of 15 Dec 2026). Only `wide`: no other rule's words are in the pattern. The
# models still count those, as `gate:wide` (`gate_reads`): fitted without
# them, the fundamental model was no better (docs/gbm.md).
_LANE_RULES = frozenset({"wide"})

# The findings the vocabulary can name. `vet_finding` is the fallback for one
# it cannot, which is what tells you the vocabulary has a gap rather than the
# horse being fine.
#: Every tag of kind "vet", named and catch-all. The one list a page or a
#: query asks "is this a veterinary finding?" — `NAMED_VET` is the subset that
#: says WHAT was found, and `vet_finding` is the one that only says a finding
#: was made. `vet_routine` is deliberately absent: a passed examination is on
#: nearly every runner and is not a finding.
VET_TAGS = frozenset({"bled", "roarer", "lame_fore", "lame_hind",
                      "arrhythmia", "mucus", "barred", "vet_finding"})

NAMED_VET = frozenset({"bled", "roarer", "lame_fore", "lame_hind",
                       "arrhythmia", "mucus", "barred"})

#: A tag, expressed in the vocabulary HKJC's own veterinary page uses.
#:
#: There are two independent records of the same fact and they do not overlap:
#: the stewards' text, which these tags parse and which covers the archive, and
#: the veterinary page in `vet_records`, which is scraped per meeting. Measured
#: on the current database, 60 of the 100 vet-page findings that land on an
#: archived run carry NO vet tag, because the stewards wrote about the run and
#: not about the horse. TYCOON RESOURCES on 2026-07-01 is one of them: the
#: comment says "dropped away quickly in home straight" and the cardiac finding
#: is only on the vet page.
#:
#: So anything reading "was this run compromised" has to read both, and the two
#: must answer in one vocabulary rather than two. This is that mapping; the vet
#: page's own categories pass through unchanged.
VET_CATEGORY: dict[str, str] = {
    "arrhythmia": "CARDIAC",
    "bled": "RESPIRATORY",
    "roarer": "RESPIRATORY",
    "mucus": "RESPIRATORY",
    "lame_fore": "PHYSICAL",
    "lame_hind": "PHYSICAL",
    "barred": "BARRED",
    "vet_finding": "UNKNOWN",
}


def tag_comment(text: str | None) -> tuple[Tag, ...]:
    """Tags present in one stewards' comment.

    Confidence is deliberately coarse — these are regex matches over human
    prose, not a model. A flat 0.9 for a direct phrase match says "the words are
    there", which is all that is being claimed.
    """
    if not text or not text.strip():
        return ()
    found: list[Tag] = []
    lane_text = lane_words.strip(text)
    for name, kind, polarity, pattern in _COMPILED:
        if pattern.search(lane_text if name in _LANE_RULES else text):
            found.append(Tag(name=name, kind=kind, polarity=polarity, confidence=0.9))
    names = {t.name for t in found}
    # A significant vet finding supersedes the routine tag on the same text: a
    # horse that bled did not merely pass an examination.
    if any(t.kind == "vet" for t in found):
        found = [t for t in found if t.name != "vet_routine"]
    # And the catch-all only speaks when nothing more precise did. Emitting
    # `vet_finding` beside `lame_fore` says the same thing twice and makes the
    # row look like two findings.
    if names & NAMED_VET:
        found = [t for t in found if t.name != "vet_finding"]
    return tuple(found)


def gate_reads(text: str | None) -> frozenset[str]:
    """The lane rules this text matches only through the gate or the distance
    to the post: what the reading before tags-1.3 tagged and `tag_comment` no
    longer does. Written as `GATE` + name for the models measured with it
    (`ingest/lane_words`), never shown."""
    if not text or not text.strip():
        return frozenset()
    lane_text = lane_words.strip(text)
    return frozenset(name for name, _, _, pattern in _COMPILED
                     if name in _LANE_RULES and pattern.search(text)
                     and not pattern.search(lane_text))


def shown(tag: str) -> bool:
    """May a page show this tag? Not one read off the gate (`GATE`): that one is
    the models' alone."""
    return not tag.startswith(GATE)


def tag_rows(comments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """runner_tags rows from runner_comments rows.

    Input rows need race_date, race_no, horse_no, comment_text.
    """
    out: list[dict[str, Any]] = []
    for c in comments:
        for tag in tag_comment(c.get("comment_text")):
            out.append({
                "race_date": c.get("race_date"), "race_no": c.get("race_no"),
                "horse_no": c.get("horse_no"), "tag": tag.name,
                "confidence": tag.confidence,
            })
    return out
