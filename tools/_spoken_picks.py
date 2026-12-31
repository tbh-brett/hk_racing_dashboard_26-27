"""Four picks out of the way a presenter reads them aloud.

Racing To Win closes every race by naming four horses and reading their
numbers: "Yeah, we'll go with Ace Eagle … 4 14 2 1." Two things are therefore
said about the same four horses, the NAMES and the NUMBERS, and speech-to-text
bends each of them differently:

    "1 1954. That is the first"        1-9-5-4, the first number said twice
    "28 11 and three eachway playing"  2-8-11-3, and the sentence runs on
    "135 … 1 196 and two for a Paul"   1-9-6-2; the 135 is a weight
    "1 11, 10 and five."               1-11-10-5, not 11-10-5

Reading the numbers alone got 24 of this season's first 324 races wrong and
missed another 75 (measured 2026-12-31 against every race read by eye),
because a run of digits usually reads more than one way and the old rule took
the longest, or the last. So here
every way the numbers can be read is a candidate, and the names decide: a
candidate is only as good as how clearly its own four horses were named, in
its own order, just before the numbers. Where no candidate stands clear, or
the numbers and the names disagree, nothing is returned and the caller holds
the race. Nothing is guessed. On the same 33 previews this reads 301 races of
325 right, none wrong, and holds 24; it was tuned on them, so new previews are
the test.
"""
from __future__ import annotations

import re
from bisect import bisect_left
from difflib import SequenceMatcher
from itertools import combinations, permutations

import _scan

__all__ = ["PICKS", "number_runs", "readings", "read"]

PICKS = 4                   # the show has never picked any other number
STRETCH = 60.0              # seconds of talk before the numbers that name them
NAMED = 0.72                # a horse heard this well was named
SURE = 1.45                 # the least a reading must score to be believed
CLEAR = 0.20                # how far the best reading must stand clear
_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
          "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
          "twelve": 12, "thirteen": 13, "fourteen": 14}
# What the recogniser writes for a number in the middle of a run of them.
# Only ever read as one beside a number that is certain.
_SOUNDS = {"to": 2, "too": 2, "for": 4, "it": 8, "ate": 8, "n": 9, "won": 1}
_TOKEN = re.compile(r"\d+|[A-Za-z']+|[.!?](?=\s|$)")
_JOIN = {"and", "then"}
_UNIT = re.compile(r"\s*(?:m|met(?:er|re)s?|lbs?|pounds?|rating|to 1)\b", re.I)
_GO_WITH = re.compile(r"\b(?:go(?:ing|ne)?|went|stick(?:ing)?|stay)\b"
                      r"(?: \w+){0,3}? (?:with|for) ([^.!?]{0,60})", re.I)
_ON_TOP = re.compile(r"\bon top\b", re.I)
_TO_BEAT = re.compile(r"\bto beat\b", re.I)


def _sure(tok: str) -> bool:
    return tok.isdigit() or tok.lower() in _WORDS


def number_runs(text: str) -> list[tuple[list[str], int, int]]:
    """Every run of spoken numbers: (tokens, where it starts, where it ends).

    A run is broken by a word or by the end of a sentence, and unlike a
    sentence-final rule it is found wherever it falls: the recogniser often
    runs the numbers straight into what is said next.
    """
    toks = [(m.group(), m.start(), m.end()) for m in _TOKEN.finditer(text)]
    runs, i = [], 0
    while i < len(toks):
        if not _sure(toks[i][0]):
            i += 1
            continue
        run, end, j = [toks[i][0]], toks[i][2], i + 1
        while j < len(toks):
            tok = toks[j][0]
            if _sure(tok) or tok.lower() in _SOUNDS:
                run.append(tok)
                end = toks[j][2]
            elif tok.lower() not in _JOIN:
                break
            j += 1
        if not _UNIT.match(text, end):
            runs.append((run, toks[i][1], end))
        i = j
    return runs


