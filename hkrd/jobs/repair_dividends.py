"""Put the dividends stored under the wrong pool under their own, and read the ones
never stored.

    python -m hkrd.jobs.repair_dividends                  # what is wrong; changes nothing
    python -m hkrd.jobs.repair_dividends --fix            # refile what is stored, no requests
    python -m hkrd.jobs.repair_dividends --fix --fetch    # and read what never was
    python -m hkrd.jobs.repair_dividends --fix --fetch --from 2026-09-01 --limit 5

WHAT HAPPENED. Until 25 Dec 2026 `ingest/dividends` matched a pool's label from its
start, and "2ND DOUBLE" starts with nothing it knew. On that day's copy of production
4,971 of the 9,897 QTT rows were doubles, trebles, Six Ups and Double and Triple
Trios, 272 more sat under TBL and 6 under TRIO, and the labelled row above each -- the
main dividend -- had been dropped.

TWO REMEDIES, AND THEY COST DIFFERENT THINGS.

  refile   No requests. A stored row's legs say which pool it was, and the race's own
           WIN dividend says whether it was the main one (`ingest.dividends.refile`).
           The row is written under its own pool and taken out from under the wrong
           one in a single transaction, so nothing is lost by stopping half way.

  fetch    ONE request per MEETING, because HKJC's all-results page carries every
           race's dividend table: about 640 for the whole archive where a page a race
           would be 5,500. It brings the main dividends, and with them whatever else
           those meetings lack: the Quartets declared for part of a $10 unit, which
           the old amount pattern refused (five, and 1st, 2nd, 5th, 6th and 27th of the
           4,978 then on file), and the 126 meetings never read for dividends at all.

A FETCHED PAGE IS CHECKED BEFORE IT IS STORED. HKJC answers a date it cannot serve
with some other page rather than an error, so one whose winners are not the winners on
file is refused whole. And a stored row HKJC's page does not have is reported, never
removed: that is the test of the refiling.

RESUMABLE. A meeting is asked for only while it lacks one of those, newest first, so a
run cut short has done the season in play and the next one carries on. Run it away from
race time, with `nice -n 19` on the machine.
"""
from __future__ import annotations

import argparse
import math
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hkrd.ingest._client import MIN_INTERVAL, FetchError
from hkrd.ingest.dividends import fetch_resultsall, refile
from hkrd.store import upsert
from hkrd.store.connect import Connection, db_path, get_conn, init_db, transaction

__all__ = ["Damage", "survey", "refile_stored", "read_meetings"]

# Meetings in a row HKJC may fail to answer for before the run stops. Every one costs
# three tries, and a host that is down is down for the next five hundred too.
GIVE_UP_AFTER = 3


@dataclass
class Damage:
    """What is wrong, in the units each remedy works in."""

    # Each with `to` and `kind`, what it is refiled as.
    misfiled: list[dict[str, Any]] = field(default_factory=list)
    # Rows that span races and cannot be placed: no such pool, or no WIN to go by.
    unplaced: list[dict[str, Any]] = field(default_factory=list)
    # What was never stored: race_date -> how many of its races are short of it.
    no_main: dict[str, int] = field(default_factory=dict)
    no_quartet: dict[str, int] = field(default_factory=dict)
    no_dividends: dict[str, int] = field(default_factory=dict)

    @property
    def dates(self) -> list[str]:
        """Meetings that need a request, newest first."""
        return sorted({*self.no_main, *self.no_quartet, *self.no_dividends}, reverse=True)

    def render(self) -> str:
        lines = ["", "  stored under the wrong pool, or without saying which dividend it is"]
        for (pool, to, kind), n in Counter(
                (r["pool"], r["to"], r["kind"]) for r in self.misfiled).most_common():
            lines.append(f"    {n:>6,}  {pool:<5} is {to} {kind}")
        lines.append(f"    {len(self.misfiled):>6,}  in all; no requests needed"
                     if self.misfiled else "    nothing")
        if self.unplaced:
            lines.append(f"    {len(self.unplaced):>6,}  CANNOT BE PLACED: " + ", ".join(
                f"{r['race_date']} R{r['race_no']} {r['pool']} {r['combination']}"
                for r in self.unplaced[:5]))
        lines.append("  never stored")
        if self.dates:
            lines += [f"    {sum(short.values()):>6,}  races with {what}, over {len(short):,} meetings"
                      for short, what in ((self.no_main, "no main double"),
                                          (self.no_quartet, "a First 4 and no Quartet"),
                                          (self.no_dividends, "no dividends at all")) if short]
            lines.append(f"    {len(self.dates):>6,}  requests, one a meeting: "
                         f"{math.ceil(len(self.dates) * MIN_INTERVAL / 60)} min at the least")
        else:
            lines.append("    nothing")
        return "\n".join(lines)


