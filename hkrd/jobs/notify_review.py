"""The banker review on the phone (phase 2 and 2b).

    a verdict under a result   -> jobs/review_banker.save(verdict); that horse's
                                  row of buttons goes
    Circumstances              -> which ones, tapped, then Done; the stewards'
                                  report pre-marks what it names
                                  (derive/circumstances), the owner's taps decide
    the night's summary        -> "A line on the night?" by reply: his night note
                                  (review_banker.reflect, race 0)

The review's rules hold because the writes are its own: a verdict must agree
with the result, and the record's reading of the stewards sits beside his
circumstances, never over them.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

from hkrd.derive import circumstances
from hkrd.jobs import review_banker
from hkrd.jobs.notify_common import date_of, e, picked, stamp, toggle
from hkrd.notify import telegram
from hkrd.query.banker_review import VERDICT_LABEL
from hkrd.store import notify as outbox
from hkrd.store.connect import Connection, transaction

__all__ = ["tap", "reply", "ask_night_note", "CIRC_KEYS"]

CIRC_KEYS = [k for k, _ in circumstances.CIRCUMSTANCES]
SHORT = {"start": "Slow away", "traffic": "Held up", "wide": "Wide, no cover",
         "keen": "Keen", "ride": "The ride", "pace": "Pace against", "bias": "Bias",
         "health": "Gear/injury"}


def _circ_buttons(d: str, race_no: int, horse_no: int, mask: int) -> list[list[dict[str, str]]]:
    taps = [{"text": ("✓ " if mask & (1 << i) else "") + SHORT.get(k, k),
             "callback_data": f"c|{d}|{race_no}|{horse_no}|{mask}|{i}"}
            for i, k in enumerate(CIRC_KEYS)]
    rows = [taps[i:i + 2] for i in range(0, len(taps), 2)]
    rows.append([{"text": "Done", "callback_data": f"c|{d}|{race_no}|{horse_no}|{mask}|d"}])
    return rows


def _from_record(conn: Connection, date: str, race_no: int, horse_no: int) -> int:
    """What the stewards' report and the comments on running name, as a mask."""
    texts = {r["source"]: r["comment_text"] for r in conn.execute(
        "SELECT source, comment_text FROM runner_comments WHERE race_date = ? AND race_no = ?"
        " AND horse_no = ? AND source IN ('incident', 'corunning')", (date, race_no, horse_no))}
    found = {c["key"] for c in circumstances.read(texts.get("incident"), texts.get("corunning"))}
    return sum(1 << i for i, k in enumerate(CIRC_KEYS) if k in found)


def tap(conn: Connection, data: list[str], cq: dict[str, Any], db: Path | None,
        now: dt.datetime) -> str:
    """A tap on a result's verdicts (v) or on the circumstances (c)."""
    kind, d = data[0], data[1]
    date, race_no, horse = date_of(d), int(data[2]), int(data[3])
    mid = (cq.get("message") or {}).get("message_id")
    if kind == "v":
        verdict = data[4]
        try:
            review_banker.save(date, race_no, horse, verdict=verdict, db=db, now=now)
        except (review_banker.ReviewError, review_banker.NoResult,
                review_banker.NotInRace) as exc:
            telegram.answer(cq["id"], str(exc)[:190])
            return "refused"
        key = outbox.key_for_message(conn, telegram.ref_of(cq["message"]))
        if key:
            left = [row for row in (outbox.buttons_get(conn, key) or [])
                    if not any(b["callback_data"].startswith(f"v|{d}|{race_no}|{horse}|")
                               for b in row)]
            with transaction(conn):
                outbox.buttons_put(conn, key, left)
            telegram.edit_buttons(mid, left or None)
        if verdict == "circumstances":
            mask = _from_record(conn, date, race_no, horse)
            telegram.send(f"R{race_no} #{horse}: which circumstances? "
                          + ("The stewards named the ticked ones; change them if you saw "
                             "otherwise." if mask else "Tap all that apply."),
                          ping=False, reply_to=mid,
                          buttons=_circ_buttons(d, race_no, horse, mask))
        telegram.answer(cq["id"], f"#{horse}: {VERDICT_LABEL[verdict]}")
        return "verdict"
    mask = int(data[4])
    if data[5] != "d":
        telegram.edit_buttons(mid, _circ_buttons(d, race_no, horse, toggle(mask, int(data[5]))))
        telegram.answer(cq["id"])
        return "circumstance toggled"
    chosen = picked(mask, CIRC_KEYS)
    try:
        review_banker.save(date, race_no, horse, circumstances=chosen, db=db, now=now)
    except (review_banker.ReviewError, review_banker.NotInRace) as exc:
        telegram.answer(cq["id"], str(exc)[:190])
        return "refused"
    telegram.edit(mid, f"✓ R{race_no} #{horse} circumstances: "
                       + (", ".join(e(SHORT.get(k, k)) for k in chosen) or "none"))
    telegram.answer(cq["id"], "Saved")
    return "circumstances"


def ask_night_note(conn: Connection, race_date: str, reply_to: Any, now: dt.datetime) -> None:
    """Under the night's summary: the question his night note answers."""
    asked = telegram.send("A line on the night? Reply here (or leave it).", ping=False,
                          reply_to=reply_to, force_reply=True)
    with transaction(conn):
        outbox.prompt_put(conn, asked, "night", race_date, 0, None, {}, at=stamp(now))


def reply(conn: Connection, msg: dict[str, Any], prompt: dict[str, Any], db: Path | None,
          now: dt.datetime) -> str | None:
    if prompt["kind"] != "night":
        return None
    text = (msg.get("text") or "").strip()
    review_banker.reflect(prompt["race_date"], 0, text or None, db=db, now=now)
    telegram.send("✓ Night note saved.", ping=False, reply_to=msg["message_id"])
    return "night note"
