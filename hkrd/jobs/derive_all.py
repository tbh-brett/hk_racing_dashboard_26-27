"""Recompute the derived tables from raw. PROMPTS.md Phase 2.

    python -m hkrd.jobs.derive_all                    # everything
    python -m hkrd.jobs.derive_all --only pace
    python -m hkrd.jobs.derive_all --date 2026-07-15 --only pace

The spec's requirement, and the reason this exists: "`--date 2026-07-15 --only
pace` must DELETE existing pace rows for that date and recompute from raw."
Delete-then-recompute, not upsert: a runner that should no longer have a pace
row -- because the race was re-scraped shorter, or the sectionals turned out
malformed -- must lose it. An upsert would leave the stale row behind, and a
stale derived row is indistinguishable from a current one at read time.

`runner_pace` was populated once by a script that never became a job, so the
table could not be rebuilt after a raw-data fix. That is the exact failure mode
this package exists to remove, and it is why pace is here rather than in
whatever produced it the first time.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from pathlib import Path

from hkrd.derive import pace as pace_d
from hkrd.store.connect import db_path, get_conn, init_db, transaction

__all__ = ["rebuild_pace", "run", "run_landed", "reread_trips"]

STEPS = ("pace", "tempo", "et", "sarr", "tags", "trip")


@dataclass
class DeriveReport:
    written: dict[str, int] = field(default_factory=dict)
    skipped: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def merge(self, sub: DeriveReport) -> None:
        for k, v in sub.written.items():
            self.written[k] = self.written.get(k, 0) + v
        for k, v in sub.skipped.items():
            self.skipped[k] = self.skipped.get(k, 0) + v
        self.errors.extend(sub.errors)

    def render(self) -> str:
        lines = [f"  {k:<18} {v:>7,} rows" for k, v in self.written.items()]
        lines += [f"  skipped, {k:<9} {v:>7,}" for k, v in self.skipped.items() if v]
        if self.errors:
            lines.append(f"  ERRORS             {len(self.errors):>7}")
            lines += [f"    {e}" for e in self.errors[:10]]
        return "\n".join(lines)


def rebuild_pace(db: Path | None = None, *, date: str | None = None,
                 report: DeriveReport | None = None) -> DeriveReport:
    """Sectional-derived pace for every race, or one date's races."""
    report = report or DeriveReport()
    conn = get_conn(db if db is not None else db_path())
    try:
        init_db(conn)
        sql = ("SELECT race_date, race_no, distance FROM races "
               "WHERE distance IS NOT NULL")
        params: list = []
        if date:
            sql += " AND race_date = ?"
            params.append(date)
        races = conn.execute(sql + " ORDER BY race_date, race_no", params).fetchall()

        rows: list[tuple] = []
        malformed = 0
        incomplete = 0
        for race in races:
            runners = [dict(r) for r in conn.execute(
                "SELECT horse_no, section_times, running_positions, finish_time "
                "FROM runners WHERE race_date = ? AND race_no = ?",
                (race["race_date"], race["race_no"]))]
            if not runners:
                continue
            try:
                computed = pace_d.race_pace_rows(runners, race["distance"])
            except pace_d.PaceError as exc:
                # Named, counted, and skipped -- never silently defaulted. A
                # race with unreadable sectionals has no pace, which is
                # different from a race that was run evenly.
                report.errors.append(
                    f"{race['race_date']} R{race['race_no']}: {exc}")
                malformed += 1
                continue
            for row in computed:
                # An incomplete runner still gets a row: its figures are null
                # because it did not finish, but pace_style comes from the
                # running positions and is real. A row of nulls and no row at
                # all are different answers, and only one of them says "this
                # horse pulled up".
                if row.get("incomplete"):
                    incomplete += 1
                rows.append((
                    race["race_date"], race["race_no"], row["horse_no"],
                    row.get("sec_400"), row.get("early_pace"), row.get("late_pace"),
                    row.get("early_dev"), row.get("late_dev"), row.get("ssi"),
                    row.get("pace_style"), pace_d.DERIVE_VERSION))

        with transaction(conn):
            if date:
                conn.execute("DELETE FROM runner_pace WHERE race_date = ?", (date,))
            else:
                conn.execute("DELETE FROM runner_pace")
            conn.executemany(
                "INSERT INTO runner_pace (race_date, race_no, horse_no, sec_400, "
                "early_pace, late_pace, early_dev, late_dev, ssi, pace_style, "
                "derive_version) VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        report.written["runner_pace"] = len(rows)
        report.skipped["pace"] = malformed
        if incomplete:
            report.skipped["pace, non-finishers"] = incomplete
    finally:
        conn.close()
    return report


def run(db: Path | None = None, *, date: str | None = None,
        only: tuple[str, ...] = STEPS) -> DeriveReport:
    report = DeriveReport()
    target = db if db is not None else db_path()

    if "pace" in only:
        rebuild_pace(target, date=date, report=report)
    if "tempo" in only:
        # After pace, from the same sectionals: how fast each RACE was run,
        # against HKJC's standard for it (derive/tempo).
        from hkrd.jobs import rebuild_tempo
        out = rebuild_tempo.rebuild(target, date=date)
        report.written["race_tempo"] = out.rows_written
        key = ("tempo, no HKJC standards stored (scrape_standards)"
               if out.missing_standards else "tempo, no standard")
        report.skipped[key] = out.no_standard
        report.errors += out.errors
    if "et" in only:
        from hkrd.jobs import rebuild_et
        out = rebuild_et.rebuild(target)
        report.written["runner_et"] = out.rows_written
        report.errors += out.errors
    if "sarr" in only:
        from hkrd.jobs import rebuild_sarr
        out = rebuild_sarr.rebuild(target, date=date)
        report.written["runner_sarr"] = out.rows_written
        report.written["sarr_component"] = out.component_rows
        # Not skipped any more -- a runner SARR declines gets a row saying so.
        # The key stays "skipped" because the strip that reads it asks "how
        # many did this step not produce a figure for", which is unchanged.
        report.skipped["sarr"] = (out.unrated_no_history
                                  + out.unrated_no_distance
                                  + out.unrated_no_value)
    if "tags" in only:
        from hkrd.jobs import rebuild_tags
        out = rebuild_tags.rebuild(target)
        report.written["runner_tags"] = out.tags_written
    if "trip" in only:
        # The 2D trip of each run from its Comments on Running (derive/trip), which the
        # race-shape models and the simulator's tables read. Per date, like pace.
        from hkrd.jobs import rebuild_trip
        out = rebuild_trip.rebuild(target, date=date)
        report.written["runner_trip"] = out.rows_written
        report.written["race_trip"] = out.races_written
    return report


def run_landed(db: Path | None = None, *, dates: list[str]) -> DeriveReport:
    """What a night that landed results for `dates` needs, and no more.

    The nightly job used to rebuild everything whenever anything landed, and
    SARR alone is 87s of that on the full archive -- several times on a race
    day, on a single shared CPU the dashboard is also serving from. Most of it
    rewrote numbers that could not have changed:

      pace, tempo, trip  per race: only the meetings that landed
      SARR         walk-forward, so a result can move only the races AFTER it.
                   Every settled meeting from the earliest landed date on --
                   usually just the one -- which also covers a late meeting
                   landing after a later one was scored without it. Upcoming
                   cards are rescored by the nightly job itself.
      ET, tags     the whole archive, as before: ET's pars move with every
                   meeting and the tags rebuild has no per-date form. 13s.
    """
    report = DeriveReport()
    target = db if db is not None else db_path()
    if not dates:
        return report
    merge = report.merge
    for date in sorted(set(dates)):
        merge(run(target, date=date, only=("pace", "tempo", "trip")))
    conn = get_conn(target)
    try:
        settled = [r[0] for r in conn.execute(
            "SELECT DISTINCT race_date FROM runners WHERE place IS NOT NULL "
            "AND race_date >= ? ORDER BY race_date", (min(dates),))]
    finally:
        conn.close()
    for date in settled:
        merge(run(target, date=date, only=("sarr",)))
    merge(run(target, only=("et", "tags")))
    return report


def reread_trips(db: Path | None = None) -> tuple[list[str], DeriveReport]:
    """Read again the trips of every meeting whose Comments on Running landed after they were read.

    A meeting's trips are first read on results night (`run_landed`), from HKJC's placeholder,
    because the comments are written up five to eight days later. When they landed, the nightly
    job rebuilt the tags and nothing else, so every meeting from 21 Oct to 4 Nov 2026 kept
    `has_comment` 0 on every run with its comments sitting in the table: 577 runs whose lane,
    cover and traffic the Speed Map's shape models read as never stated, and a simulator whose
    record on them could not be scored. Nothing failed, and the coverage check could not see it:
    the rows were there, read too early.

    So the question is asked of the database rather than of the night's landings -- comments
    stored by `jobs/repair` or by hand are read too -- and a meeting still unread after its rebuild
    is an error, never a quiet loop. Returns the dates read and what was written."""
    from hkrd.derive import trip as trip_d
    from hkrd.store import shape as shape_store

    target = db if db is not None else db_path()

    def unread() -> list[str]:
        conn = get_conn(target)
        try:
            init_db(conn)
            return sorted({d for d, text in shape_store.trip_unread(conn) if trip_d.is_comment(text)})
        finally:
            conn.close()

    report = DeriveReport()
    dates = unread()
    for date in dates:
        report.merge(run(target, date=date, only=("trip",)))
    still = set(unread()) & set(dates)
    report.errors += [f"{d}: comments on running stored, but its trips still read none after "
                      "re-reading them" for d in sorted(still)]
    return dates, report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=None)
    ap.add_argument("--date", default=None, help="one meeting; omit for all")
    ap.add_argument("--only", default=None,
                    help=f"comma-separated subset of {', '.join(STEPS)}")
    a = ap.parse_args(argv)

    only = tuple(s.strip() for s in a.only.split(",")) if a.only else STEPS
    unknown = [s for s in only if s not in STEPS]
    if unknown:
        print(f"unknown step(s): {', '.join(unknown)}")
        return 2
    # Order matters: SARR reads pace, so a partial run must not silently score
    # against the previous version's rows.
    if "sarr" in only and "pace" not in only and a.date is None:
        print("  note: rebuilding sarr without pace — sarr reads runner_pace")

    report = run(a.db, date=a.date, only=only)
    print(report.render())
    return 1 if report.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
