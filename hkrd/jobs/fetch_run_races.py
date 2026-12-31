"""A meeting's results so far, race by race, while it is still being run (Speed Map, TODAY'S RACES).

    python -m hkrd.jobs.fetch_run_races --date 2026-10-25
    python -m hkrd.jobs.fetch_run_races --quiet          # today; what cron runs

Every minute from cron since 8 Dec 2026, so a race's placings are stored within a
minute or two of HKJC posting them and the messenger's RESULT can go out
(docs/proposal-messenger.md). A minute with no race between its off and its
result asks HKJC nothing.

`scrape_meeting` fetches no results while a race is still to run, for the reason it gives: asked
about a race that has not been run, HKJC serves another meeting's page rather than a 404. So this
asks only about races that have gone off -- their pool shut (market_close) -- and have no result
stored, one page each, and stores a race only when its runners are the field this meeting declared
(`scrape_meeting._is_same_meeting`). A race just off whose result is not up yet says so and is
asked about again next time. The evening's full scrape upserts the same rows.

THE DIVIDENDS TOO, since 30 Dec 2026: the desk rolls part of a winning strike onto the next one
(`query/day_one`), so what a race paid has to be here before the next is run, not at seven in the
evening. Only the pools a strike and the desk are paid from; the rest wait for the full scrape.
They are on the page the placings came from, a minute or so behind them, so a race is asked about
until they are, and a table that cannot be read is left to the evening, which reports it.
"""
from __future__ import annotations

import argparse
import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

from hkrd.ingest import dividends as dividends_ingest, results as results_ingest
from hkrd.ingest._client import FetchError, NotFound
from hkrd.jobs.scrape_meeting import _is_same_meeting, _store_race
from hkrd.store import job_log, no_result, upsert
from hkrd.store.connect import StoreError, db_path, get_conn, init_db, transaction

__all__ = ["fetch", "fetch_paid", "FetchReport", "PAID_POOLS"]

PAID_POOLS = ("WIN", "PLACE", "QIN", "QPL")

_HK = dt.timezone(dt.timedelta(hours=8))
# From cron, a race is asked about for this long after its pool shut and then
# left to the evening's full scrape. Results are up within minutes, and a race
# HKJC called off says so on its page; one still without either after three
# hours is under a long inquiry.
GIVE_UP = dt.timedelta(hours=3)


@dataclass
class FetchReport:
    stored: list[int] = field(default_factory=list)
    paid: list[int] = field(default_factory=list)          # races whose dividends came in
    off: list[str] = field(default_factory=list)           # called off: there is no result
    waiting: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def render(self) -> str:
        bits = [f"stored R{', R'.join(map(str, self.stored))}"] if self.stored else []
        bits += [f"dividends R{', R'.join(map(str, self.paid))}"] if self.paid else []
        bits += self.off
        bits = bits or ["nothing new to store"]
        bits += self.waiting + self.errors
        return "; ".join(bits)


def fetch(date: str, db: Path | None = None, *, session=None,
          closed_since: str | None = None) -> FetchReport:
    """`closed_since` (Hong Kong time, as `market_close` writes it) leaves out
    a race whose pool shut before it: a void race never gets a result, and the
    minute cron must not ask HKJC about it until midnight."""
    report = FetchReport()
    conn = get_conn(db if db is not None else db_path())
    try:
        init_db(conn)
        rows = conn.execute("""
            SELECT r.race_no, r.venue FROM races r
             WHERE r.race_date = ? AND r.no_result IS NULL
               AND EXISTS (SELECT 1 FROM market_close m WHERE m.race_date = r.race_date AND m.race_no = r.race_no
                              AND m.closed_at >= ?)
               AND NOT EXISTS (SELECT 1 FROM runners u WHERE u.race_date = r.race_date AND u.race_no = r.race_no
                                  AND u.place IS NOT NULL)
             ORDER BY r.race_no""", (date, closed_since or "")).fetchall()
        declared: dict[int, set[str]] = {}
        for r in conn.execute("SELECT race_no, horse_name FROM runners WHERE race_date = ?", (date,)):
            declared.setdefault(r[0], set()).add((r[1] or "").strip().upper())
        for race_no, venue in rows:
            try:
                race = results_ingest.fetch_race(date, venue, race_no, session=session)
            except results_ingest.VoidRace as e:
                if e.word is None:              # a page that is not shown to be this race's
                    report.waiting.append(f"R{race_no}: result not up yet (VoidRace)")
                    continue
                with transaction(conn):
                    no_result.declare(conn, date, race_no, e.word)
                report.off.append(f"R{race_no}: declared {e.word}, no result")
                continue
            except (NotFound, FetchError, results_ingest.ResultsError) as e:
                report.waiting.append(f"R{race_no}: result not up yet ({type(e).__name__})")
                continue
            if not race.get("runners") or not _is_same_meeting(race, declared):
                # HKJC served a page for a race whose result is not published: another meeting's
                report.waiting.append(f"R{race_no}: result not up yet")
                continue
            try:
                with transaction(conn):
                    _store_race(conn, date, race)
                    upsert.upsert_comments(conn, [
                        {"race_date": date, "race_no": race_no, "horse_no": i["horse_no"],
                         "comment_text": i["comment"], "source": "incident"} for i in race.get("incidents") or []])
            except StoreError as e:
                report.errors.append(f"R{race_no}: not stored -- {type(e).__name__}: {e}")
                continue
            report.stored.append(race_no)
    finally:
        conn.close()
    return report


