"""What the owner sends back from Telegram (docs/proposal-messenger.md, phase 2).

`api/routes/telegram` hands every update here; this is its only write path.
Three things arrive:

  A TAP on a button. On a race call: Banker #N, then how sure, then who
  picked it, which takes the desk's ticket for that banker
  (`jobs/decide_ticket.decide`, the engine's partners, no stake) and so
  writes the claim the banker review grades; Other asks for a number; Pass
  records nothing. On a result: a verdict for a banker claimed in the race
  (`jobs/review_banker.save`).

  A REPLY to a question the bot asked: the one-line reason for a banker, or
  the number of an "other" banker (`notify_prompts` says which).

  A COMMAND: /next, /race N, /quiet [minutes], /loud, /status, /help.

Every rule the desk and the review hold still holds, because the writes are
theirs: a decision after the pool shut is refused or marked late, a claim
written before the off is never rewritten, a verdict must agree with the
result. Their refusals come back to the phone as a sentence.

Only the owner's chat is answered. Anything else is ignored, and says so.
"""
from __future__ import annotations

import datetime as dt
import html
import hmac
from pathlib import Path
from typing import Any

from hkrd.jobs import decide_ticket, review_banker
from hkrd.notify import compose_race, setting, telegram
from hkrd.query import alerts as alerts_q, freshness, race_calls, suggest
from hkrd.query.banker_review import CONFIDENCE, PICKED_BY, VERDICT_LABEL
from hkrd.store import job_log
from hkrd.store import notify as outbox
from hkrd.store.connect import get_conn, init_db, transaction

__all__ = ["handle", "secret_ok", "configured", "HELP"]

HK = race_calls.HK
HELP = ("<b>hkrd messenger</b>\n"
        "/next: the next race's call, now\n"
        "/race 6: race 6's call\n"
        "/quiet 60: everything silent for an hour (/loud ends it)\n"
        "/status: what is current and what has been sent today\n"
        "Tap <b>Banker</b> on a race call to take the desk's ticket on it.")


def configured() -> bool:
    """Taps and replies need the webhook's shared secret as well as the bot."""
    return bool(setting("TELEGRAM_WEBHOOK_SECRET")) and telegram.configured()


def secret_ok(header: str | None) -> bool:
    """Telegram's X-Telegram-Bot-Api-Secret-Token against ours, in constant time."""
    ours = setting("TELEGRAM_WEBHOOK_SECRET")
    return bool(ours) and hmac.compare_digest(str(header or ""), ours)


def _e(v: Any) -> str:
    return html.escape(str(v), quote=False)


def _date(compact: str) -> str:
    return f"{compact[:4]}-{compact[4:6]}-{compact[6:8]}"


def _stamp(now: dt.datetime) -> str:
    return now.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat()


def _runner(conn, date: str, race_no: int, horse_no: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT horse_name, place_code FROM runners WHERE race_date = ?"
                       " AND race_no = ? AND horse_no = ?", (date, race_no, horse_no)).fetchone()
    if row is None or str(row["place_code"] or "").startswith("W"):
        return None
    return {"horse_name": row["horse_name"]}


def _shut(conn, date: str, race_no: int, now: dt.datetime) -> bool:
    for r in race_calls.races(conn, date, now=now):
        if r["race_no"] == race_no:
            return bool(r["closed_at"] or r["has_result"])
    return True


# ── taps ─────────────────────────────────────────────────────────────────────
def _ask_how_sure(date: str, race_no: int, horse_no: int, name: str,
                  reply_to: Any) -> None:
    d = date.replace("-", "")
    telegram.send(f"R{race_no} banker #{horse_no} {_e(name)}: how sure?", ping=False,
                  reply_to=reply_to, buttons=[[
                      {"text": label, "callback_data": f"s|{d}|{race_no}|{horse_no}|{key}"}
                      for key, label in CONFIDENCE]])


