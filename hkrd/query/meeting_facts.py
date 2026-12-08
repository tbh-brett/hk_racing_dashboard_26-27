"""The facts behind the messages around a meeting (phase 3): what the card,
the Briefing, the trials and the comments on running already say, gathered for
a phone. Nothing is computed here that a page does not already show.
"""
from __future__ import annotations

from typing import Any

from hkrd.query import banker_review, briefing, race_facts, trial_card, trials
from hkrd.store.connect import Connection

__all__ = ["card_out", "eve", "eve_race", "morning", "trials_book", "comments_in",
           "WATCH_BANDS"]

WATCH_BANDS = ("STANDOUT", "POSITIVE")
MAX_WATCH = 8
MAX_COMMENTS = 12


def _book_names(conn: Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT horse_name FROM blackbook WHERE status = 'active'")}


def _watch(conn: Connection, date: str) -> list[dict[str, Any]]:
    """Declared runners with a trial since their last run and no note of his:
    every book horse, and anyone else whose trial read standout or positive."""
    card = trial_card.meeting(date, conn=conn)
    out = []
    for race in card.get("races", []):
        for r in race.get("runners", []):
            booked = bool(r.get("blackbook") or r.get("book_tier"))
            for t in r.get("trials") or []:
                if not t.get("since_last") or t.get("owner_note"):
                    continue
                if booked or t.get("quality_band") in WATCH_BANDS:
                    out.append({"race_no": race["race_no"], "horse_no": r["horse_no"],
                                "horse_name": r["horse_name"], "booked": booked,
                                "trial_date": t["trial_date"], "trial_no": t["trial_no"],
                                "venue": t.get("venue"), "band": t.get("quality_band"),
                                "comment": t.get("comment")})
                    break
    out.sort(key=lambda w: (not w["booked"], w["band"] != "STANDOUT", w["race_no"]))
    return out[:MAX_WATCH]


def card_out(conn: Connection, date: str) -> dict[str, Any]:
    """A new card: each race's book line (the Briefing's own words) and the
    trials worth watching before it."""
    b = briefing.meeting(date, conn=conn)
    races = [{"race_no": r["race_no"], "off_time": r.get("off_time"),
              "distance": r.get("distance"), "race_class": r.get("race_class"),
              "surface": r.get("surface"), "field_size": r.get("field_size"),
              "book": (r.get("book_line") or {}).get("text"),
              "booked": (r.get("book_line") or {}).get("booked") or 0}
             for r in b.get("races", [])]
    return {"race_date": date, "venue": b.get("venue"), "races": races,
            "watch": _watch(conn, date)}


def eve(conn: Connection, date: str) -> dict[str, Any]:
    """The night before: every race in a line -- how many reasons the Briefing
    found to read it, the book, a lone leader."""
    b = briefing.meeting(date, conn=conn)
    races = []
    for r in b.get("races", []):
        leaders = (r.get("pace") or {}).get("leaders") or []
        races.append({"race_no": r["race_no"], "off_time": r.get("off_time"),
                      "distance": r.get("distance"), "race_class": r.get("race_class"),
                      "surface": r.get("surface"), "reasons": len(r.get("reasons") or []),
                      "booked": (r.get("book_line") or {}).get("booked") or 0,
                      "lone_leader": leaders[0]["horse_no"] if len(leaders) == 1 else None})
    return {"race_date": date, "venue": b.get("venue"), "races": races}


def eve_race(conn: Connection, date: str, race_no: int) -> dict[str, Any]:
    """One race the night before: the race call's facts, and the Briefing's
    reasons to read it that are not already in the book lines."""
    facts = race_facts.call(conn, date, race_no)
    b = briefing.meeting(date, conn=conn)
    race = next((r for r in b.get("races", []) if r["race_no"] == race_no), {})
    facts["reasons"] = [x["text"] for x in race.get("reasons") or [] if x.get("key") != "book"]
    return facts


def morning(conn: Connection, date: str, fields: dict[int, list[list[Any]]]) -> dict[str, Any]:
    """Race day: what changed since the eve briefing showed each field."""
    changes: dict[int, list[str]] = {}
    for (n,) in conn.execute("SELECT race_no FROM races WHERE race_date = ? ORDER BY race_no",
                             (date,)):
        before = fields.get(n)
        if before is None:
            continue
        now = race_facts.field(conn, date, n)
        was, cur = {r[0]: r for r in before}, {r[0]: r for r in now}
        lines = []
        for no in sorted(set(was) | set(cur)):
            a, b = was.get(no), cur.get(no)
            if b is None:
                lines.append(f"#{no} {a[1]} withdrawn")
            elif a is None:
                lines.append(f"#{no} {b[1]} in (standby)")
            elif a[2] != b[2]:
                lines.append(f"#{no} {b[1]}: rider {a[2]} → {b[2]}")
        if lines:
            changes[n] = lines
    return {"race_date": date, "changes": changes, "compared": sorted(fields)}


def trials_book(conn: Connection, trial_date: str) -> dict[str, Any]:
    """Book horses that trialled on one day, each as the Trials page rates it."""
    names = sorted(_book_names(conn))
    seen = trials.for_horses(names, limit=4, conn=conn)
    rows = []
    for name, runs in seen.items():
        for t in runs:
            if t["trial_date"] == trial_date:
                rows.append({"horse_name": name, "trial_no": t["trial_no"],
                             "venue": t.get("venue"), "place": t.get("place"),
                             "field_size": t.get("field_size"), "margin": t.get("margin"),
                             "margin_display": t.get("margin_display"),
                             "won_by_display": t.get("won_by_display"),
                             "comment": t.get("comment"), "band": t.get("quality_band")})
    rows.sort(key=lambda r: (r["band"] != "STANDOUT", r["band"] != "POSITIVE", r["horse_name"]))
    return {"trial_date": trial_date, "rows": rows}


def comments_in(conn: Connection, date: str) -> dict[str, Any]:
    """A meeting's comments on running, for the book horses and the bankers
    that ran in it, and the entries the automatic blackbook made from it."""
    book = _book_names(conn)
    keyed = {(k[1], k[2]) for k in banker_review.key_horses(conn, date, date)}
    rows = []
    for r in conn.execute(
            "SELECT u.race_no, u.horse_no, u.horse_name, u.place, c.comment_text"
            " FROM runners u JOIN runner_comments c ON c.race_date = u.race_date"
            "  AND c.race_no = u.race_no AND c.horse_no = u.horse_no AND c.source = 'corunning'"
            " WHERE u.race_date = ? ORDER BY u.race_no, u.horse_no", (date,)):
        banker = (r["race_no"], r["horse_no"]) in keyed
        if r["horse_name"] in book or banker:
            rows.append({"race_no": r["race_no"], "horse_no": r["horse_no"],
                         "horse_name": r["horse_name"], "place": r["place"],
                         "banker": banker, "comment": r["comment_text"]})
    # Bankers first, then the book horses that placed, then the rest, and no
    # more than a phone screen of them: the Results page has every one.
    rows.sort(key=lambda r: (not r["banker"], not (r["place"] and r["place"] <= 3),
                             r["race_no"], r["horse_no"]))
    shown, more = rows[:MAX_COMMENTS], max(0, len(rows) - MAX_COMMENTS)
    shown.sort(key=lambda r: (r["race_no"], r["horse_no"]))
    rows = shown
    added = [dict(r) for r in conn.execute(
        "SELECT horse_name, reasoning FROM blackbook WHERE origin = 'system'"
        " AND source_date = ? ORDER BY horse_name", (date,))]
    return {"race_date": date, "rows": rows, "more": more, "added": added}
