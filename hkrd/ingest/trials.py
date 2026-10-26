"""HKJC barrier trials — the batches, as run.

Adapted from the old `scrape_hkjc_trials.py`. One thing changes and it is the
same thing that changes everywhere in this layer: `_parse_data_table` indexed
`cells[0]` through `cells[9]` with no check that they held what it assumed.
That is the corunning bug exactly -- a parser confident about positions it
never verified -- and here it is worse than usual, because a trial table has
no numeric column in its first three cells, so a shift produces a jockey where
the horse belongs and nothing about the output looks wrong.

Columns are located by header text. A layout change raises, naming the date,
the batch and the column it could not find.

TWO THINGS THE ARCHIVE DOES NOT HAVE that this returns:

`distance` is published, in the batch header ("Batch 1 - SHA TIN ALL WEATHER
TRACK - 1200m"). The legacy import dropped it, so no trial in the 7,750-row
archive carries one -- and `query/trials` said HKJC published none, which was
wrong about the source rather than about the data. New scrapes carry it.

`place` is NOT published. The page's own RESULT column is empty on every row
in the archive, which settled open question C2: it was never populated at
source rather than merely unwired in the interface. The finishing position is
therefore derived from the LAST running position, and that derivation lives
here rather than in three callers.
"""
from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup

from hkrd.ingest._client import NotFound, fetch_html, urls

__all__ = ["TrialsError", "parse_trial_day", "parse_batch", "fetch_day",
           "parse_day_list", "list_days", "venue_of"]


class TrialsError(ValueError):
    """A trials page could not be read. Names the batch and the field."""


_COLUMNS: dict[str, tuple[str, ...]] = {
    "horse_name": ("horse",),
    "jockey": ("jockey",),
    "trainer": ("trainer",),
    "draw": ("draw", "barrier"),
    "gear": ("gear",),
    "lbw": ("lbw", "margin"),
    "running_positions": ("running position", "position"),
    "finish_time": ("time",),
    "result": ("result",),
    "comment": ("comment", "trial remark", "remark"),
}

# Without a horse name the row is not a runner, and there is no positional
# fallback for it.
_REQUIRED = ("horse_name",)

_BATCH = re.compile(r"Batch\s+(\d+)", re.IGNORECASE)
_COURSE_DIST = re.compile(r"-\s*(.+?)\s*-\s*(\d{3,4})\s*m", re.IGNORECASE)
_GOING = re.compile(r"Going\s*:\s*([A-Za-z ]+?)(?:\s{2,}|$|Time)", re.IGNORECASE)
_TIME = re.compile(r"Time\s*:\s*([\d.:]+)", re.IGNORECASE)
_SECTIONAL = re.compile(r"Sectional\s+Time\s*:\s*(.+)", re.IGNORECASE)
_HORSE_CODE = re.compile(r"^(?P<name>.*?)\s*\((?P<code>[A-Z]\d{3})\)\s*$")


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _positions(text: str) -> list[int]:
    return [int(p) for p in re.findall(r"\d+", _clean(text))]


# The trial page names the short margins in words where a race result writes
# codes. Mapped to the codes so the ONE margin parser (`store.coerce.parse_lbw`)
# reads both pages; the lengths each code is worth live there and nowhere else.
_LBW_WORDS = {"NOSE": "NOSE", "SHORT HEAD": "SH", "HEAD": "HD", "H": "HD",
              "SHORT NECK": "SN", "NECK": "N"}


def _lbw(text: str) -> str | None:
    """Lengths behind, as text in the spelling a race result uses.

    The trial page writes "1-1/4L", "2L", "3/4L", "Neck", "Head", "SH",
    "Nose", "ML" and nothing at all for the winner -- counted over twenty
    trial days to 8 Dec 2026 -- and, in 16 months read back, "2 1/4" with a
    space nine times and a bare "H" once (NATURAL HIGH, 0.03s behind the
    winner: a head). The parser this replaced knew only "1-1/4" and "3/4"
    without the L, and removed every capital N before reading, so "Neck"
    became "eck": every runner but the winner stored no margin, 90% of trial
    rows from August 2025 to December 2026. Turned into lengths by the store,
    at write time, with the parser the results use.
    """
    raw = _clean(text)
    if not raw or raw in {"-", "--", "---"}:
        return None
    word = _LBW_WORDS.get(raw.upper())
    if word:
        return word
    # "1-1/4L" and "2L" ("3/4lL" once, 4 Jun 2026); "ML" (many lengths) keeps
    # its L, which is no unit.
    raw = re.sub(r"(?<=\d)\s*L+$", "", raw, flags=re.IGNORECASE)
    # "2 1/4" is "2-1/4" with the hyphen typed as a space.
    return re.sub(r"^(\d+)\s+(\d+/\d+)$", r"\1-\2", raw)


