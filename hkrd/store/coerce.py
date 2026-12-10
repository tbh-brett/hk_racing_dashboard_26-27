"""Type coercion. Every value is coerced HERE, on the way in — never at read time.

The old system scattered `try: float(x) except: pass` across the codebase, so the
same field parsed differently depending on which loader reached it first. One
parser per field, used by every writer, is what makes that class of bug
impossible.

Formats below were enumerated from all 21,423 legacy rows, not assumed.
"""
from __future__ import annotations

import re
from datetime import date, datetime

__all__ = [
    "CoerceError", "parse_lbw", "format_lbw", "parse_finish_time", "to_place",
    "to_odds", "to_date", "to_int", "to_real", "parse_section_times",
    "parse_running_positions", "parse_gear", "to_race_class", "RACE_CLASSES",
]


class CoerceError(ValueError):
    """A value could not be parsed and no documented sentinel covers it.

    Raised rather than returning None so a scraper format change surfaces on the
    row that broke, naming the field and value.
    """


# ── beaten lengths ────────────────────────────────────────────────────────────
#
# 79.1% of legacy `lbw` values are NOT plain numbers — 13,126 are mixed
# fractions like '3-1/4', 990 are bare fractions like '1/2', and 780 are
# short-margin codes. `pd.to_numeric` turns every one of them into NaN, which is
# why margin analysis silently biased toward whole numbers and why fitting
# seconds-per-length on the broken parse gave 0.11 instead of 0.139.

# Standard racing margins, in lengths. Below a length the sport names margins
# rather than measuring them.
_MARGIN_CODES: dict[str, float] = {
    "NOSE": 0.05,
    "SH": 0.10,   # short head
    "SHD": 0.10,  # short head, alternate spelling
    "HD": 0.20,   # head
    "N": 0.30,    # neck
    "NK": 0.30,   # neck, alternate spelling
    "SN": 0.30,   # short neck
    "DH": 0.00,   # dead heat with the horse ahead: no margin between them
}

# The winner, or a margin that was never measured.
_NO_MARGIN = {"-", "--", "---", ""}

# 'ML' appears twice in the legacy data, both on last-placed finishers with
# valid times: a real but unmeasured large margin. Recorded as unknown (NULL)
# rather than invented, and kept distinct from a parse failure.
_UNMEASURED = {"ML", "DIST", "DISTANCED"}

_MIXED = re.compile(r"^(\d+)-(\d+)/(\d+)$")   # 3-1/4
_FRACTION = re.compile(r"^(\d+)/(\d+)$")      # 1/2


def parse_lbw(token: object) -> float | None:
    """Beaten lengths. Returns None for winners and unmeasured margins.

    >>> parse_lbw("3-1/4"), parse_lbw("1/2"), parse_lbw("HD"), parse_lbw("-")
    (3.25, 0.5, 0.2, None)
    """
    if token is None:
        return None
    s = str(token).strip()
    if s in _NO_MARGIN:
        return None
    upper = s.upper()
    if upper in _UNMEASURED:
        return None
    if upper in _MARGIN_CODES:
        return _MARGIN_CODES[upper]

    # A DASH IN FRONT OF A MARGIN IS AN AMENDED RESULT, not a margin.
    # 2022-01-09 ST race 2: METRO WARRIOR is placed FIRST with "-SH", a slower
    # time than the horse below it (0:56.34 against 0:56.33) and a running
    # position of 2 at the last call, while ALCARI in second carries the "---"
    # that every other winner on the card carries. The stewards reversed the
    # placings on a protest; HKJC amended the Pla. column and left the
    # on-track markers alone, so the official winner's cell reads "a short head
    # behind the horse that crossed first".
    #
    # That is not lengths-behind-the-winner, which is the only thing this
    # column means, and it is not zero either. It is recorded as unknown the
    # same way ML and DIST are -- a real margin with nowhere truthful to go --
    # rather than invented as 0.10, which would put a beaten margin on a horse
    # that officially won and break the invariant every reader of this column
    # relies on. Raising instead cost the whole meeting: eleven races and 130
    # runners were dropped over one cell, which is precisely the "a missing
    # minor input must never void a whole result" rule.
    if upper.startswith("-") and upper.lstrip("-") in _MARGIN_CODES:
        return None

    if m := _MIXED.match(s):
        whole, num, den = (int(g) for g in m.groups())
        if den == 0:
            raise CoerceError(f"lbw: zero denominator in {token!r}")
        return whole + num / den
    if m := _FRACTION.match(s):
        num, den = (int(g) for g in m.groups())
        if den == 0:
            raise CoerceError(f"lbw: zero denominator in {token!r}")
        return num / den
    try:
        return float(s)
    except ValueError:
        raise CoerceError(f"lbw: unrecognised margin {token!r}") from None


