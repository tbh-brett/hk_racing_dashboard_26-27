"""HKJC dividends — what each pool actually paid.

The dividend table is a run of rows where a POOL LABEL opens a section and
unlabelled rows continue it: `["PLACE", "1", "11.00"]`, then `["8", "13.00"]`.

THE LABEL IS READ WHOLE, NEVER FROM ITS START. HKJC numbers a pool that spans
races ("2ND DOUBLE", "1ST SIX UP"), and until 25 Dec 2026 labels were matched by
prefix, which knows none of those. The labelled row, the main dividend, was
skipped, and the rows under it were stored under the pool above, usually
Quartet: 4,971 of production's 9,897 QTT rows were doubles, trebles and Six
Ups, and no double's main dividend had ever been stored. So the ordinal and the
"(Consolation)" come off and what is left has to BE a pool's name -- which also
keeps "QUINELLA PLACE" out of QIN.

A ROW BELONGS TO THE LABEL THAT COVERS IT. HKJC's label cell spans its pool's
rows, so the table itself says which unlabelled rows are whose (`_rows`). Rows
under a label this does not know are left out and named in `notes`, and a
combination with the wrong number of legs for its pool is refused whatever it
sits under: `9/8` can never be a Quartet.

A POOL THAT SPANS RACES IS ON THE PAGE OF ITS LAST ONE, and is stored under that
race. `odds_pool_turnover` files the same pool under its FIRST, as HKJC's
turnover page does, so the two do not join on `race_no`.

HOW HKJC WRITES A COMBINATION, checked on 24 meetings of 2019 to 2026:

  /   between legs.
  ,   in a leg of a double, treble or Six Up, ANY of these. It is not how a dead
      heat is written -- that is a row for each horse. It is a withdrawn horse
      whose bets rode on the favourite: `7,9/1` on 2025-11-23, where 7 won race
      5 as favourite and 9 had been withdrawn. In a trio leg, all of these.
  >   in a trio leg, ALL of the horses before it, made up to three from those
      after it: `12,13>7,9` is 12 and 13 with either 7 or 9.
  F   any combination: a void leg, or one nobody needed to have right. Triple
      Trio rows say "Any Combination" in words and are stored as F, which is
      what HKJC's note under the table, and its own data feed, call it.

The result is validated before it is returned. A dividend table with no WIN row
is a layout change rather than a quiet race -- which is the failure mode this
package exists to remove.

Dividends live on the SAME page as the results, so there is no separate URL:
`fetch_race` reads the localresults page and this reads the table below the
finishing order. HKJC's all-results page carries the same tables for a whole
meeting in one request (`fetch_resultsall`), which is what the repair reads.
"""
from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from bs4 import BeautifulSoup, Tag

from hkrd.ingest._client import fetch_html, urls

__all__ = ["DividendsError", "NoDividendTable", "parse_dividends", "parse_resultsall",
           "fetch_race", "fetch_meeting", "fetch_resultsall", "kind_of", "refile",
           "POOLS", "LEGS"]


class DividendsError(ValueError):
    """A dividend table could not be read. Names the source and the field."""


class NoDividendTable(DividendsError):
    """The page has no dividend table: a race that is not on the card, or whose
    dividends are not out. Told apart from a table that was there and misread."""


# Label on the page -> the code stored, compared whole (`_name`).
POOLS: dict[str, str] = {
    "WIN": "WIN",
    "PLACE": "PLACE",
    "QUINELLA": "QIN",
    "QUINELLA PLACE": "QPL",
    "FORECAST": "FCT",
    "TIERCE": "TCE",
    "TRIO": "TRIO",
    "FIRST 4": "F4",
    "QUARTET": "QTT",
    # These span races. The codes are HKJC's own, as its odds feed has them.
    "DOUBLE": "DBL",
    "TREBLE": "TBL",
    "DOUBLE TRIO": "DT",
    "TRIPLE TRIO": "TT",
    "SIX UP": "SIXUP",
}

# How many races each of those spans. Every other pool is on one.
LEGS: dict[str, int] = {"DBL": 2, "TBL": 3, "DT": 2, "TT": 3, "SIXUP": 6}