def readings(tokens: list[str], field: set[int]) -> dict[tuple[int, ...], int]:
    """Every way the tokens read as four different runners -> its cost.

    Cost 0 uses everything that was said; each token left off costs one. The run may open on the tail of a horse's name ("Rainbow 7 2483"),
    on the first pick said twice ("1 1954"), or close on a word that only
    sounds like a number ("7 4 1 and 9 to beat").
    """
    out: dict[tuple[int, ...], int] = {}

    def walk(toks: list[str], acc: tuple[int, ...], cost: int) -> None:
        if len(acc) > PICKS:
            return
        if not toks:
            if len(acc) == PICKS:
                out[acc] = min(cost, out.get(acc, cost))
            return
        tok, rest = toks[0], toks[1:]
        if not tok.isdigit():
            low = tok.lower()
            n = _WORDS.get(low) or _SOUNDS[low]
            if n in field and n not in acc:
                walk(rest, (*acc, n), cost)
            return

        def cut(digits: str, got: tuple[int, ...]) -> None:
            if not digits:
                walk(rest, got, cost)
                return
            for size in (1, 2):
                if len(digits) >= size and digits[0] != "0":
                    n = int(digits[:size])
                    if n in field and n not in got:
                        cut(digits[size:], (*got, n))
        cut(tok, acc)

    for a in range(len(tokens)):
        for b in range(len(tokens), a, -1):
            # A number said last was said as a pick. Only a word that merely
            # sounds like one ("... and 9 to beat") can be left off the end.
            if not any(_sure(t) for t in tokens[b:]):
                walk(tokens[a:b], (), a + len(tokens) - b)
    return out


class _Talk:
    """The closing talk as words, and how well each runner's name is heard at
    each of them. Compared once per race, then asked about any part of it."""

    def __init__(self, text: str, field: list[dict]) -> None:
        self.pos, words = [], []
        for m in re.finditer(r"\S+", text):
            flat = _scan.flatten(m.group())
            if flat:
                self.pos.append(m.start())
                words.append(flat)
        self.at = {x["horse_no"]: self._match(x["horse_name"], words)
                   for x in field}

    @staticmethod
    def _match(name: str, words: list[str]) -> list[float]:
        target = _scan.flatten(name)
        span = max(1, len(name.split()))
        m = SequenceMatcher(None, "", target)
        out = []
        for i in range(len(words)):
            best = 0.45                 # below this it is only noise
            for k in range(max(1, span - 1), span + 3):
                phrase = "".join(words[i:i + k])
                short, long = sorted((len(phrase), len(target)))
                if i + k > len(words) or 2 * short / (short + long) <= best:
                    continue
                m.set_seq1(phrase)
                if m.quick_ratio() > best:
                    best = max(best, m.ratio())
            out.append(best)
        return out

    def heard(self, start: int, end: int) -> dict[int, tuple[float, int]]:
        """horse_no -> (how well it was heard between two points of the text,
        the word it starts at: the last time it was said that well, since the
        verdict comes after the replays)."""
        lo, hi = bisect_left(self.pos, start), bisect_left(self.pos, end)
        return {n: max(((s, i) for i, s in enumerate(at[lo:hi], lo)),
                       default=(0.0, -1)) for n, at in self.at.items()}


def _near_miss(tokens: list[str], named: list[int]) -> set[tuple[int, ...]]:
    """Four named horses whose numbers are one digit away from what was heard.

    "4846" for 4-8-14-6 and "312 and six" for 3-12-2-6: the recogniser drops
    a digit it hears twice. "101 13 two and five" for 10-13-2-5: or adds one.
    Only horses clearly named are offered, so the numbers here confirm the
    names rather than find them.
    """
    said = "".join(t if t.isdigit() else str(_WORDS.get(t.lower())
                                             or _SOUNDS[t.lower()])
                   for t in tokens)
    # A 0 that does not follow a 1 is a distance (1650) and never a pick.
    if not 3 <= len(said) <= 8 or re.search(r"(?<!1)0", said):
        return set()
    out = set()
    for order in permutations(named, PICKS):
        full = "".join(map(str, order))
        if _one_digit_short(full, said) or _one_digit_short(said, full):
            out.add(order)
    return out