def _tap(conn, cq: dict[str, Any], db: Path | None, now: dt.datetime) -> str:
    data = str(cq.get("data") or "").split("|")
    msg = cq.get("message") or {}
    mid = msg.get("message_id")
    kind = data[0]
    if kind in ("b", "s", "p", "o", "x") and len(data) >= 3:
        date, race_no = _date(data[1]), int(data[2])
        if kind != "x" and _shut(conn, date, race_no, now):
            telegram.answer(cq["id"], f"R{race_no}'s pool has shut: nothing taken.")
            return "late tap"
    if kind == "x":
        telegram.answer(cq["id"], f"Passed R{data[2]}.")
        return "pass"
    if kind == "o":
        sent = telegram.send(f"R{race_no}: reply with your banker's number.", ping=False,
                             reply_to=mid, force_reply=True)
        with transaction(conn):
            outbox.prompt_put(conn, sent, "other", date, race_no, None, {}, at=_stamp(now))
        telegram.answer(cq["id"])
        return "other asked"
    if kind == "b":
        horse = int(data[3])
        run = _runner(conn, date, race_no, horse)
        if run is None:
            telegram.answer(cq["id"], f"#{horse} is not running in R{race_no}.")
            return "not in race"
        _ask_how_sure(date, race_no, horse, run["horse_name"], mid)
        telegram.answer(cq["id"], f"Banker #{horse}")
        return "banker"
    if kind == "s":
        horse, sure = int(data[3]), data[4]
        run = _runner(conn, date, race_no, horse) or {"horse_name": "?"}
        telegram.edit(mid, f"R{race_no} banker #{horse} {_e(run['horse_name'])} · "
                           f"{dict(CONFIDENCE)[sure]}. Who picked it?", buttons=[[
                               {"text": label,
                                "callback_data": f"p|{data[1]}|{race_no}|{horse}|{sure}|{key}"}
                               for key, label in PICKED_BY]])
        telegram.answer(cq["id"])
        return "how sure"
    if kind == "p":
        horse, sure, who = int(data[3]), data[4], data[5]
        run = _runner(conn, date, race_no, horse) or {"horse_name": "?"}
        try:
            got = decide_ticket.decide(date, race_no, horse, decision="accept",
                                       confidence=sure, db=db, now=now)
            if who != "me":
                review_banker.save(date, race_no, horse, picked_by=who, db=db, now=now)
        except (suggest.TicketError, decide_ticket.DecisionClosed,
                review_banker.ReviewError, review_banker.ClaimClosed) as exc:
            telegram.edit(mid, f"R{race_no} banker #{horse}: not taken. {_e(exc)}")
            telegram.answer(cq["id"], "Not taken")
            return "refused"
        partners = " ".join(f"#{p}" for p in got["decision"].get("partners") or [])
        telegram.edit(mid, f"✓ R{race_no} banker #{horse} {_e(run['horse_name'])} · "
                           f"{dict(CONFIDENCE)[sure]} · picked by {dict(PICKED_BY)[who].lower()}"
                           + (f"\nDesk ticket with {partners}" if partners else ""))
        asked = telegram.send(f"Why #{horse}? Reply here with one line (or leave it).",
                              ping=False, reply_to=mid, force_reply=True)
        with transaction(conn):
            outbox.prompt_put(conn, asked, "reason", date, race_no, horse,
                              {"confidence": sure, "picked_by": who}, at=_stamp(now))
        telegram.answer(cq["id"], f"Taken: banker #{horse}")
        return "taken"
    if kind == "v" and len(data) == 5:
        date, race_no, horse, verdict = _date(data[1]), int(data[2]), int(data[3]), data[4]
        try:
            review_banker.save(date, race_no, horse, verdict=verdict, db=db, now=now)
        except (review_banker.ReviewError, review_banker.NoResult,
                review_banker.NotInRace) as exc:
            telegram.answer(cq["id"], str(exc)[:190])
            return "refused"
        key = outbox.key_for_message(conn, str(mid))
        if key:
            left = [row for row in (outbox.buttons_get(conn, key) or [])
                    if not any(b["callback_data"].startswith(f"v|{data[1]}|{race_no}|{horse}|")
                               for b in row)]
            with transaction(conn):
                outbox.buttons_put(conn, key, left)
            telegram.edit_buttons(mid, left or None)
        telegram.answer(cq["id"], f"#{horse}: {VERDICT_LABEL[verdict]}")
        return "verdict"
    telegram.answer(cq["id"], "That button is from an older version.")
    return "unknown tap"


