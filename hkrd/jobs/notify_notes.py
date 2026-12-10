"""Trial notes from the phone (phase 3): ✎ under a trial, then the note by reply.

The owner's trial note is the one book signal written by him from what he saw;
its `written_at` is the proof it came before the race it is counted for
(AGENTS.md), and `jobs/write_notes.save_trial_note` -- the Form Guide's and the
Trials page's own write -- keeps that time unless the words change.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

from hkrd.jobs import write_notes
from hkrd.jobs.notify_common import date_of, e, stamp
from hkrd.notify import telegram
from hkrd.notify.links import play, trial_replay
from hkrd.store import notify as outbox
from hkrd.store.connect import Connection, transaction

__all__ = ["tap", "reply"]


def tap(conn: Connection, data: list[str], cq: dict[str, Any], now: dt.datetime) -> str:
    """n|trial date|batch|horse name -> ask for the note by reply."""
    trial_date, trial_no, horse = date_of(data[1]), int(data[2]), "|".join(data[3:])
    known = conn.execute("SELECT venue FROM trials WHERE trial_date = ? AND trial_no = ?"
                         " AND horse_name = ?", (trial_date, trial_no, horse)).fetchone()
    if known is None:
        telegram.answer(cq["id"], "That trial is not on record.")
        return "unknown trial"
    mid = (cq.get("message") or {}).get("message_id")
    d = dt.date.fromisoformat(trial_date)
    video = play(trial_replay(trial_date, trial_no, known["venue"]), "▶ watch it")
    asked = telegram.send(f"✎ {e(horse)}, trial {d.day} {d.strftime('%b')} batch {trial_no}:"
                          f"{video + ', then' if video else ''} reply with your note.",
                          ping=False, reply_to=mid, force_reply=True)
    with transaction(conn):
        outbox.prompt_put(conn, asked, "trial_note", trial_date, trial_no, None,
                          {"horse_name": horse}, at=stamp(now))
    telegram.answer(cq["id"])
    return "note asked"


def reply(conn: Connection, msg: dict[str, Any], prompt: dict[str, Any], db: Path | None,
          now: dt.datetime) -> str | None:
    if prompt["kind"] != "trial_note":
        return None
    text = (msg.get("text") or "").strip()
    if not text:
        telegram.send("An empty note is not saved.", ping=False, reply_to=msg["message_id"])
        return "empty note"
    horse = prompt["payload"]["horse_name"]
    write_notes.save_trial_note(horse, prompt["race_date"], prompt["race_no"], text, db=db)
    telegram.send(f"✓ Trial note saved for {e(horse)}.", ping=False, reply_to=msg["message_id"])
    return "trial note"