def _winners(conn: Connection, span: tuple[str, str]) -> dict[tuple[str, int], set[int]]:
    out: dict[tuple[str, int], set[int]] = defaultdict(set)
    for r in conn.execute("SELECT race_date, race_no, combination FROM dividends "
                          "WHERE pool = 'WIN' AND race_date BETWEEN ? AND ?", span):
        out[(r["race_date"], r["race_no"])].add(int(r["combination"]))
    return out


def survey(db: Path | None = None, *, first: str | None = None,
           last: str | None = None) -> Damage:
    """Read-only. Makes no requests."""
    span = (first or "0000", last or "9999")
    conn = get_conn(db if db is not None else db_path())
    try:
        init_db(conn)
        d = Damage()
        winners = _winners(conn, span)
        # A row this package's parser wrote says which dividend it is. One that spans
        # races and does not was stored by the prefix match.
        for r in conn.execute(
                "SELECT race_date, race_no, pool, combination, dividend_per_10 FROM dividends "
                "WHERE kind IS NULL AND instr(combination, '/') > 0 "
                "AND race_date BETWEEN ? AND ? ORDER BY race_date, race_no", span):
            to = refile(r["combination"], winners[(r["race_date"], r["race_no"])])
            if to is None:
                d.unplaced.append(dict(r))
            else:
                d.misfiled.append({**dict(r), "to": to[0], "kind": to[1]})

        # A double ends on every race of a card but the first. HKJC runs the First 4 and
        # the Quartet together or not at all, so one without the other is one dropped.
        for r in conn.execute("""
                WITH run AS (SELECT DISTINCT race_date, race_no FROM runners
                              WHERE place IS NOT NULL AND race_date BETWEEN ? AND ?),
                     won AS (SELECT DISTINCT race_date, race_no FROM dividends
                              WHERE pool = 'WIN'),
                     dbl AS (SELECT DISTINCT race_date, race_no FROM dividends
                              WHERE pool = 'DBL' AND kind = 'main'),
                     ff AS (SELECT DISTINCT race_date, race_no FROM dividends
                             WHERE pool = 'F4'),
                     qtt AS (SELECT DISTINCT race_date, race_no FROM dividends
                              WHERE pool = 'QTT' AND instr(combination, '/') = 0)
                SELECT run.race_date,
                       sum(won.race_no IS NULL) AS no_dividends,
                       sum(won.race_no IS NOT NULL AND run.race_no > 1
                           AND dbl.race_no IS NULL) AS no_main,
                       sum(ff.race_no IS NOT NULL AND qtt.race_no IS NULL) AS no_quartet
                  FROM run LEFT JOIN won USING (race_date, race_no)
                           LEFT JOIN dbl USING (race_date, race_no)
                           LEFT JOIN ff USING (race_date, race_no)
                           LEFT JOIN qtt USING (race_date, race_no)
                 GROUP BY run.race_date""", span):
            for short in ("no_main", "no_quartet", "no_dividends"):
                if r[short]:
                    getattr(d, short)[r["race_date"]] = r[short]
        return d
    finally:
        conn.close()


def refile_stored(rows: list[dict[str, Any]], db: Path | None = None) -> int:
    """Move each of `survey().misfiled` to its own pool. Returns how many moved.

    Where the meeting has been read again since the parser was fixed, HKJC's own row is
    already there: that one is kept as it is and only the misfiled copy goes.
    """
    conn = get_conn(db if db is not None else db_path())
    try:
        with transaction(conn, immediate=True):
            have = {tuple(r) for r in conn.execute(
                "SELECT race_date, race_no, pool, combination FROM dividends "
                "WHERE kind IS NOT NULL")}
            upsert.upsert_dividends(conn, [
                {**r, "pool": r["to"]} for r in rows
                if (r["race_date"], r["race_no"], r["to"], r["combination"]) not in have])
            conn.executemany(
                "DELETE FROM dividends WHERE race_date = ? AND race_no = ? AND pool = ? "
                "AND combination = ?",
                [(r["race_date"], r["race_no"], r["pool"], r["combination"])
                 for r in rows if r["pool"] != r["to"]])
        return len(rows)
    finally:
        conn.close()