def fetch_paid(date: str, db: Path | None = None, *, session=None, closed_since: str | None = None,
               report: FetchReport | None = None) -> FetchReport:
    """The dividends of each race whose placings are stored and whose dividends are not. Its
    placings were checked against the declared field, so the page is this meeting's."""
    report = report or FetchReport()
    conn = get_conn(db if db is not None else db_path())
    try:
        init_db(conn)
        rows = conn.execute("""
            SELECT r.race_no, r.venue FROM races r
             WHERE r.race_date = ?
               AND EXISTS (SELECT 1 FROM market_close m WHERE m.race_date = r.race_date AND m.race_no = r.race_no
                              AND m.closed_at >= ?)
               AND EXISTS (SELECT 1 FROM runners u WHERE u.race_date = r.race_date AND u.race_no = r.race_no
                              AND u.place IS NOT NULL)
               AND NOT EXISTS (SELECT 1 FROM dividends d WHERE d.race_date = r.race_date AND d.race_no = r.race_no
                                  AND d.pool = 'PLACE')
             ORDER BY r.race_no""", (date, closed_since or "")).fetchall()
        for race_no, venue in rows:
            try:
                got = [d for d in dividends_ingest.fetch_race(date, venue, race_no, session=session)
                       if d["pool"] in PAID_POOLS]
            except (NotFound, FetchError, dividends_ingest.DividendsError) as e:
                report.waiting.append(f"R{race_no}: dividends not up yet ({type(e).__name__})")
                continue
            if not any(d["pool"] == "PLACE" for d in got):
                report.waiting.append(f"R{race_no}: dividends not up yet")
                continue
            with transaction(conn):
                upsert.upsert_dividends(conn, [{**d, "race_date": date, "race_no": race_no} for d in got])
            report.paid.append(race_no)
    finally:
        conn.close()
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", help="YYYY-MM-DD (default: today in Hong Kong)")
    ap.add_argument("--db", type=Path, default=None)
    ap.add_argument("--quiet", action="store_true",
                    help="say nothing when no race was waiting for its result")
    a = ap.parse_args(argv)
    now = dt.datetime.now(_HK)
    date = a.date or now.date().isoformat()
    # Today (from cron): only races shut within GIVE_UP. A named date: all of them.
    since = (now - GIVE_UP).replace(tzinfo=None, microsecond=0).isoformat() if a.date is None else None
    r = fetch_paid(date, a.db, closed_since=since, report=fetch(date, a.db, closed_since=since))
    if r.stored or r.paid or r.errors:
        # A result stored or refused is worth a row: the messenger's failure
        # check reads job_runs. A minute with nothing waiting is not.
        conn = get_conn(a.db if a.db is not None else db_path())
        try:
            with transaction(conn):
                job_log.record_source(conn, "fetch_run_races", ok=not r.errors,
                                      detail=f"{date}: {r.render()}")
        finally:
            conn.close()
    if not (a.quiet and not r.stored and not r.paid and not r.errors and not r.waiting):
        print(f"{date}: {r.render()}")
    return 1 if r.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
