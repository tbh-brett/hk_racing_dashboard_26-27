"""Rebuild runner_tags from runner_comments.

    python -m hkrd.jobs.rebuild_tags

Derived and droppable: delete every row and rerun, and the table comes back
identical.

Two readers write the table. The stewards' vocabulary (`derive/tags`) reads
every stored comment, both sources. The lane descriptors, namespaced 'lane:',
are read by `ingest/corunning.extract_lane_notes` from the Comments on Running
-- the scrape writes them as it stores the text (jobs/scrape_corunning), and
this job reads them again from the text it stored. Both have to be re-read
when their reader changes: on 15 Dec 2026 both stopped reading the gate
("from a wide draw") as a wide trip, and the scrape never re-reads a meeting
it has. Read again by the reader of the time, the stored text of Fly's 7 Dec
copy gave back exactly the lane tags the scrape had written, all 53,864, so
nothing but the reader changes when this job runs.

A lane tag on a run with no stored Comments on Running is left alone: there
is no text here to read it from, and this job must not delete work it cannot
reproduce.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from pathlib import Path

from hkrd.derive import tags as tagger
from hkrd.ingest import corunning
from hkrd.store.connect import db_path, get_conn, init_db, transaction


@dataclass
class TagReport:
    comments_read: int = 0
    tags_written: int = 0           # every row written, lane tags included
    lane_tags: int = 0
    by_kind: dict[str, int] = field(default_factory=dict)
    untagged: int = 0

    def render(self) -> str:
        pct = 100 * self.untagged / self.comments_read if self.comments_read else 0
        lines = [f"  comments read      {self.comments_read:>7,}",
                 f"  runner_tags rows   {self.tags_written:>7,}",
                 f"    of them lane:    {self.lane_tags:>7,}",
                 f"  untagged comments  {self.untagged:>7,}  ({pct:.1f}%)"]
        if self.by_kind:
            lines.append("  by kind:")
            lines += [f"    {k:<10} {v:>7,}" for k, v in sorted(
                self.by_kind.items(), key=lambda x: -x[1])]
        return "\n".join(lines)


_INSERT = ("INSERT INTO runner_tags (race_date, race_no, horse_no, tag, confidence) "
           "VALUES (?, ?, ?, ?, ?) "
           "ON CONFLICT (race_date, race_no, horse_no, tag) "
           "DO UPDATE SET confidence = excluded.confidence")


def rebuild(db: Path | None = None) -> TagReport:
    report = TagReport()
    conn = get_conn(db if db is not None else db_path())
    try:
        init_db(conn)
        rows = conn.execute(
            "SELECT race_date, race_no, horse_no, comment_text, source FROM runner_comments "
            "WHERE comment_text IS NOT NULL AND trim(comment_text) <> ''").fetchall()
        report.comments_read = len(rows)

        out: list[tuple] = []
        lanes: list[tuple] = []
        for r in rows:
            found = tagger.tag_comment(r["comment_text"])
            if not found:
                report.untagged += 1
            for t in found:
                report.by_kind[t.kind] = report.by_kind.get(t.kind, 0) + 1
                out.append((r["race_date"], r["race_no"], r["horse_no"],
                            t.name, t.confidence))
            if r["source"] == "corunning":
                lanes += [(t["race_date"], t["race_no"], t["horse_no"], t["tag"],
                           t["confidence"])
                          for t in corunning.lane_tag_rows(
                              r["race_date"], r["race_no"],
                              [{"horse_no": r["horse_no"], "comment": r["comment_text"]}])]
        if lanes:
            report.by_kind["lane"] = len(lanes)

        with transaction(conn):
            conn.execute("DELETE FROM runner_tags WHERE tag NOT LIKE 'lane:%'")
            # Only the lane tags this job can read again: those on a run whose
            # Comments on Running are stored.
            conn.execute(
                "DELETE FROM runner_tags WHERE tag LIKE 'lane:%' AND EXISTS ("
                "SELECT 1 FROM runner_comments c WHERE c.source = 'corunning' "
                "AND c.race_date = runner_tags.race_date AND c.race_no = runner_tags.race_no "
                "AND c.horse_no = runner_tags.horse_no "
                "AND c.comment_text IS NOT NULL AND trim(c.comment_text) <> '')")
            conn.executemany(_INSERT, out)
            conn.executemany(_INSERT, lanes)
        report.tags_written = len(out) + len(lanes)
        report.lane_tags = len(lanes)
    finally:
        conn.close()
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=None)
    a = ap.parse_args(argv)
    print(rebuild(a.db).render())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