# The way back, for a reader outside this system that wants the margin as HKJC
# prints it (the fund API). One table, both directions: a code added above is
# a code written back here. Where two codes share a value (SH and SHD, N and NK
# and SN) the first one listed is the one HKJC prints today.
_CODE_FOR: dict[float, str] = {}
for _code, _value in _MARGIN_CODES.items():
    if _value > 0:
        _CODE_FOR.setdefault(_value, _code)
_QUARTERS = {1: "1/4", 2: "1/2", 3: "3/4"}


def format_lbw(value: float | None) -> str | None:
    """Lengths behind the winner as HKJC writes them: the inverse of parse_lbw.

    None stays None (a winner, or a margin that was never measured).

    >>> format_lbw(3.25), format_lbw(0.5), format_lbw(0.3), format_lbw(4.0)
    ('3-1/4', '1/2', 'N', '4')
    """
    if value is None:
        return None
    for known, code in _CODE_FOR.items():
        if abs(value - known) < 1e-9:
            return code
    quarters = round(value * 4)
    if abs(quarters - value * 4) > 1e-9:
        return f"{value:g}"            # not a quarter: say what is stored
    whole, part = divmod(quarters, 4)
    if not part:
        return str(whole)
    return f"{whole}-{_QUARTERS[part]}" if whole else _QUARTERS[part]


# ── finish time ───────────────────────────────────────────────────────────────

_MMSS = re.compile(r"^(\d+):(\d{1,2})(?:\.(\d+))?$")          # 1:49.23
_MMSS_DOTS = re.compile(r"^(\d+)\.(\d{2})\.(\d{1,2})$")       # 1.49.23 (trials)


def parse_finish_time(token: object) -> float | None:
    """Race time in seconds. Accepts '1:49.23', '1.49.23' and '109.23'."""
    if token is None:
        return None
    s = str(token).strip()
    if s in _NO_MARGIN:
        return None
    if m := _MMSS.match(s):
        mins, secs, frac = m.group(1), m.group(2), m.group(3) or "0"
        return int(mins) * 60 + int(secs) + float(f"0.{frac}")
    if m := _MMSS_DOTS.match(s):
        mins, secs, frac = m.groups()
        return int(mins) * 60 + int(secs) + float(f"0.{frac}")
    try:
        return float(s)
    except ValueError:
        raise CoerceError(f"finish_time: unrecognised time {token!r}") from None


# ── finishing position ────────────────────────────────────────────────────────
#
# `place` is not an integer column in practice. The legacy data carries 187 'WV'
# (withdrawn/vet), 63 'WV-A', 12 'UR' (unseated rider), 12 'PU' (pulled up), and
# 76 dead heats written as '8 DH'. Coercing this with pd.to_numeric would drop
# every one of them, including the dead heats, which ARE placings.

# Every non-numeric code present in the legacy data, with counts at the time of
# writing. Withdrawn (WV/WX) dominates; the rest are in-running failures.
_NON_FINISHER = {
    "WV",     # 187  withdrawn, veterinary
    "WV-A",   #  63
    "UR",     #  12  unseated rider
    "PU",     #  12  pulled up
    "WX-A",   #   7  withdrawn
    "FE",     #   7  fell
    "DNF",    #   5  did not finish
    "WX",     #   3
    "WXNR",   #   3  withdrawn, not run
    "TNP",    #   2  took no part
    "DISQ",   #   1  disqualified
}
_DEAD_HEAT = re.compile(r"^(\d+)\s*DH$", re.IGNORECASE)


def to_place(token: object) -> tuple[int | None, str | None, bool]:
    """Returns (place, raw_code, dead_heat).

    A non-finisher yields (None, 'WV', False) — the reason is preserved rather
    than flattened to NULL, because "withdrawn" and "ran but unplaced" are
    different facts.
    """
    if token is None:
        return None, None, False
    s = str(token).strip()
    if not s:
        return None, None, False
    if m := _DEAD_HEAT.match(s):
        return int(m.group(1)), s, True
    upper = s.upper()
    if upper in _NON_FINISHER:
        return None, upper, False
    try:
        return int(s), None, False
    except ValueError:
        raise CoerceError(f"place: unrecognised value {token!r}") from None


# ── odds, ints, dates ─────────────────────────────────────────────────────────

def to_odds(token: object) -> float | None:
    """Decimal odds. '---' means no price was offered (scratched, or pre-market)."""
    if token is None:
        return None
    s = str(token).strip()
    if s in _NO_MARGIN:
        return None
    try:
        v = float(s)
    except ValueError:
        raise CoerceError(f"odds: unrecognised value {token!r}") from None
    if v <= 0:
        raise CoerceError(f"odds: non-positive value {token!r}")
    return v


