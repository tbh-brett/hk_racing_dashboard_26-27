"""Rebuild `race_tempo` -- how fast each race was run -- from raw.

    python -m hkrd.jobs.rebuild_tempo
    python -m hkrd.jobs.rebuild_tempo --date 2026-09-23

Derived and droppable: delete-then-insert for the dates it covers, like every
step in `jobs/derive_all`. Reads the runners' own sectionals, the races'
course, distance, class and winning time, and HKJC's standards
(`jobs/scrape_standards`). See `derive/tempo` for what is measured.

A date rebuild still reads every earlier race's winning time: a race's day is
read from its OTHER races, and a thin day from the surface's last three
meetings, so one date's reading needs more than that date.
"""
from __future__ import annotations

import argparse
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from hkrd.derive import tempo as tempo_d
from hkrd.store.coerce import parse_section_times
from hkrd.store.connect import db_path, get_conn, init_db, transaction

__all__ = ["rebuild", "TempoReport"]

_COLS = ("race_date", "race_no", "standard_class", "standard_exact",
         "leader_sections", "early_to", "early_time", "early_std", "variant",
         "variant_source", "early_allow",
         "early_dev", "early_dev_400", "late_time", "late_std", "late_dev",
         "band", "derive_version")


@dataclass
class TempoReport:
    rows_written: int = 0
    no_standard: int = 0
    no_sections: int = 0
    stood_in: int = 0
    # How each race's day was read: from the day's other races, from the
    # surface's recent meetings (a thin day), or not at all.
    day_read: int = 0
    recent_read: int = 0
    no_day: int = 0
    # No HKJC standards stored yet: every race is skipped, and said to be.
    # Not an error -- a card scrape before the first weekly refresh has
    # nothing wrong with it -- but never silent either.
    missing_standards: bool = False
    errors: list[str] = field(default_factory=list)


def rebuild(db: Path | None = None, *, date: str | None = None) -> TempoReport:
    report = TempoReport()
    conn = get_conn(db if db is not None else db_path())
    try:
        init_db(conn)
        standards = {(r["venue"], r["surface"], r["distance"], r["class_key"]): dict(r)
                     for r in conn.execute("SELECT * FROM standard_times")}
        if not standards:
            report.missing_standards = True
            report.no_standard = conn.execute(
                "SELECT count(*) FROM races" + (" WHERE race_date = ?" if date else ""),
                [date] if date else []).fetchone()[0]
            return report
        where, params = ("AND a.race_date = ?", [date]) if date else ("", [])
        # Every race's winning time, through the date asked for: the day
        # variants need the day's other races and the surface's recent days.
        races = conn.execute(f"""
            SELECT a.race_date, a.race_no, a.venue, a.surface, a.distance, a.race_class,
                   (SELECT min(finish_time) FROM runners w WHERE w.race_date = a.race_date
                     AND w.race_no = a.race_no AND w.place = 1) winner_time
              FROM races a
             WHERE a.distance IS NOT NULL AND a.venue IS NOT NULL
               {"AND a.race_date <= ?" if date else ""}
               AND EXISTS (SELECT 1 FROM runners r WHERE r.race_date = a.race_date
                              AND r.race_no = a.race_no AND r.place IS NOT NULL)
             ORDER BY a.race_date, a.race_no""", params).fetchall()
        sections: dict[tuple[str, int], list] = defaultdict(list)
        for r in conn.execute(f"""
            SELECT r.race_date, r.race_no, r.section_times FROM runners r
              JOIN races a ON a.race_date = r.race_date AND a.race_no = r.race_no
             WHERE r.place IS NOT NULL AND r.section_times IS NOT NULL
               AND r.section_times <> '' {where}""", params):
            try:
                sections[(r["race_date"], r["race_no"])].append(
                    parse_section_times(r["section_times"]))
            except ValueError as exc:
                report.errors.append(f"{r['race_date']} R{r['race_no']}: {exc}")

        picked = {}
        by_day: dict[tuple[str, str, str], list] = defaultdict(list)
        for race in races:
            surface = race["surface"] or "Turf"
            std, exact = tempo_d.pick_standard(standards, race["venue"], surface,
                                               race["distance"], race["race_class"])
            picked[(race["race_date"], race["race_no"])] = (std, exact)
            by_day[(race["race_date"], race["venue"], surface)].append(
                (race["race_no"], tempo_d.winner_ratio(
                    race["winner_time"], std["standard_time"] if std else None)))
        variants = _variants(by_day)
        races = [r for r in races if not date or r["race_date"] == date]

        rows = []
        for race in races:
            key = (race["race_date"], race["race_no"])
            std, exact = picked[key]
            if not std:
                report.no_standard += 1
                continue
            variant, source = variants.get(key, (None, None))
            got = tempo_d.tempo(dict(race), sections.get(key, []), std, exact,
                                variant, source)
            if got is None:
                report.no_sections += 1
                continue
            report.stood_in += int(not exact)
            report.day_read += int(source == "day")
            report.recent_read += int(source == "recent")
            report.no_day += int(source is None)
            rows.append(tuple(got[c] for c in _COLS))

        with transaction(conn):
            if date:
                conn.execute("DELETE FROM race_tempo WHERE race_date = ?", (date,))
            else:
                conn.execute("DELETE FROM race_tempo")
            conn.executemany(
                f"INSERT INTO race_tempo ({', '.join(_COLS)}) "
                f"VALUES ({', '.join('?' for _ in _COLS)})", rows)
        report.rows_written = len(rows)
    finally:
        conn.close()
    return report


def _variants(by_day: dict[tuple[str, str, str], list]
              ) -> dict[tuple[str, int], tuple[float | None, str | None]]:
    """Each race's day reading and where it came from, keyed (date, race_no).

    `by_day` maps (date, venue, surface) to that day's (race_no, winner_ratio)
    pairs. A race reads its day's OTHER races; a day too thin for that reads
    the surface's last meetings, every one strictly before it."""
    out: dict[tuple[str, int], tuple[float | None, str | None]] = {}
    history: dict[tuple[str, str], list[float]] = defaultdict(list)
    for (day, venue, surface) in sorted(by_day):
        pairs = by_day[(day, venue, surface)]
        ratios = [r for _, r in pairs]
        recent = tempo_d.recent_variant(history[(venue, surface)])
        for (race_no, _), own in zip(pairs, tempo_d.day_variants(ratios)):
            if own is not None:
                out[(day, race_no)] = (own, "day")
            elif recent is not None:
                out[(day, race_no)] = (recent, "recent")
            else:
                out[(day, race_no)] = (None, None)
        present = [r for r in ratios if r is not None]
        if present:
            history[(venue, surface)].append(statistics.median(present))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=None)
    ap.add_argument("--date", default=None)
    a = ap.parse_args(argv)
    r = rebuild(a.db, date=a.date)
    print(f"  race_tempo         {r.rows_written:>7,} rows")
    print(f"  no HKJC standard   {r.no_standard:>7,} races")
    print(f"  no sectionals      {r.no_sections:>7,} races")
    print(f"  neighbouring class {r.stood_in:>7,} races (HKJC publishes no figure for theirs)")
    print(f"  day read from      {r.day_read:>7,} races' own meetings, "
          f"{r.recent_read:,} from the surface's last meetings, {r.no_day:,} not at all")
    if r.missing_standards:
        print("  no HKJC standard times stored — run python -m hkrd.jobs.scrape_standards")
    for e in r.errors[:10]:
        print(f"  ERROR {e}")
    return 1 if (r.errors or r.missing_standards) and not r.rows_written else 0


if __name__ == "__main__":
    raise SystemExit(main())