def _read_meeting(conn: Connection, date: str, session) -> str:
    """Store one meeting off its all-results page and say what that did. Raises
    ValueError for a page that is not this meeting's."""
    notes: list[str] = []
    races = fetch_resultsall(date, session=session, notes=notes)
    won: dict[int, set[int]] = defaultdict(set)
    for r in conn.execute("SELECT race_no, horse_no FROM runners "
                          "WHERE race_date = ? AND place = 1", (date,)):
        won[r["race_no"]].add(r["horse_no"])
    page = {n: {int(r["combination"]) for r in rows if r["pool"] == "WIN"}
            for n, rows in races.items()}
    checked = [n for n, w in page.items() if w and n in won]
    wrong = [n for n in checked if page[n] != won[n]]
    if wrong or not checked:
        raise ValueError(
            f"the winners of race {wrong[0]} are {sorted(page[wrong[0]])} on the page and "
            f"{sorted(won[wrong[0]])} on file" if wrong else
            "the page has no dividends for a race that is on file")

    held = {r[0] for r in conn.execute(
        "SELECT race_no FROM races WHERE race_date = ?", (date,))}
    before = {(r["race_no"], r["pool"], r["combination"]): r["dividend_per_10"]
              for r in conn.execute("SELECT race_no, pool, combination, dividend_per_10 "
                                    "FROM dividends WHERE race_date = ?", (date,))}
    rows = [{**r, "race_date": date, "race_no": n}
            for n, got in races.items() if n in held for r in got]
    with transaction(conn):
        upsert.upsert_dividends(conn, rows)

    now = {(r["race_no"], r["pool"], r["combination"]): r["dividend_per_10"] for r in rows}
    new = sum(k not in before for k in now)
    changed = sum(before[k] != v for k, v in now.items() if k in before)
    not_there = [k for k in before if k not in now]
    line = (f"{date}: {len(now)} dividends on {len({k[0] for k in now})} races, "
            f"{new} of them new")
    if changed:
        line += f", {changed} amounts corrected"
    if extra := sorted(set(races) - held):
        line += f"; no race {' or '.join(map(str, extra))} on file to store the rest under"
    if not_there:
        line += f"; NOT ON HKJC'S PAGE: {not_there[:3]}"
    return "\n    ".join([line, *notes])


def read_meetings(dates: list[str], db: Path | None = None, *, session=None
                  ) -> Iterator[tuple[bool, str]]:
    """Read each date's dividends, one request each. Yields (went well, what was done)
    as it goes: a run of half an hour that prints at the end looks like one that hung."""
    conn = get_conn(db if db is not None else db_path())
    silent = 0
    try:
        for date in dates:
            try:
                line = _read_meeting(conn, date, session)
            except FetchError as exc:
                silent += 1
                yield False, f"{date}: NOT READ — {exc}"
                if silent == GIVE_UP_AFTER:
                    yield False, (f"stopped: HKJC did not answer for {silent} meetings in a "
                                  "row. Run it again and it carries on from here")
                    return
                continue
            except ValueError as exc:
                silent = 0
                yield False, f"{date}: REFUSED — {exc}"
                continue
            silent = 0
            yield True, line
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, default=None)
    ap.add_argument("--fix", action="store_true",
                    help="refile the stored rows; without it, report only")
    ap.add_argument("--fetch", action="store_true",
                    help="with --fix: then read what was never stored, one request a meeting")
    ap.add_argument("--from", dest="first", default=None, help="YYYY-MM-DD, the first meeting")
    ap.add_argument("--to", dest="last", default=None, help="YYYY-MM-DD, the last meeting")
    ap.add_argument("--limit", type=int, default=None,
                    help="most meetings to read, for a first cautious run")
    a = ap.parse_args(argv)
    if a.fetch and not a.fix:
        ap.error("--fetch writes, so it needs --fix")

    d = survey(a.db, first=a.first, last=a.last)
    print(d.render())
    if not a.fix:
        print("\n  nothing changed. --fix refiles; --fix --fetch reads the rest too")
        return 0

    print(f"\n  refiled {refile_stored(d.misfiled, a.db):,} rows")
    ok = not d.unplaced
    if a.fetch:
        for went_well, line in read_meetings(d.dates[:a.limit], a.db):
            ok = ok and went_well
            print(f"  {line}", flush=True)
    print("\n  what is left:")
    print(survey(a.db, first=a.first, last=a.last).render())
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