def _map_columns(cells: list[str], source: str) -> dict[str, int]:
    found: dict[str, int] = {}
    for idx, raw in enumerate(cells):
        text = _clean(raw).lower()
        if not text:
            continue
        for field, aliases in _COLUMNS.items():
            if field not in found and any(a in text for a in aliases):
                found[field] = idx
                break
    missing = [f for f in _REQUIRED if f not in found]
    if missing:
        raise TrialsError(
            f"{source}: trial table header has no {', '.join(missing)} "
            f"column — saw {[_clean(c) for c in cells if _clean(c)][:10]}")
    return found


def _header_row(table):
    for tr in table.find_all("tr")[:3]:
        cells = tr.find_all(["th", "td"])
        text = " ".join(_clean(c.get_text()) for c in cells).lower()
        hits = sum(1 for aliases in _COLUMNS.values()
                   if any(a in text for a in aliases))
        if hits >= 3:
            return tr
    return None


def parse_batch(header_text: str, meta_text: str, table, *,
                source: str = "") -> dict[str, Any]:
    """One batch: its conditions and its runners."""
    batch_no = _BATCH.search(header_text or "")
    course_dist = _COURSE_DIST.search(header_text or "")
    course = _clean(course_dist.group(1)) if course_dist else ""
    label = source or (f"batch {batch_no.group(1)}" if batch_no else "trial batch")

    going = _GOING.search(meta_text or "")
    overall = _TIME.search(meta_text or "")
    sectional = _SECTIONAL.search(meta_text or "")

    head = _header_row(table)
    if head is None:
        raise TrialsError(f"{label}: trial table has no header row")
    columns = _map_columns([c.get_text() for c in head.find_all(["th", "td"])],
                           label)

    runners: list[dict[str, Any]] = []
    started = False
    for tr in table.find_all("tr"):
        if tr is head:
            started = True
            continue
        if not started:
            continue
        cells = tr.find_all(["td", "th"])
        if len(cells) < 3:
            continue
        raw = [_clean(c.get_text()) for c in cells]

        row: dict[str, Any] = {}
        for field, idx in columns.items():
            if idx < len(raw):
                row[field] = raw[idx] or None
        name = row.get("horse_name")
        if not name:
            continue
        coded = _HORSE_CODE.match(name)
        if coded:
            row["horse_name"] = coded.group("name")
            row["horse_code"] = coded.group("code")
        row["horse_name"] = str(row["horse_name"]).upper()
        row["draw"] = int(row["draw"]) if str(row.get("draw") or "").isdigit() else None
        row["lbw"] = _lbw(row.get("lbw") or "")
        positions = _positions(row.get("running_positions") or "")
        row["running_positions"] = positions
        # RESULT is empty at source on every row in the archive. The finishing
        # position is the LAST running position, derived here so three callers
        # do not each derive it slightly differently.
        row["place"] = positions[-1] if positions else None
        runners.append(row)

    _validate(runners, label)
    return {
        "trial_no": int(batch_no.group(1)) if batch_no else None,
        "course": course,
        "venue": venue_of(course),
        "surface": "AWT" if "ALL WEATHER" in course.upper() else "Turf",
        # Published in the batch header. The legacy import dropped it, which is
        # why no trial in the archive has one.
        "distance": int(course_dist.group(2)) if course_dist else None,
        "going": _clean(going.group(1)) if going else None,
        "finish_time": _clean(overall.group(1)) if overall else None,
        "section_times": (_clean(sectional.group(1)).split()
                          if sectional else []),
        "runners": runners,
    }


def venue_of(course: str | None) -> str | None:
    """ST, HV or CH from the course name HKJC prints in the batch header.

    The venue is part of a batch's key (`store/schema.sql`), so every writer
    reads it here. The legacy import had its own rule, "Sha Tin or else Happy
    Valley", and filed 3,342 Conghua trials under HV.
    """
    text = (course or "").upper()
    return ("ST" if "SHA TIN" in text else "HV" if "HAPPY VALLEY" in text
            else "CH" if "CONGHUA" in text else None)


