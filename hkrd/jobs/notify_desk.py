"""The desk on the phone: a banker claimed tap by tap (phase 2 and 2b).

Asked for on 8 Dec 2026, when the desk page had been used once: a banker for one
race, claimed from Telegram before its off, with the desk's ticket on it.

    Take a banker -> the race's runners, one to tap
                  -> how sure (Strong / Fair / Weak)
                  -> who picked it (Me / Kelvin / Someone else)
                  -> what it is built on: the desk's reasons, tapped, then Done
                     = the desk's ticket is taken (the engine's partners)
                  -> Change partners, by reply, if wanted
                  -> Why? one line, by reply

IT IS OFFERED, NEVER ASKED. Until 31 Dec 2026 every race call carried a row of
Banker buttons and a Pass, and a race with neither was asked about at T-15: 68
times, for 5 answers. The horses he would back are asked for once now, the
evening before (`jobs/notify_picks`), which is also the only answer the strikes
count. This stays for a banker of the moment, or one of Kelvin's.

Every step calls `jobs/decide_ticket.decide` with the WHOLE claim so far (kept
in `notify_claim_draft`), because the desk replaces a decision whole: a reason
written without the reasons tapped before it would erase them. So every rule
the desk holds still holds -- a change after the pool shut is refused, a claim
written in time is never rewritten -- and its refusals come back as a sentence.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

from hkrd.jobs import decide_ticket, review_banker
from hkrd.jobs.notify_common import (compact, date_of, e, field, picked, picker, runner,
                                     shut, stamp, toggle)
from hkrd.notify import telegram
from hkrd.query import banker_record, suggest
from hkrd.query.banker_review import CONFIDENCE, PICKED_BY
from hkrd.store import notify as outbox
from hkrd.store.connect import Connection, transaction

__all__ = ["tap", "reply", "ask_how_sure", "REASON_KEYS", "REFUSALS"]

REASON_KEYS = [k for k, _ in banker_record.REASONS]
SHORT = {"trial": "Trial", "run": "Run", "pace": "Pace/map", "rider": "Rider",
         "stable": "Stable", "market": "Market", "weak": "Weak race", "draw": "Draw",
         "class": "Class/weight", "gut": "Gut"}
REFUSALS = (suggest.TicketError, decide_ticket.DecisionClosed, review_banker.ReviewError,
            review_banker.ClaimClosed)


def ask_how_sure(date: str, race_no: int, horse_no: int, name: str, reply_to: Any) -> None:
    d = compact(date)
    telegram.send(f"R{race_no} banker #{horse_no} {e(name)}: how sure?", ping=False,
                  reply_to=reply_to, buttons=[[
                      {"text": label, "callback_data": f"s|{d}|{race_no}|{horse_no}|{key}"}
                      for key, label in CONFIDENCE]])


def _reason_buttons(d: str, race_no: int, horse_no: int, mask: int) -> list[list[dict[str, str]]]:
    taps = [{"text": ("✓ " if mask & (1 << i) else "") + SHORT.get(k, k),
             "callback_data": f"r|{d}|{race_no}|{horse_no}|{mask}|{i}"}
            for i, k in enumerate(REASON_KEYS)]
    rows = [taps[i:i + 2] for i in range(0, len(taps), 2)]
    rows.append([{"text": "Done", "callback_data": f"r|{d}|{race_no}|{horse_no}|{mask}|d"}])
    return rows


def _decide(conn: Connection, draft: dict[str, Any], db: Path | None,
            now: dt.datetime) -> dict[str, Any]:
    """The desk's decision with everything the claim holds so far."""
    got = decide_ticket.decide(
        draft["race_date"], draft["race_no"], draft["horse_no"], decision="accept",
        partners=draft.get("partners"), reasons=draft.get("reasons") or [],
        reason=draft.get("reason"), confidence=draft.get("confidence"), db=db, now=now)
    # The desk writes its claims as the owner's own; one he said someone else
    # picked keeps saying so.
    if draft.get("picked_by") and draft["picked_by"] != "me":
        review_banker.save(draft["race_date"], draft["race_no"], draft["horse_no"],
                           picked_by=draft["picked_by"], db=db, now=now)
    return got


def _summary(draft: dict[str, Any], name: str, got: dict[str, Any]) -> str:
    partners = " ".join(f"#{p}" for p in (got["decision"].get("partners") or []))
    why = ", ".join(SHORT.get(k, k) for k in draft.get("reasons") or []) or "no reason tapped"
    who = dict(PICKED_BY).get(draft.get("picked_by") or "me", "Me").lower()
    return (f"✓ R{draft['race_no']} banker #{draft['horse_no']} {e(name)} · "
            f"{dict(CONFIDENCE).get(draft.get('confidence') or '', '?')} · picked by {who}\n"
            f"Built on: {e(why)}" + (f"\nDesk ticket with {partners}" if partners else ""))


