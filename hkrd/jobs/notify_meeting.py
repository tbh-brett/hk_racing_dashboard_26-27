"""The days around a meeting, for jobs/notify's minute (phase 3).

    card out      when a card is stored: each race's book line, trials to watch
    eve           the night before at 21:00: an overview that buzzes, then each
                  race in full, silently (the race call's facts, the Briefing's
                  reasons to read it), with each field kept for the morning
    morning       race day, four hours before race 1: what changed since the
                  eve briefing; it buzzes only if something did
    trials_book   a book horse trialled, rated as the Trials page rates it
    comments_in   HKJC's comments on running, when they land, for the book
                  horses and bankers of that meeting, and the auto-book's new
                  entries
    picks         the owner's horses for the meeting, with YES and NO
                  (`jobs/notify_picks`). When it buzzes the eve overview does not:
                  nine o'clock is one buzz, and it is the message that asks

The ✎ buttons on trials write the owner's trial note by reply
(`jobs/notify_notes`), dated when written: before the race it is counted for.
"""
from __future__ import annotations

import datetime as dt
from types import ModuleType
from typing import Any

from hkrd.jobs import notify_picks
from hkrd.jobs.notify_race import RaceTick
from hkrd.notify import compose_brief
from hkrd.query import meeting_calls
from hkrd.store import notify as outbox
from hkrd.store.connect import Connection

__all__ = ["plan"]


def _facts() -> ModuleType:
    """`query/meeting_facts`, loaded only on a minute that builds something."""
    from hkrd.query import meeting_facts
    return meeting_facts


def _build(conn: Connection, c: dict[str, Any]) -> dict[str, Any]:
    """Text, buttons, live context and buzz for one due message."""
    if c["kind"] == "picks":
        return notify_picks.build(conn, c)
    f = _facts()
    d = c["race_date"]
    if c["kind"] == "card_out":
        facts = f.card_out(conn, d)
        # The book horses it named, kept: one booked or entered later is told of.
        return {"text": compose_brief.card_out(facts),
                "buttons": compose_brief.note_buttons(facts["watch"]),
                "live": {"book_names": sorted({b["horse_name"] for b in facts["book"]})},
                "live_closed": True}
    if c["kind"] == "book_declared":
        return {"text": compose_brief.declared(f.declared(conn, d, c["horse_name"]))}
    if c["kind"] == "auto_added":
        facts = f.auto_added(conn, d)
        if not facts["entries"]:
            return {"text": None}
        return {"text": compose_brief.auto_added(facts),
                "buttons": compose_brief.entry_buttons(facts["entries"], ("✓ Adopt", "ad"),
                                                       ("✗ Drop", "dr"))}
    if c["kind"] == "sweep":
        facts = f.sweep(conn, d)
        if not facts["entries"]:
            return {"text": None}
        return {"text": compose_brief.sweep(facts),
                "buttons": compose_brief.entry_buttons(facts["entries"], ("↺ Keep", "kp"),
                                                       ("💤 Retire", "rt"))}
    if c["kind"] == "eve":
        return {"text": compose_brief.eve(f.eve(conn, d))}
    if c["kind"] == "eve_race":
        facts = f.eve_race(conn, d, c["race_no"])
        return {"text": compose_brief.eve_race(facts),
                "live": {"field": facts["context"]["field"]}, "live_closed": True}
    if c["kind"] == "morning":
        keys = [f"eve:{d}:R{n}" for (n,) in conn.execute(
            "SELECT race_no FROM races WHERE race_date = ?", (d,))]
        fields = {int(k.rsplit(":R", 1)[1]): ctx["field"]
                  for k, ctx in outbox.live_contexts(conn, keys).items() if "field" in ctx}
        facts = f.morning(conn, d, fields)
        meta = conn.execute("SELECT venue, min(off_time) FROM races WHERE race_date = ?",
                            (d,)).fetchone()
        return {"text": compose_brief.morning(facts, venue=meta[0] or "", first_off=meta[1] or ""),
                "ping": bool(facts["changes"])}
    if c["kind"] == "trials_book":
        facts = f.trials_book(conn, d)
        if not facts["rows"] and not facts["standout"]:
            return {"text": None}
        rows = [{**r, "trial_date": d} for r in facts["rows"] + facts["standout"]]
        return {"text": compose_brief.trials_book(facts),
                "buttons": compose_brief.note_buttons(rows)}
    if c["kind"] == "comments_in":
        facts = f.comments_in(conn, d)
        if not facts["rows"] and not facts["added"]:
            return {"text": None}
        return {"text": compose_brief.comments_in(facts)}
    raise ValueError(f"no wording for meeting message {c['kind']!r}")


def plan(conn: Connection, *, now: dt.datetime, quiet: bool) -> RaceTick:
    """The meeting messages new at `now`, worded, in the shape `notify_race.queue` takes."""
    tick = RaceTick()
    due = meeting_calls.due(conn, now=now)
    seen = outbox.known(conn, [c["key"] for c in due])
    for c in due:
        if c["key"] in seen:
            continue
        try:
            built = _build(conn, c)
        except Exception as exc:                    # noqa: BLE001 — recorded, not swallowed
            tick.errors.append(f"{c['key']}: {type(exc).__name__}: {exc}")
            continue
        if built.get("text") is None:
            tick.skip.append(c)                      # nothing in it: remembered, not rebuilt
            continue
        ping = built.get("ping", c["ping"])
        tick.fresh.append({**c, "ping": ping and not quiet, "text": built["text"],
                           "live": built.get("live"), "live_closed": built.get("live_closed"),
                           "buttons": built.get("buttons")})
    asked = {m["race_date"] for m in tick.fresh if m["kind"] == "picks" and m["ping"]}
    for m in tick.fresh:
        if m["kind"] == "eve" and m["race_date"] in asked:
            m["ping"] = False
    return tick