# ── replies ──────────────────────────────────────────────────────────────────
def _reply(conn, msg: dict[str, Any], prompt: dict[str, Any], db: Path | None,
           now: dt.datetime) -> str:
    text = (msg.get("text") or "").strip()
    date, race_no = prompt["race_date"], prompt["race_no"]
    if prompt["kind"] == "other":
        try:
            horse = int(text.lstrip("#").split()[0])
        except (ValueError, IndexError):
            telegram.send(f"R{race_no}: a number, please (like 7).", ping=False,
                          reply_to=msg["message_id"])
            return "not a number"
        run = _runner(conn, date, race_no, horse)
        if run is None:
            telegram.send(f"#{horse} is not running in R{race_no}.", ping=False,
                          reply_to=msg["message_id"])
            return "not in race"
        if _shut(conn, date, race_no, now):
            telegram.send(f"R{race_no}'s pool has shut: nothing taken.", ping=False)
            return "late reply"
        _ask_how_sure(date, race_no, horse, run["horse_name"], msg["message_id"])
        return "banker"
    if prompt["kind"] == "reason":
        horse = prompt["horse_no"]
        try:
            decide_ticket.decide(date, race_no, horse, decision="accept", reason=text,
                                 confidence=prompt["payload"].get("confidence"),
                                 db=db, now=now)
            # The desk writes its claims as the owner's own; a banker he said
            # someone else picked keeps saying so.
            who = prompt["payload"].get("picked_by") or "me"
            if who != "me":
                review_banker.save(date, race_no, horse, picked_by=who, db=db, now=now)
        except decide_ticket.DecisionClosed:
            telegram.send(f"R{race_no} had gone: #{horse}'s claim stands as written.",
                          ping=False, reply_to=msg["message_id"])
            return "late reason"
        except suggest.TicketError as exc:
            telegram.send(f"Not saved: {_e(exc)}", ping=False, reply_to=msg["message_id"])
            return "refused"
        telegram.send(f"✓ Reason saved for R{race_no} #{horse}.", ping=False,
                      reply_to=msg["message_id"])
        return "reason"
    return "unknown prompt"


# ── commands ─────────────────────────────────────────────────────────────────
def _send_call(conn, race_no: int | None, now: dt.datetime) -> str:
    from hkrd.query import race_facts               # the Race Day card: loaded when asked
    today = now.astimezone(HK).date().isoformat()
    card = race_calls.races(conn, today, now=now)
    if not card:
        telegram.send("No meeting today.", ping=False)
        return "no meeting"
    if race_no is None:
        nxt = [r for r in card if not r["closed_at"] and not r["has_result"]]
        if not nxt:
            telegram.send("Every race today has gone.", ping=False)
            return "all run"
        race_no = nxt[0]["race_no"]
    if race_no not in {r["race_no"] for r in card}:
        telegram.send(f"There is no race {race_no} today.", ping=False)
        return "no such race"
    facts = race_facts.call(conn, today, race_no)
    shut = _shut(conn, today, race_no, now)
    telegram.send(compose_race.call(facts), ping=False,
                  buttons=None if shut else compose_race.call_buttons(facts))
    return f"call R{race_no}"


def _status(conn, now: dt.datetime) -> str:
    strip = freshness.strip(conn=conn, now=now)
    marks = " · ".join(f"{s['name']} {s['mark']}{s['age'] if s['age'] != '—' else ''}"
                       for s in strip["sources"])
    open_ = [a["kind"] for a in alerts_q.current(conn, now=now)
             if a["kind"] not in ("job_recovered", "odds_back", "raceday_check")]
    today = now.astimezone(HK).date()
    since = dt.datetime.combine(today, dt.time(0), tzinfo=HK)
    sent = conn.execute("SELECT status, count(*) n FROM notify_outbox WHERE created_at >= ?"
                        " GROUP BY status", (_stamp(since),)).fetchall()
    quiet = outbox.pref_get(conn, "quiet_until")
    lines = [f"<b>Status</b> {now.astimezone(HK):%H:%M}", marks,
             "Open: " + (", ".join(open_) if open_ else "nothing"),
             "Today: " + (", ".join(f"{r['n']} {r['status']}" for r in sent) or "nothing sent")]
    if quiet and quiet > _stamp(now):
        lines.append(f"Quiet until {dt.datetime.fromisoformat(quiet).astimezone(HK):%H:%M}")
    telegram.send("\n".join(lines), ping=False)
    return "status"