def to_int(token: object, *, field: str = "value") -> int | None:
    if token is None:
        return None
    s = str(token).strip()
    if s in _NO_MARGIN:
        return None
    try:
        return int(float(s))
    except ValueError:
        raise CoerceError(f"{field}: expected an integer, got {token!r}") from None


def to_real(token: object, *, field: str = "value") -> float | None:
    """A measured quantity: a wind speed, a rainfall, a going reading.

    Blank or a run of dashes is no reading, which is not zero. Anything else
    that is not a finite number raises, naming the field -- and so does a
    boolean, which `float()` would quietly read as 1.0.
    """
    if token is None:
        return None
    if isinstance(token, bool):
        raise CoerceError(f"{field}: a flag is not a reading: {token!r}")
    s = str(token).strip()
    if not s or is_absent(s):
        return None
    try:
        v = float(s)
    except ValueError:
        raise CoerceError(f"{field}: expected a number, got {token!r}") from None
    if v != v or v in (float("inf"), float("-inf")):
        raise CoerceError(f"{field}: not a finite number {token!r}")
    return v


_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%Y%m%d", "%d %b %Y", "%d/%m/%y")


def to_date(token: object) -> str | None:
    """Normalise to YYYY-MM-DD. Dates are stored as TEXT in that one format."""
    if token is None:
        return None
    if isinstance(token, datetime):
        return token.date().isoformat()
    if isinstance(token, date):
        return token.isoformat()
    s = str(token).strip()
    if not s:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    raise CoerceError(f"date: unrecognised format {token!r}")


# ── sectionals ────────────────────────────────────────────────────────────────

def parse_section_times(token: object) -> tuple[float, ...]:
    """'24.97; 22.82; 23.62; ; ' -> (24.97, 22.82, 23.62).

    Trailing empty fields are normal — HKJC pads to a fixed column count.
    """
    if token is None or is_absent(token):
        return ()
    out: list[float] = []
    for part in str(token).split(";"):
        p = part.strip()
        if not p or is_absent(p):
            continue
        try:
            out.append(float(p))
        except ValueError:
            raise CoerceError(f"section_times: bad split {p!r} in {token!r}") from None
    return tuple(out)


# HKJC writes a run of dashes where a value does not apply — `---` for the
# finishing time, running positions and section times of a horse that was
# withdrawn, `--` for a horse carrying no gear. It is a real answer meaning
# "there is none", and it is not a malformed number.
#
# 2026-09-06 ST race 7 is what this cost: INVINCIBLE SHIELD was withdrawn by
# the vet at the start (`WV-A`), so its running positions came back as `---`,
# `parse_running_positions` raised, and the CoerceError took down the whole
# derive pass — pace, ET, SARR and tags, for the entire archive, over one
# horse that did not run.
_ABSENT = re.compile(r"^-+$")


def is_absent(token: object) -> bool:
    """True for HKJC's not-applicable marker: a token that is only dashes --
    and for a float NaN, which is how pandas spells a missing cell.

    The NaN case is not HKJC's: it is a row read into a DataFrame and handed
    back. On a Happy Valley night the 22:45 run scores the card while part of
    it has results and part has not, and a runner with no positions arrived
    here as NaN, was read as the text "nan", and failed the whole SARR step:
    "bad position 'nan' in nan", on 4 Nov, 11 Nov and 9 Dec 2026. A missing
    value is missing however it is spelt."""
    if isinstance(token, float) and token != token:      # NaN is never equal to itself
        return True
    return bool(_ABSENT.match(str(token if token is not None else "").strip()))


# The comments-on-running endpoint answers this sentence, for every runner, for
# as long as the stewards' comments are unpublished. It is the same kind of
# thing as a row of dashes: a marker meaning "there is none", not a comment.
#
# It is STORED rather than discarded, so the record shows HKJC was asked and
# answered "not yet" -- and the real text replaces it on the same key when the
# race is written up, which is DAYS after the meeting, not with the result.
# It is never DISPLAYED (`query/race`, `query/results`), and it never counts
# as a comment: `jobs/nightly` asks for the comments until real text is here,
# and `jobs/scrape_corunning.published` is how it tells the two apart.
NO_COMMENT_PREFIX = "No Comments on Running"


def is_no_comment(text: object) -> bool:
    """True for HKJC's "nothing published yet" comment placeholder."""
    return str(text or "").strip().startswith(NO_COMMENT_PREFIX)


def parse_running_positions(token: object) -> tuple[int, ...]:
    """'10 9 6 3 2' or '4; 4; 4; 1' -> (10, 9, 6, 3, 2).

    Both separators appear in the legacy data because the same fact was stored
    twice, in two shapes, and one copy silently died in May 2026. One
    representation is stored from here on.
    """
    if token is None or is_absent(token):
        return ()
    out: list[int] = []
    for part in re.split(r"[;\s]+", str(token).strip()):
        if not part:
            continue
        try:
            out.append(int(part))
        except ValueError:
            raise CoerceError(
                f"running_positions: bad position {part!r} in {token!r}"
            ) from None
    return tuple(out)