# In the same table and deliberately not read: they pay on a group of horses, a
# jockey or a trainer, so there is no combination of horse numbers to store.
_NOT_READ = ("COMPOSITE WIN", "JOCKEY CHALLENGE", "TRAINER CHALLENGE")

# What HKJC prints instead of an amount when a pool paid nothing.
_REFUND = "REFUND"
_NOT_PAID = (_REFUND, "NOT WIN")

_LABEL = re.compile(r"(?:\d+(?:ST|ND|RD|TH) )?(.+?) ?(\(CONSOLATION\))?")
_COMBINATION = re.compile(r"(?:\d{1,2}|F|M)(?:[,>/](?:\d{1,2}|F|M))*")
_AMOUNT = re.compile(r"\$?(\d[\d,]*(?:\.\d+)?)(?:/\$(\d+(?:\.\d+)?))?")

# A Hong Kong race's heading on the all-results page, and nothing else: a
# simulcast on the same page reads "Overseas Races(S1 AUSTRALIA) - Race 1".
_RACE_HEADING = re.compile(r"^\s*Race\s+(\d{1,2})\s*$")


# ── reading one cell ─────────────────────────────────────────────────────────

def _name(label: str) -> tuple[str, bool]:
    """A label without its ordinal, and whether HKJC calls it the consolation:
    "2ND DOUBLE" -> ("DOUBLE", False), "TRIPLE TRIO(Consolation)" -> ("TRIPLE
    TRIO", True)."""
    m = _LABEL.fullmatch(" ".join(label.upper().split()))
    return (m[1], bool(m[2])) if m else ("", False)


