"""How far behind the winner a trial runner finished, what the winner won by,
and who filled the first four places.

HKJC PUBLISHES A TRIAL MARGIN: the LBW column on its trial page, in the lengths
a race result uses ("1-1/4L", "Neck", "2L"). `query/trials` said it did not
and measured every margin off the finishing times instead, and the data agreed
with it, because the scrape's parser read none of HKJC's spellings: from August
2025 to December 2026 no runner but a batch winner stored one. So:

- HKJC's margin where the row has one (`source` "hkjc"), the time gap at
  `SECONDS_PER_LENGTH` where it has not (`source` "time") -- the archive before
  the fix, and a horse HKJC left blank. Each figure says which.
- A winner's margin behind the winner is nothing. What it WON by is the
  runner-up's margin, which is the figure a reader looks for and the one the
  Form Guide printed as 0.0L.

Neither enters a trial's rating (`derive/trial_quality`); both are shown.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from hkrd.store.connect import Connection

__all__ = ["SECONDS_PER_LENGTH", "margin", "margin_text", "won_by", "batches", "TOP",
           "next_races", "mornings"]

# What a length is worth in a trial. HKJC's published race margins imply about
# this over sprint trips, and every trial in the archive is a sprint.
SECONDS_PER_LENGTH = 0.16

# The places the Form Guide lists under a trial.
TOP = 4

Key = tuple[str, int, str | None]


def _get(row: Mapping[str, Any], name: str) -> Any:
    try:
        return row[name]
    except (IndexError, KeyError):
        return None


def margin(row: Mapping[str, Any], best: float | None) -> tuple[float | None, str | None]:
    """Lengths behind the batch winner, and where the figure came from."""
    if row["place"] == 1:
        return 0.0, None
    # Above nothing, or it is not a margin: the parser this replaced stored
    # 0.0 for every blank cell, and HKJC leaves it blank for the winner AND
    # for a horse that did not finish -- 809 of those carry 0.0 to this day.
    # A real dead heat behind the winner shares that horse's margin, not 0.
    published = _get(row, "lengths_behind")
    if published:
        return float(published), "hkjc"
    time = row["finish_time"]
    if time is None or best is None:
        return None, None
    return round(max(0.0, time - best) / SECONDS_PER_LENGTH, 1), "time"


def margin_text(value: float | None, source: str | None) -> str | None:
    """HKJC's quarter lengths to two places, as the run rows write a beaten
    margin; a time gap to one, because 0.01s is a sixteenth of a length and a
    second decimal would claim a precision the clock does not have."""
    if value is None:
        return None
    if value == 0 and source is None:
        return None
    return f"{value:.2f}L" if source == "hkjc" else f"{value:.1f}L"


def won_by(runners: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """What a batch's winner won by: the next horse home's margin.

    Two horses placed first is a dead heat, which is a margin of nothing
    rather than no margin, and says DH.
    """
    placed = sorted((r for r in runners if r.get("place")), key=lambda r: r["place"])
    if sum(1 for r in placed if r["place"] == 1) > 1:
        return {"won_by": 0.0, "won_by_source": "hkjc", "won_by_display": "DH"}
    second = next((r for r in placed if r["place"] > 1), None)
    if second is None or second.get("margin") is None:
        return {"won_by": None, "won_by_source": None, "won_by_display": None}
    return {"won_by": second["margin"], "won_by_source": second["margin_source"],
            "won_by_display": margin_text(second["margin"], second["margin_source"])}


def next_races(conn: Connection, pairs: Iterable[tuple[str, str]], *,
               before: str | None = None) -> dict[tuple[str, str], dict[str, Any] | None]:
    """Each horse's first race after a date, in ONE read for every pair.

    `query/trials._next_starts` asks once per horse and brings the stewards'
    tags and comment with it, which the batch view shows; the first four under
    a Form Guide trial line need only the result, for up to a hundred horses on
    one card. `before` is the hindsight rule the band already keeps: a race on
    or after the one being reviewed had not been run.
    """
    pairs = sorted(set(pairs))
    if not pairs:
        return {}
    names = sorted({h for h, _ in pairs})
    after = min(d for _, d in pairs)
    marks = ",".join("?" * len(names))
    cap, params = ("AND race_date < ?", [before]) if before else ("", [])
    # The field size is a property of the race, counted once per race in a
    # CTE rather than per row (AGENTS.md, performance).
    rows = conn.execute(f"""
        WITH mine AS (
            SELECT horse_name, race_date, race_no, place, place_code FROM runners
             WHERE horse_name IN ({marks}) AND race_date > ? {cap}),
        field AS (
            SELECT race_date, race_no, count(*) field_size FROM runners
             WHERE (race_date, race_no) IN (SELECT race_date, race_no FROM mine)
             GROUP BY race_date, race_no)
        SELECT m.*, f.field_size FROM mine m JOIN field f USING (race_date, race_no)
         ORDER BY m.horse_name, m.race_date, m.race_no""",
        [*names, after, *params]).fetchall()
    runs: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        runs.setdefault(r["horse_name"], []).append(dict(r))
    return {(h, d): next((r for r in runs.get(h, []) if r["race_date"] > d), None)
            for h, d in pairs}


def batches(conn: Connection, keys: Iterable[Key], *,
            before: str | None = None) -> dict[Key, dict[str, Any]]:
    """For each (date, batch, venue): the first `TOP` home -- each with its
    next race, before `before` -- and what the winner won by, in two reads
    however many trials are asked about.

    A batch is (date, venue, number) and never (date, number): two venues on
    one morning both number from 1 (`query/trials`)."""
    wanted = sorted(set(keys), key=lambda k: (k[0], k[1], k[2] or ""))
    if not wanted:
        return {}
    where = " OR ".join("(trial_date = ? AND trial_no = ? AND venue IS ?)" for _ in wanted)
    params = [v for k in wanted for v in k]
    rows: dict[Key, list[dict[str, Any]]] = {}
    for r in conn.execute(
            f"SELECT trial_date, trial_no, venue, horse_name, place, finish_time, "
            f"lengths_behind FROM trials WHERE {where}", params):
        rows.setdefault((r["trial_date"], r["trial_no"], r["venue"]), []).append(dict(r))

    tops: dict[Key, list[dict[str, Any]]] = {}
    out: dict[Key, dict[str, Any]] = {}
    for key, runners in rows.items():
        times = [r["finish_time"] for r in runners if r["finish_time"] is not None]
        best = min(times) if times else None
        for r in runners:
            r["margin"], r["margin_source"] = margin(r, best)
        placed = sorted((r for r in runners if r["place"]), key=lambda r: r["place"])
        tops[key] = [{"place": r["place"], "horse_name": r["horse_name"],
                      "margin": r["margin"], "margin_source": r["margin_source"],
                      "margin_display": margin_text(r["margin"], r["margin_source"])}
                     for r in placed if r["place"] <= TOP]
        out[key] = {"top": tops[key], **won_by(runners)}
    # What each of them did at the races next: the read on how strong the
    # trial was, which a place in it cannot give.
    nxt = next_races(conn, [(o["horse_name"], k[0]) for k, top in tops.items() for o in top],
                     before=before)
    for key, top in tops.items():
        for o in top:
            o["next_start"] = nxt.get((o["horse_name"], key[0]))
    return out


def mornings(conn: Connection, date: str) -> dict[tuple[str | None, int], dict[str, Any]]:
    """Each batch's winning time on one morning against that morning's other
    batches over the same venue, surface and trip: how much faster or slower
    it was run, in seconds, and how many batches that is measured against.

    Same track, same morning, so the going is shared; a different surface or
    trip is a different clock and is never in the comparison. Context for the
    time, not a rating: a quick batch can be a fast-run one rather than a good
    one, and the margins and comments say which. A batch with no peer is left
    out, rather than compared with nothing.
    """
    rows = conn.execute(
        "SELECT venue, trial_no, surface, distance, min(finish_time) win FROM trials "
        "WHERE trial_date = ? GROUP BY venue, trial_no", (date,)).fetchall()
    out: dict[tuple[str | None, int], dict[str, Any]] = {}
    for me in rows:
        if me["win"] is None or not me["distance"]:
            continue
        peers = [r["win"] for r in rows
                 if r is not me and r["win"] is not None and r["venue"] == me["venue"]
                 and r["surface"] == me["surface"] and r["distance"] == me["distance"]]
        if peers:
            out[(me["venue"], me["trial_no"])] = {
                "vs_morning": round(me["win"] - sum(peers) / len(peers), 2),
                "morning_batches": len(peers)}
    return out