def _command(conn, text: str, now: dt.datetime) -> str:
    word, _, rest = text.partition(" ")
    word = word.split("@")[0].lower()
    if word == "/next":
        return _send_call(conn, None, now)
    if word == "/race":
        try:
            return _send_call(conn, int(rest.strip()), now)
        except ValueError:
            telegram.send("Which race? Like /race 6.", ping=False)
            return "no race number"
    if word == "/quiet":
        try:
            minutes = int(rest.strip() or "60")
        except ValueError:
            minutes = 60
        until = now + dt.timedelta(minutes=max(1, min(minutes, 24 * 60)))
        with transaction(conn):
            outbox.pref_set(conn, "quiet_until", _stamp(until), at=_stamp(now))
        telegram.send(f"Quiet until {until.astimezone(HK):%H:%M}: everything still arrives, "
                      "without a buzz. /loud ends it.", ping=False)
        return "quiet"
    if word == "/loud":
        with transaction(conn):
            outbox.pref_set(conn, "quiet_until", None, at=_stamp(now))
        telegram.send("Buzzing again.", ping=False)
        return "loud"
    if word == "/status":
        return _status(conn, now)
    telegram.send(HELP, ping=False)
    return "help"


def handle(update: dict[str, Any], *, db: Path | None = None,
           now: dt.datetime | None = None) -> dict[str, Any]:
    """Act on one Telegram update. Returns what was done, for the route's answer."""
    now = now or dt.datetime.now(dt.timezone.utc)
    owner = setting("TELEGRAM_CHAT_ID")
    cq = update.get("callback_query")
    msg = (cq or {}).get("message") if cq else update.get("message")
    chat = str(((msg or {}).get("chat") or {}).get("id", ""))
    if not owner or chat != owner:
        return {"handled": False, "why": "not the owner's chat"}
    conn = get_conn(db)
    try:
        init_db(conn)
        try:
            did = _dispatch(conn, cq, msg, db, now)
        except telegram.TelegramError as exc:
            # The update was acted on; only the answer back failed. Said where
            # the failure check reads it, and answered 200 so Telegram does not
            # deliver the same tap again and take the decision twice.
            _record(conn, ok=False, detail=f"answering the phone: {exc}", now=now)
            return {"handled": True, "did": "acted, answer failed", "error": str(exc)}
        except Exception as exc:                    # noqa: BLE001 — recorded, then raised
            _record(conn, ok=False, detail=f"{type(exc).__name__}: {exc}", now=now)
            raise
        _record(conn, ok=True, detail=did, now=now)
        return {"handled": True, "did": did}
    finally:
        conn.close()


def _dispatch(conn, cq: dict[str, Any] | None, msg: dict[str, Any], db: Path | None,
              now: dt.datetime) -> str:
    if cq:
        return _tap(conn, cq, db, now)
    reply = msg.get("reply_to_message")
    if reply:
        prompt = outbox.prompt_get(conn, str(reply.get("message_id")))
        if prompt:
            return _reply(conn, msg, prompt, db, now)
    text = (msg.get("text") or "").strip()
    if text.startswith("/"):
        return _command(conn, text, now)
    telegram.send(HELP, ping=False)
    return "help"


def _record(conn, *, ok: bool, detail: str, now: dt.datetime) -> None:
    """One row a tap or reply, so a failing webhook shows on the failure check."""
    with transaction(conn):
        job_log.record_source(conn, "notify_inbound", ok=ok, detail=detail[:500],
                              at=_stamp(now))