def _combination(text: str) -> str | None:
    """The combination without its spaces, F and M in place of the words HKJC's
    note gives them for; None for anything that is not one."""
    s = re.sub(r"any\s+combination", "F", text, flags=re.IGNORECASE)
    s = re.sub(r"any\s+order", "M", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", "", s)
    return s if _COMBINATION.fullmatch(s) else None


def _per_10(text: str) -> float | None:
    """An amount per $10.

    HKJC names the unit only when it is not $10: a pool won by nobody with a
    whole unit is declared for the part that was held, and the Quartet of
    2026-11-08 race 7 reads "235,071.20/$1.0" -- 2,350,712.00 for $10. That
    amount used to be dropped, so five Quartets had no dividend at all.
    """
    m = _AMOUNT.fullmatch(text.replace(" ", ""))
    if m is None:
        return None
    unit = float(m[2] or 10)
    return round(float(m[1].replace(",", "")) * 10 / unit, 2) if unit else None


def _horses(leg: str) -> set[int]:
    return {int(n) for n in re.findall(r"\d+", leg)}


# ── which dividend of a pool a combination is ────────────────────────────────

def kind_of(pool: str, combination: str, winners: set[int]) -> str | None:
    """`main`, `consolation` or `bonus` for a pool that spans races, None for one
    that does not: a single race's pool pays one kind of dividend.

    HKJC's data feed calls them Winning, Consolation and 6WinBonus. Its results
    page says so only for the Triple Trio, in the label, so for the rest it is
    read from the combination. `winners` are the winners of the race the pool was
    settled on.

    A double or a treble pays its consolation on the winner of every leg but the
    last and the SECOND horse in that one. The row's position does not say which
    is which: a dead heat for first in any leg makes two main dividends
    (2026-12-23 race 9, `1/5` and `9/5`, over consolations `1/8` and `9/8`).

    A Six Up is won by a first or second in every leg, so its main dividend names
    two horses in each; the bonus is for the six winners and names one.
    """
    if pool not in LEGS:
        return None
    legs = combination.split("/")
    if pool == "SIXUP":
        return "bonus" if any(leg.isdigit() for leg in legs) else "main"
    if pool in ("DBL", "TBL") and legs[-1] != "F" and not _horses(legs[-1]) & winners:
        return "consolation"
    return "main"


def refile(combination: str, winners: set[int]) -> tuple[str, str | None] | None:
    """(pool, kind) of a combination stored without its label; None where it does
    not span races, spans a number of them no pool does, or is a double or treble
    with no winner on file to say which of its dividends it was.

    For rows the prefix match filed under the wrong pool: the repair's, and the
    retired repository's reports, whose scraper matched the same way. The legs
    say which pool it was. A Double Trio or Triple Trio leg names three horses or
    more; a double's or treble's names the winner, with company only when a
    withdrawn horse's bets rode on it.
    """
    legs = combination.split("/")
    trios = all(leg == "F" or len(_horses(leg)) >= 3 for leg in legs)
    pool = {2: "DT" if trios else "DBL", 3: "TT" if trios else "TBL",
            6: "SIXUP"}.get(len(legs))
    if pool is None or (pool in ("DBL", "TBL") and not winners and legs[-1] != "F"):
        return None
    return pool, kind_of(pool, combination, winners)


# ── reading a table ──────────────────────────────────────────────────────────

def _find_table(soup: Tag) -> Tag | None:
    """The dividend table is the one naming several pools at once.

    Matched on content rather than on a class name, because HKJC's table
    classes change between seasons while the pools do not.
    """
    best = None
    best_hits = 0
    for table in soup.find_all("table"):
        text = table.get_text(" ", strip=True).upper()
        hits = sum(1 for name in POOLS if name in text)
        if hits > best_hits:
            best, best_hits = table, hits
    # WIN, PLACE and at least one exotic. Fewer than three named pools is some
    # other table that happens to contain the word "PLACE".
    return best if best_hits >= 3 else None


def _rows(table: Tag) -> Iterator[tuple[str, str, str]]:
    """(label, combination, amount) for each row, under the label that covers it.

    A labelled row has three cells and the rows it covers have two, because the
    label cell spans them: `rowspan` counted its pool's rows exactly on all 230
    races of the 24 meetings checked. A label without one covers what follows
    down to the next label. A row nothing covers comes back with no label.
    """
    label: str = ""
    left: int | None = 0                 # rows still covered; None: not stated
    for tr in table.find_all("tr"):
        cells = tr.find_all(["td", "th"])
        if len(cells) not in (2, 3) or tr.find("th") or tr.find_parent("thead"):
            continue                     # a heading, or a note across the table
        text = [c.get_text(" ", strip=True) for c in cells]
        if len(cells) == 3 and text[0]:
            span = str(cells[0].get("rowspan") or "")
            label, left = text[0], int(span) - 1 if span.isdigit() else None
        elif left == 0:
            label = ""
        elif left is not None:
            left -= 1
        yield label, text[-2], text[-1]


def _read(table: Tag, source: str, notes: list[str]) -> list[dict[str, Any]]:
    paid: list[tuple[str, bool, str, float]] = []
    left_out: list[str] = []
    void = False
    for label, combo, amount in _rows(table):
        name, consolation = _name(label)
        pool = POOLS.get(name)
        if pool is None:
            if label not in left_out and not any(n in name for n in _NOT_READ):
                left_out.append(label)
                notes.append(f"dividends {source}: {label!r} is not a pool this "
                             "parser knows, so its rows were not stored")
            continue
        if amount.upper() in _NOT_PAID:
            void = void or (pool == "WIN" and amount.upper() == _REFUND)
            continue
        combination, per_10 = _combination(combo), _per_10(amount)
        if (combination is None or per_10 is None
                or combination.count("/") + 1 != LEGS.get(pool, 1)):
            notes.append(f"dividends {source}: {label} {combo!r} at {amount!r} "
                         "could not be read, so it was not stored")
            continue
        paid.append((pool, consolation, combination, per_10))

    winners = {h for pool, _, c, _ in paid if pool == "WIN" for h in _horses(c)}
    out = [{"pool": pool, "combination": c, "dividend_per_10": per_10,
            "kind": "consolation" if consolation else kind_of(pool, c, winners)}
           for pool, consolation, c, per_10 in paid]
    if not void:
        _validate(out, source)
    return out


def _validate(rows: list[dict[str, Any]], source: str) -> None:
    """A race that was run pays a WIN dividend. No WIN row is a layout change.

    Stated as a rule rather than left to the caller because an empty list and
    a misread table look identical downstream, and that equivalence is the
    fault this package exists to remove.

    A void race is not held to it, and HKJC says which those are: every pool on
    the race itself reads REFUND, while a double or Six Up ending on it is still
    settled there (2026-11-14 race 6, abandoned: `5TH DOUBLE 12/F`).
    """
    if not rows:
        raise DividendsError(
            f"{source}: dividend table found but no row parsed — the layout "
            "has changed")
    pools = {r["pool"] for r in rows}
    if "WIN" not in pools:
        raise DividendsError(
            f"{source}: no WIN dividend among {sorted(pools)} — every race "
            "pays one, so the pool labels are being read wrongly")


def parse_dividends(html: str, *, source: str = "",
                    notes: list[str] | None = None) -> list[dict[str, Any]]:
    """One race's dividends: `[{pool, combination, dividend_per_10, kind}]`.

    Per $10, as HKJC publishes them. Not normalised to a $1 stake: the number
    stored should be the number on the ticket, and converting it here would put
    a derived value in the ingest layer where two callers could disagree about
    the divisor.

    `notes` collects what the table held and this left out, for the job to say.
    """
    table = _find_table(BeautifulSoup(html, "html.parser"))
    if table is None:
        raise NoDividendTable(
            f"{source or 'dividends'}: no dividend table found — the page "
            "named fewer than three pools")
    return _read(table, source or "dividends", [] if notes is None else notes)


def parse_resultsall(html: str, *, source: str = "", notes: list[str] | None = None
                     ) -> dict[int, list[dict[str, Any]]]:
    """Every Hong Kong race's dividends off the all-results page, by race number.

    The tables are the ones on the races' own pages. A race that cannot be read
    is noted and left out, so one bad table does not cost the meeting.
    """
    notes = [] if notes is None else notes
    out: dict[int, list[dict[str, Any]]] = {}
    for heading in BeautifulSoup(html, "html.parser").find_all(string=_RACE_HEADING):
        race_no = int(_RACE_HEADING.match(heading)[1])
        table = _find_table(heading.parent.parent)
        if table is None:
            continue
        try:
            out[race_no] = _read(table, f"{source} R{race_no}".strip(), notes)
        except DividendsError as exc:
            notes.append(f"dividends {exc}")
    return out


# ── fetching ─────────────────────────────────────────────────────────────────

def fetch_race(date: str, venue: str, race_no: int, *, session=None,
               notes: list[str] | None = None) -> list[dict[str, Any]]:
    """Dividends for one race. Same page as the results."""
    query = date.replace("-", "/")
    html = fetch_html(urls.localresults,
                      {"racedate": query, "Racecourse": venue,
                       "RaceNo": str(race_no)}, session=session)
    return parse_dividends(html, source=f"{date} {venue} R{race_no}", notes=notes)


def fetch_meeting(date: str, venue: str, *, max_races: int = 11, session=None,
                  notes: list[str] | None = None) -> dict[int, list[dict[str, Any]]]:
    """Every race on the card. A race whose table was there and could not be read
    is named in `notes` rather than dropped, so a partial meeting is visible."""
    from hkrd.ingest._client import FetchError, NotFound

    notes = [] if notes is None else notes
    out: dict[int, list[dict[str, Any]]] = {}
    for race_no in range(1, max_races + 1):
        try:
            out[race_no] = fetch_race(date, venue, race_no, session=session,
                                      notes=notes)
        except NotFound:
            break                       # past the last race on the card
        except FetchError:
            # Transport, not content: one unreachable host, not eleven.
            break
        except NoDividendTable:
            continue                    # HKJC answers a race past the last with a page
        except DividendsError as exc:
            notes.append(f"dividends {exc}")
    return out


def fetch_resultsall(date: str, *, session=None, notes: list[str] | None = None
                     ) -> dict[int, list[dict[str, Any]]]:
    """A whole meeting's dividends in one request."""
    html = fetch_html(urls.resultsall, {"racedate": date.replace("-", "/")},
                      session=session)
    return parse_resultsall(html, source=date, notes=notes)
