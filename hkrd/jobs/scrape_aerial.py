"""Read HKJC's aerial stills for this season's settled races (ingest/aerial, derive/aerial).

HKJC publishes a race's still about a week after the meeting. Every night this looks for the
stills of races at least MIN_AGE days old that it has not read: one request a race, a pause
between them, a still not there yet looked for again the next night. Each still read is stored
as its discs (aerial_disc) and matched to the runners (aerial_position) at once.

    python -m hkrd.jobs.scrape_aerial [--db PATH] [--since YYYY-MM-DD]

Without --since it walks the current season from 1 September -- the stills began in 2026/27,
so there is nothing earlier to find.
"""
from __future__ import annotations

import argparse
import time
from dataclasses import dataclass, field
from datetime import date as Date
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from hkrd.derive import aerial as derive_aerial
from hkrd.ingest import aerial as ingest_aerial
from hkrd.store import aerial as store
from hkrd.store.connect import get_conn, init_db, transaction

__all__ = ["run", "main", "Report", "MIN_AGE", "PAUSE"]

MIN_AGE = 3               # days after the meeting before a still is worth looking for
RETRY = timedelta(hours=20)
PAUSE = 1.0               # seconds between requests to HKJC


@dataclass
class Report:
    looked: int = 0
    read: int = 0
    missing: int = 0
    discs: int = 0
    positions: int = 0
    errors: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        return [f"  stills looked for   {self.looked:>6,}",
                f"  read                {self.read:>6,}  ({self.discs:,} discs, {self.positions:,} runner positions)",
                f"  not published yet   {self.missing:>6,}",
                *(f"  ERROR {e}" for e in self.errors[:10])]


def _season_start(today: Date) -> str:
    return f"{today.year if today.month >= 9 else today.year - 1}-09-01"


def run(db: Path | None = None, *, today: Date | None = None, since: str | None = None,
        session: requests.Session | None = None, pause: float = PAUSE) -> Report:
    today = today or Date.today()
    now = datetime.now(timezone.utc)
    rep = Report()
    s = session or requests.Session()
    conn = get_conn(db)
    try:
        init_db(conn)
        races = store.to_look_for(conn, since=since or _season_start(today),
                                  until=(today - timedelta(days=MIN_AGE)).isoformat(),
                                  retry_before=(now - RETRY).isoformat(timespec="seconds"))
        for k, r in enumerate(races):
            if k and pause:
                time.sleep(pause)
            rep.looked += 1
            label = f"{r['race_date']} R{r['race_no']}"
            try:
                image = ingest_aerial.fetch(r["race_date"], r["race_no"], session=s)
                read = None if image is None else ingest_aerial.read(
                    image, r["venue"], straight=(r["venue"] == "ST" and r["surface"] == "Turf" and r["distance"] == 1000))
            except (requests.RequestException, ValueError, OSError) as e:
                rep.errors.append(f"{label}: {e}")
                continue
            with transaction(conn):
                rep.discs += store.save_read(conn, r["race_date"], r["race_no"],
                                             looked_at=now.isoformat(timespec="seconds"), read=read)
                if read is None:
                    rep.missing += 1
                    continue
                rep.read += 1
                rows = derive_aerial.assign(store.discs(conn, r["race_date"], r["race_no"]),
                                            store.runners(conn, r["race_date"], r["race_no"]), r["distance"], r["venue"])
                rep.positions += store.save_positions(conn, r["race_date"], r["race_no"], rows)
    finally:
        conn.close()
    return rep


def rederive(db: Path | None = None) -> int:
    """Match every still already read to its runners again (aerial_position is derived: a change
    to derive/aerial rebuilds it from the stored discs without asking HKJC for anything)."""
    n = 0
    conn = get_conn(db)
    try:
        init_db(conn)
        for r in store.races_read(conn):
            with transaction(conn):
                n += store.save_positions(conn, r["race_date"], r["race_no"], derive_aerial.assign(
                    store.discs(conn, r["race_date"], r["race_no"]), store.runners(conn, r["race_date"], r["race_no"]),
                    r["distance"], r["venue"]))
    finally:
        conn.close()
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=None)
    ap.add_argument("--since", default=None, help="first race date to look for (YYYY-MM-DD)")
    ap.add_argument("--rederive", action="store_true", help="only match the stills already read again")
    a = ap.parse_args(argv)
    if a.rederive:
        print(f"scrape_aerial: {rederive(a.db):,} runner positions matched again")
        return 0
    rep = run(a.db, since=a.since)
    print("scrape_aerial:")
    print("\n".join(rep.lines()))
    return 1 if rep.errors and not rep.read else 0


if __name__ == "__main__":
    raise SystemExit(main())