def tap(conn: Connection, data: list[str], cq: dict[str, Any], db: Path | None,
        now: dt.datetime) -> str:
    """A tap on the claim's buttons: w, b, s, p, r, k."""
    kind, d, race_no = data[0], data[1], int(data[2])
    date, mid = date_of(d), (cq.get("message") or {}).get("message_id")
    at = stamp(now)
    if shut(conn, date, race_no, now):
        telegram.answer(cq["id"], f"R{race_no}'s pool has shut: nothing taken.")
        return "late tap"
    if kind == "w":
        telegram.send(f"R{race_no}: which horse is your banker?", ping=False, reply_to=mid,
                      buttons=picker("b", date, race_no, field(conn, date, race_no)))
        telegram.answer(cq["id"])
        return "banker picker"
    horse = int(data[3])
    run = runner(conn, date, race_no, horse)
    if run is None:
        telegram.answer(cq["id"], f"#{horse} is not running in R{race_no}.")
        return "not in race"
    name = run["horse_name"]
    draft = outbox.draft_get(conn, date, race_no, horse)
    if kind == "b":
        ask_how_sure(date, race_no, horse, name, mid)
        telegram.answer(cq["id"], f"Banker #{horse}")
        return "banker"
    if kind == "s":
        draft["confidence"] = data[4]
        with transaction(conn):
            outbox.draft_put(conn, draft, at=at)
        telegram.edit(mid, f"R{race_no} banker #{horse} {e(name)} · {dict(CONFIDENCE)[data[4]]}."
                           " Who picked it?", buttons=[[
                               {"text": label, "callback_data": f"p|{d}|{race_no}|{horse}|{key}"}
                               for key, label in PICKED_BY]])
        telegram.answer(cq["id"])
        return "how sure"
    if kind == "p":
        draft["picked_by"] = data[4]
        with transaction(conn):
            outbox.draft_put(conn, draft, at=at)
        telegram.edit(mid, f"R{race_no} banker #{horse} {e(name)}: what is it built on? "
                           "Tap all that apply, then Done.",
                      buttons=_reason_buttons(d, race_no, horse, 0))
        telegram.answer(cq["id"])
        return "who picked"
    if kind == "r":
        mask = int(data[4])
        if data[5] != "d":
            telegram.edit_buttons(mid, _reason_buttons(d, race_no, horse, toggle(mask, int(data[5]))))
            telegram.answer(cq["id"])
            return "reason toggled"
        draft["reasons"] = picked(mask, REASON_KEYS)
        try:
            got = _decide(conn, draft, db, now)
        except REFUSALS as exc:
            telegram.edit(mid, f"R{race_no} banker #{horse}: not taken. {e(exc)}")
            telegram.answer(cq["id"], "Not taken")
            return "refused"
        with transaction(conn):
            outbox.draft_put(conn, draft, at=at)
        telegram.edit(mid, _summary(draft, name, got), buttons=[[
            {"text": "Change partners", "callback_data": f"k|{d}|{race_no}|{horse}"}]])
        asked = telegram.send(f"Why #{horse}? Send one line (or leave it).",
                              ping=False, reply_to=mid)
        with transaction(conn):
            outbox.prompt_put(conn, asked, "reason", date, race_no, horse, {}, at=at)
        telegram.answer(cq["id"], f"Taken: banker #{horse}")
        return "taken"
    if kind == "k":
        asked = telegram.send(f"R{race_no} #{horse}: send your partners, like 2 7 9.",
                              ping=False, reply_to=mid)
        with transaction(conn):
            outbox.prompt_put(conn, asked, "partners", date, race_no, horse, {}, at=at)
        telegram.answer(cq["id"])
        return "partners asked"
    telegram.answer(cq["id"], "That button is from an older version.")
    return "unknown tap"


def reply(conn: Connection, msg: dict[str, Any], prompt: dict[str, Any], db: Path | None,
          now: dt.datetime) -> str | None:
    """A reply to one of the claim's questions, or None if it is not one."""
    text, mid = (msg.get("text") or "").strip(), msg["message_id"]
    date, race_no, horse = prompt["race_date"], prompt["race_no"], prompt["horse_no"]
    if prompt["kind"] not in ("partners", "reason"):
        return None
    if shut(conn, date, race_no, now):
        telegram.send(f"R{race_no} had gone: nothing changed"
                      + (f"; #{horse}'s claim stands as written." if horse else "."),
                      ping=False, reply_to=mid)
        return "late reply"
    draft = outbox.draft_get(conn, date, race_no, horse)
    if prompt["kind"] == "partners":
        try:
            draft["partners"] = [int(x) for x in text.replace(",", " ").replace("#", " ").split()]
        except ValueError:
            telegram.send("Numbers only, like 2 7 9.", ping=False, reply_to=mid)
            return "not numbers"
    else:
        draft["reason"] = text or None
    try:
        got = _decide(conn, draft, db, now)
    except decide_ticket.DecisionClosed:
        telegram.send(f"R{race_no} had gone: #{horse}'s claim stands as written.",
                      ping=False, reply_to=mid)
        return "late reply"
    except REFUSALS as exc:
        telegram.send(f"Not saved: {e(exc)}", ping=False, reply_to=mid)
        return "refused"
    with transaction(conn):
        outbox.draft_put(conn, draft, at=stamp(now))
    if prompt["kind"] == "partners":
        shown = " ".join(f"#{p}" for p in got["decision"].get("partners") or [])
        telegram.send(f"✓ R{race_no} #{horse}: desk ticket with {shown}.", ping=False,
                      reply_to=mid)
        return "partners"
    telegram.send(f"✓ Reason saved for R{race_no} #{horse}.", ping=False, reply_to=mid)
    return "reason"