# ── gear ──────────────────────────────────────────────────────────────────────
#
# The card writes "--" where a horse carries no gear: 2,552 of 19,868 runs in
# the archive. Stored verbatim it becomes a piece of gear NAMED "--", and
# everything downstream that compares one run's gear against the run before it
# then reports gear applied on the run that has none, and gear removed on the
# run after. Design note 03 §3 calls first-time gear "one of the more reliable
# public signals bettors watch for", and a false one is worse than none.
#
# Only a WHOLE token is a placeholder. A trailing hyphen inside a real code is
# meaningful — "CP-", "B-" and "E-" are the cheekpiece, blinker and ear-muff
# codes with the piece removed — so nothing is ever stripped from a token that
# has other characters in it.
# Enumerated from the archive, not imagined: of 815 distinct gear strings on
# 19,868 runs, "--" is the only placeholder that occurs. The other three are
# its family, carried over from `_NO_MARGIN` above, and cost nothing.
_NO_GEAR = {"-", "--", "---", ""}


def parse_gear(token: object) -> str | None:
    """A gear string with the card's placeholders removed, or None for no gear.

    Returns None rather than "" so the column reads the same as a genuinely
    absent value, and every page's `gear || DASH` prints a dash without having
    to know what the card writes.
    """
    if token is None:
        return None
    pieces = [p.strip() for p in str(token).split("/")]
    kept = [p for p in pieces if p.upper() not in _NO_GEAR]
    return "/".join(kept) or None


# ── race class ────────────────────────────────────────────────────────────────
#
# HKJC writes a race's class five ways, and the two parsers each understood
# one or two of them. Measured on the archive on 2026-09-24: 196 races had NO
# class (every Group race, the 4-year-old series and every restricted race,
# because the results page says "Group Three" in words and "Class 3
# (Restricted) - 1600M" with a bracket the pattern did not allow), 70 more
# held the legacy "0", and the racecard read "Group 1" off the site's
# navigation menu for a Group 3 on 27 Sep 2026.
#
#     Class 4 - 1200M - (60-40)              ->  "4"
#     Class 3 (Restricted) - 1600M - (85-60) ->  "3", restricted
#     Group Three - 1800M                    ->  "G3"
#     Griffin Race - 1200M                   ->  "Griffin Race", restricted
#     4 Year Olds - 1600M                    ->  "4YO", restricted
#
# The 4-year-old series (Classic Mile, Classic Cup, Derby) is "4YO" whether or
# not a grade is printed beside it: the results page never prints one, and a
# card saying G1 that the results then overwrote with 4YO would be one race
# with two classes depending on which page was read last.
#
# RESTRICTED means eligibility is narrower than a rating band: HKJC's
# "(Restricted)" races (usually for 3- or 4-year-olds), the 4YO series and
# Griffin races. HKJC's header does not say WHICH age a "(Restricted)" race is
# for, so the flag says restricted and nothing more.
_GRADE = {"one": "1", "two": "2", "three": "3", "1": "1", "2": "2", "3": "3"}
RACE_CLASSES = ("1", "2", "3", "4", "5", "G1", "G2", "G3", "Listed",
                "Griffin Race", "4YO")


def to_race_class(token: object) -> tuple[str | None, int | None]:
    """HKJC's class phrase -> (race_class, restricted).

    `restricted` is None where the phrase cannot say: a bare "4" from the
    legacy archive is class 4, restricted or not. An unrecognised phrase is
    returned as written rather than raised: a class is context on a race, and
    a new HKJC wording must not stop the meeting being stored.
    `jobs/repair` lists any stored class outside `RACE_CLASSES`.
    """
    if token is None or is_absent(token) or not str(token).strip():
        return None, None
    text = " ".join(str(token).split())
    low = text.lower()
    flagged = 1 if "restricted" in low else 0
    if re.search(r"\b4\s*-?\s*years?\s*-?\s*olds?\b|\b4yo\b", low):
        return "4YO", 1
    if "griffin" in low:
        return "Griffin Race", 1
    if m := re.search(r"\bclass\s*([1-5])\b", low):
        return m.group(1), flagged
    if re.fullmatch(r"[1-5]", low):
        return low, None
    if m := (re.search(r"\bgroup\s*(one|two|three|[123])\b", low)
             or re.fullmatch(r"g\s*([123])", low)):
        return f"G{_GRADE[m.group(1)]}", flagged
    if "listed" in low:
        return "Listed", flagged
    # The legacy archive's code for a Group race whose grade it did not keep.
    if low == "0":
        return "0", None
    return text, None
