"""Read the meetings just run again, in full: the Results button, on a schedule.

    python -m hkrd.jobs.reread_meetings               # meetings run in the last 4 days
    python -m hkrd.jobs.reread_meetings --back 3
    python -m hkrd.jobs.reread_meetings --dry-run     # name them, fetch nothing

WHAT IT REPLACES. From September to November the Results button was pressed by
hand on most Monday and Thursday mornings, between 10:00 and 11:30, for the
meeting just run (job_runs on production). `ops/crontab` now does it at 09:15,
followed by a run of `nightly`, which fetches the next card as the Card button
did.

WHY NIGHTLY DOES NOT DO THIS ALREADY. `nightly` reads a meeting until its
results, dividends and sectionals are in, which is race night, and from then on
asks HKJC only for the comments on running. It never reads the results page
again, so the stewards' report is whatever was there that night. This reads
the meeting exactly as the button does -- `scrape_meeting` with `post_race`:
card, results with the stewards' report, comments on running, dividends, vet
records -- and then derives what those can move. Every write is an upsert, so a
meeting that has not changed writes the same rows again and nothing more.

WHICH MEETINGS. Every meeting stored in the `back` days before today with at
least one result. The database knows which dates were race days, so nothing is
probed. Today is never included: a meeting today is still being run, and it is
`nightly`'s. A meeting with no results at all is `nightly`'s too: it is still
inside that job's window and is retried there.
"""
from __future__ import annotations

import argparse
import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

from hkrd.jobs import derive_all, scrape_meeting as scrape_job
from hkrd.store import job_log
from hkrd.store.connect import db_path, get_conn, init_db

__all__ = ["RereadReport", "recent_meetings", "run"]

# Monday back to Thursday. The crontab passes --back itself, so each weekday is
# read once a week: Monday covers Thursday to Sunday, Thursday covers Monday to
# Wednesday.
DEFAULT_BACK = 4


@dataclass
class RereadReport:
    """Row counts per meeting. A morning with nothing to read says so."""

    meetings: list[tuple[str, str]] = field(default_factory=list)
    read: list[str] = field(default_factory=list)
    derived: str = ""
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def render(self) -> str:
        lines = [f"  meetings           {len(self.meetings):>6}"]
        lines += [f"    {d} {v}" for d, v in self.meetings]
        lines.append(f"  read               {len(self.read):>6}")
        lines += [f"    {r}" for r in self.read]
        if self.derived:
            lines.append("  derived")
            lines += [f"  {line}" for line in self.derived.splitlines()]
        if self.warnings:
            lines.append(f"  not available      {len(self.warnings):>6}")
            lines += [f"    {w}" for w in self.warnings[:8]]
        if self.errors:
            lines.append(f"  ERRORS             {len(self.errors):>6}")
            lines += [f"    {e}" for e in self.errors[:10]]
        return "\n".join(lines)

    def one_line(self) -> str:
        """What goes in job_runs.detail."""
        if self.errors:
            return f"{len(self.errors)} error(s): {self.errors[0][:160]}"
        if self.read:
            return "; ".join(self.read)
        return "no meeting run in the window"


def recent_meetings(db: Path | None = None, *, today: dt.date,
                    back: int = DEFAULT_BACK) -> list[tuple[str, str]]:
    """(date, venue) of every meeting with a result in the `back` days before
    `today`, oldest first. Makes no requests."""
    since = (today - dt.timedelta(days=back)).isoformat()
    conn = get_conn(db if db is not None else db_path())
    try:
        init_db(conn)
        rows = conn.execute(
            "SELECT DISTINCT ra.race_date, ra.venue FROM races ra "
            "WHERE ra.race_date >= ? AND ra.race_date < ? "
            "  AND EXISTS (SELECT 1 FROM runners ru "
            "              WHERE ru.race_date = ra.race_date "
            "                AND ru.race_no = ra.race_no "
            "                AND ru.place IS NOT NULL) "
            "ORDER BY ra.race_date, ra.venue",
            (since, today.isoformat())).fetchall()
        return [(r["race_date"], r["venue"]) for r in rows]
    finally:
        conn.close()


def run(db: Path | None = None, *, today: dt.date | None = None,
        back: int = DEFAULT_BACK, dry_run: bool = False, derive: bool = True,
        session=None) -> RereadReport:
    """Read each recent meeting again in full, then derive the dates that
    landed."""
    today = today or dt.date.today()
    report = RereadReport(meetings=recent_meetings(db, today=today, back=back))
    if dry_run:
        return report

    landed: list[str] = []
    for date, venue in report.meetings:
        got = scrape_job.scrape_meeting(date, venue, post_race=True, db=db,
                                        session=session)
        report.warnings.extend(f"{date} {venue}: {w}" for w in got.warnings)
        report.errors.extend(f"{date} {venue}: {e}" for e in got.errors)
        if not got.races:
            # The database says this meeting was run. Coming back with no
            # races is a failure even when the scrape gave no reason.
            if not got.errors:
                report.errors.append(
                    f"{date} {venue}: the database has results for this "
                    "meeting but the re-read returned no races")
            continue
        landed.append(date)
        report.read.append(
            f"{date} {venue}: {got.races} races, {got.runners} runners, "
            f"{got.comments} comments, {got.dividends} dividends, "
            f"{got.vet_records} vet records")

    if derive and landed:
        # What `nightly` runs when results land, and for the same reason: a
        # new stewards' report or comment changes the tags, and the rest is
        # bounded to what these dates can move (`derive_all.run_landed`).
        out = derive_all.run_landed(db, dates=landed)
        report.derived = out.render()
        report.errors.extend(out.errors)
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=None)
    ap.add_argument("--back", type=int, default=DEFAULT_BACK,
                    help="days before today to look for meetings run")
    ap.add_argument("--dry-run", action="store_true",
                    help="name the meetings and make no requests")
    ap.add_argument("--no-derive", action="store_true")
    a = ap.parse_args(argv)

    if a.dry_run:
        print(run(a.db, back=a.back, dry_run=True).render())
        return 0

    with job_log.running("reread_meetings", a.db) as outcome:
        report = run(a.db, back=a.back, derive=not a.no_derive)
        outcome["ok"] = report.ok
        outcome["detail"] = report.one_line()
    print(report.render())
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