def _one_digit_short(full: str, said: str) -> bool:
    return len(full) == len(said) + 1 and any(
        full[:i] + full[i + 1:] == said for i in range(len(full)))


def _score(order: tuple[int, ...], cost: float,
           heard: dict[int, tuple[float, int]], top: set[int]) -> float:
    """How clearly this reading's own horses were named, in its own order."""
    named = sum(min(1.0, max(0.0, (heard[n][0] - 0.5) / 0.4))
                for n in order) / PICKS
    at = [heard[n][1] for n in order if heard[n][0] >= NAMED]
    pairs = list(combinations(at, 2))
    in_order = sum(a < b for a, b in pairs) / len(pairs) if pairs else 0.0
    return (2 * named + 0.5 * in_order + 0.2 * (in_order == 1.0) + 0.3 * (order[0] in top) - cost)


def _named_on_top(text: str, a: int, since: int, end: int, talk: _Talk
                  ) -> set[int]:
    """The horses put on top in so many words: "go with X", "X on top", and
    the line after the numbers, "Paul with X to win race five"."""
    bits = [(m.start(1), m.end(1)) for m in _GO_WITH.finditer(text, since, a)]
    bits += [(max(since, m.start() - 60), m.end() + 40)
             for m in _ON_TOP.finditer(text, since, a)]
    bits.append((end, end + 160))
    out = set()
    for lo, hi in bits:
        beat = _TO_BEAT.search(text, lo, hi)
        best, no = max((h[0], n) for n, h in
                       talk.heard(lo, beat.start() if beat else hi).items())
        if best >= 0.8:
            out.add(no)
    return out


def read(lines: list[dict], field: list[dict], *, window: float
         ) -> tuple[list[int] | None, float | None, str]:
    """(the four picks in order, when the numbers were read, why not if not)."""
    if not lines:
        return None, None, "nothing was said"
    end = lines[-1]["t"]
    text, starts = "", []
    for ln in lines:
        starts.append((len(text), ln["t"]))
        text += ln["text"] + " "

    numbers = {x["horse_no"] for x in field}
    talk = _Talk(text, field)
    scored: dict[tuple[int, ...], tuple[float, float, float, bool]] = {}
    for tokens, a, b in number_runs(text):
        t = max(s for p, s in starts if p <= a)
        if end - t > window or len("".join(tokens)) < 3:
            continue
        since = next(p for p, s in starts if t - s <= STRETCH)
        heard = talk.heard(since, a)
        options = {o: 0.1 * c for o, c in readings(tokens, numbers).items()}
        named = [n for n, (s, _) in heard.items() if s >= NAMED]
        if not any(c == 0 and set(o) <= set(named) for o, c in options.items()):
            for order in _near_miss(tokens, named):
                options.setdefault(order, 0.35)
        if not options:
            continue
        top = _named_on_top(text, a, since, b, talk)
        for order, cost in options.items():
            s = _score(order, cost, heard, top)
            if order not in scored or s > scored[order][0]:
                # The first number is a horse nobody was heard to name, and a
                # horse outside the four was put on top in words: 20 Dec race 1
                # reads "10 6 7 4 … Saint Jose Patch to win", who is number 2.
                clash = (bool(top) and not top & set(order)
                         and heard[order[0]][0] < NAMED)
                scored[order] = (s, t, min(heard[n][0] for n in order), clash)
    if not scored:
        return None, None, "no selection numbers in the chapter's closing minutes"
    ranked = sorted(scored.items(), key=lambda kv: -kv[1][0])
    order, (score, t, least, clash) = ranked[0]
    gap = score - ranked[1][1][0] if len(ranked) > 1 else score
    said = "-".join(map(str, order))
    if score < SURE:
        return None, None, (f"the numbers read best as {said}, but those are "
                            f"not the horses named (least clear {least:.2f})")
    if clash:
        return None, None, (f"the numbers read {said}, but another horse was "
                            f"named on top")
    if gap < CLEAR:
        other = "-".join(map(str, ranked[1][0]))
        return None, None, f"could be {said} or {other}: not clear which"
    return list(order), t, ""