def _validate(runners: list[dict[str, Any]], source: str) -> None:
    """A trial table with no runner, or with a name that is not a name.

    The shape check here is the reverse of the results parser's: a trial table
    has no numeric column in its first cells, so a shift shows up as a NUMBER
    where a horse's name belongs rather than the other way round.
    """
    if not runners:
        raise TrialsError(f"{source}: trial table found but no runner parsed — "
                          "the layout has changed")
    numeric_names = [r["horse_name"] for r in runners
                     if re.fullmatch(r"[\d\s./-]+", str(r["horse_name"]))]
    if numeric_names:
        raise TrialsError(
            f"{source}: columns look misaligned — horse_name holds "
            f"{numeric_names[0]!r}")


def parse_trial_day(html: str, *, source: str = "") -> list[dict[str, Any]]:
    """Every batch on one trial day.

    A batch is a header line, a conditions line and a table. HKJC nests them
    loosely, so the batches are found by their HEADER TEXT and each takes the
    next runner table after it — rather than by assuming a fixed structure of
    three tables per batch, which the old parser did and which breaks whenever
    a batch has an extra note.
    """
    soup = BeautifulSoup(html, "html.parser")
    tables = soup.find_all("table")
    batches: list[dict[str, Any]] = []

    pending_header = ""
    pending_meta = ""
    for table in tables:
        text = _clean(table.get_text(" ", strip=True))
        if _BATCH.search(text) and _header_row(table) is None:
            pending_header = text
            pending_meta = ""
            continue
        if _header_row(table) is None:
            if pending_header and ("Going" in text or "Time" in text):
                pending_meta = text
            continue
        if not pending_header:
            continue
        label = f"{source} batch {_BATCH.search(pending_header).group(1)}" \
            if source and _BATCH.search(pending_header) else source
        batches.append(parse_batch(pending_header, pending_meta, table,
                                   source=label or "trial batch"))
        pending_header = ""
        pending_meta = ""

    if not batches:
        # Asked for a date with no trials, HKJC answers 200 with its error
        # panel -- `<div id="errorContainer">No information.</div>` and no date
        # selector -- instead of a trial page. That is "no trial day", the
        # answer a backfill walking every date gets most of the time; any
        # other page with no batch is still a layout change.
        panel = soup.find(id="errorContainer")
        if panel is not None and "no information" in _clean(panel.get_text()).lower():
            raise NotFound(f"{source or 'trials'}: HKJC has no trial results for this date")
        raise TrialsError(
            f"{source or 'trials'}: no trial batch found on the page")
    return batches


# ── fetching ─────────────────────────────────────────────────────────────────

def fetch_day(date: str, *, session=None) -> list[dict[str, Any]]:
    """Every batch on one trial day, with the date stamped on each."""
    html = fetch_html(urls.trials, {"Date": date.replace("-", "/")},
                      session=session)
    batches = parse_trial_day(html, source=date)
    for batch in batches:
        batch["trial_date"] = date
    return batches


# ── which days exist ─────────────────────────────────────────────────────────
#
# HKJC publishes the list of trial days in a dropdown on the trials page, and
# that list is the only correct source for it. Measured over the 2025-26
# archive, trials fall on Tue, Thu and Fri equally (26.4% of 159 days each),
# Mon 16.4%, and Sat and Wed a handful of times — so any weekday schedule
# guessed from habit misses roughly half of them. Asking costs one request.

def parse_day_list(html: str) -> list[str]:
    """The dates in the page's own selector, newest first, as YYYY-MM-DD.

    Raises rather than returning [] when the selector is missing: an empty
    list and a changed page must not look the same, or the scheduled scrape
    quietly stops finding trials and nothing says when it stopped.
    """
    soup = BeautifulSoup(html, "html.parser")
    select = soup.find("select", id="selectId") or soup.find("select")
    if select is None:
        raise TrialsError(
            "trial day selector not found — the page layout changed, or this "
            "is not the trials page")

    days: list[str] = []
    for option in select.find_all("option"):
        value = (option.get("value") or "").strip()
        if not value:
            continue
        # dd/mm/yyyy in the page. Parsed explicitly rather than with a
        # dateutil guess, because 01/02/2026 is a different day in each
        # reading and both are plausible dates.
        m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", value)
        if m:
            d, mo, y = m.groups()
            days.append(f"{y}-{mo}-{d}")

    if not days:
        raise TrialsError(
            "trial day selector found but held no dates — the value format "
            "changed from dd/mm/yyyy")
    return days


def list_days(*, session=None) -> list[str]:
    """Every trial day HKJC currently lists, newest first."""
    return parse_day_list(fetch_html(urls.trials, session=session))
