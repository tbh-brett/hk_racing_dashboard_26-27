"""What the owner sends back from Telegram (docs/proposal-messenger.md, phase 2).

`api/routes/telegram` hands every update here; this is its only write path.
Three things arrive:

  A TAP on a button: YES or NO to one of his horses (`jobs/notify_picks`), the
  desk's banker claim, tap by tap (`jobs/notify_desk`), or the review's
  verdicts and circumstances (`jobs/notify_review`).

  A REPLY to a question the bot asked (`notify_prompts` says which): the
  reason for a banker, its partners, the night's note.

  A COMMAND: /picks, /next, /race N, /quiet [minutes], /loud, /status, /help.

Every rule the desk and the review hold still holds, because the writes are
theirs: a decision after the pool shut is refused or marked late, a claim
written before the off is never rewritten, a verdict must agree with the
result. Their refusals come back to the phone as a sentence.

Only the owner's chat is answered. Anything else is ignored, and says so.
"""
from __future__ import annotations

import datetime as dt
import hmac
from pathlib import Path
from typing import Any

from hkrd.jobs import (notify_ask, notify_book, notify_desk, notify_horse, notify_notes,
                       notify_picks, notify_review, notify_topics)
from hkrd.jobs.notify_common import HK, shut, stamp
from hkrd.notify import compose_race, setting, telegram
from hkrd.query import alerts as alerts_q, ask, freshness, race_calls
from hkrd.store import job_log
from hkrd.store import notify as outbox
from hkrd.store.connect import get_conn, init_db, transaction

__all__ = ["handle", "secret_ok", "configured", "HELP"]

HELP = ("<b>hkrd messenger</b>\n"
        "/picks: your horses for the next meeting, YES or NO\n"
        "/next: the next race's call, now\n"
        "/race 6: race 6's call\n"
        "/quiet 60: everything silent for an hour (/loud ends it)\n"
        "/status: what is current and what has been sent today\n"
        "/horse jin sheng: a horse on one screen\n"
        "/book jin sheng: book it from its last run\n"
        "/note jin sheng: a note on its last run or trial\n"
        "/vs storming dragon, meowth: every race and trial they met in, with replays\n"
        "/stats luck is back: its record by class, trip, track and going\n"
        "/runs run run smart st turf: its runs on a course, trip, class or going\n"
        "…or just type it: <i>replay storming dragon vs meowth</i>\n"
        "/setup: split the messages into topics in a group (/setup private undoes it)\n"
        "Tap <b>Take a banker</b> on a race call to put the desk's ticket on a horse.")


def configured() -> bool:
    """Taps and replies need the webhook's shared secret as well as the bot."""
    return bool(setting("TELEGRAM_WEBHOOK_SECRET")) and telegram.configured()


def secret_ok(header: str | None) -> bool:
    """Telegram's X-Telegram-Bot-Api-Secret-Token against ours, in constant time."""
    ours = setting("TELEGRAM_WEBHOOK_SECRET")
    return bool(ours) and hmac.compare_digest(str(header or ""), ours)


# ── taps and replies: the desk's and the review's ────────────────────────────
DESK_TAPS = ("w", "b", "s", "p", "r", "k")
REVIEW_TAPS = ("v", "c")
BOOK_TAPS = ("bk", "nk", "bb", "nr", "bt")
# A text that replies to no question goes to the newest one still open this long.
ANSWER_WINDOW = dt.timedelta(minutes=20)
# Answers that leave the question open: the owner is asked again, not moved on.
UNANSWERED = {"not a number", "not numbers", "empty note", "not in race", "unknown prompt"}


def _tap(conn, cq: dict[str, Any], db: Path | None, now: dt.datetime) -> str:
    data = str(cq.get("data") or "").split("|")
    if data[0] == "y" and len(data) == 5:
        return notify_picks.tap(conn, data, cq, db, now)
    if data[0] in DESK_TAPS and len(data) >= 3:
        return notify_desk.tap(conn, data, cq, db, now)
    if data[0] in REVIEW_TAPS and len(data) >= 5:
        return notify_review.tap(conn, data, cq, db, now)
    if data[0] == "n" and len(data) >= 4:
        return notify_notes.tap(conn, data, cq, now)
    if data[0] in BOOK_TAPS and len(data) >= 3:
        return notify_book.tap(conn, data, cq, db, now)
    if data[0] in notify_book.ENTRY_TAPS and len(data) == 2:
        return notify_book.tap(conn, data, cq, db, now)
    if data[0] in notify_horse.TAPS and len(data) >= 2:
        return notify_horse.tap(conn, data, cq, now)
    telegram.answer(cq["id"], "That button is from an older version.")
    return "unknown tap"


def _reply(conn, msg: dict[str, Any], prompt: dict[str, Any], db: Path | None,
           now: dt.datetime) -> str:
    return (notify_desk.reply(conn, msg, prompt, db, now)
            or notify_review.reply(conn, msg, prompt, db, now)
            or notify_notes.reply(conn, msg, prompt, db, now)
            or notify_book.reply(conn, msg, prompt, db, now)
            or "unknown prompt")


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
    gone = shut(conn, today, race_no, now)
    telegram.send(compose_race.call(facts), ping=False,
                  buttons=None if gone else compose_race.call_buttons(facts))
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
                        " GROUP BY status", (stamp(since),)).fetchall()
    quiet = outbox.pref_get(conn, "quiet_until")
    lines = [f"<b>Status</b> {now.astimezone(HK):%H:%M}", marks,
             "Open: " + (", ".join(open_) if open_ else "nothing"),
             "Today: " + (", ".join(f"{r['n']} {r['status']}" for r in sent) or "nothing sent")]
    if quiet and quiet > stamp(now):
        lines.append(f"Quiet until {dt.datetime.fromisoformat(quiet).astimezone(HK):%H:%M}")
    telegram.send("\n".join(lines), ping=False)
    return "status"


def _command(conn, text: str, now: dt.datetime, msg: dict[str, Any]) -> str:
    word, _, rest = text.partition(" ")
    word = word.split("@")[0].lower()
    if word == "/setup":
        return notify_topics.setup(conn, msg, rest, now)
    if word in ("/picks", "/pick"):
        return notify_picks.command(conn, now)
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
            outbox.pref_set(conn, "quiet_until", stamp(until), at=stamp(now))
        telegram.send(f"Quiet until {until.astimezone(HK):%H:%M}: everything still arrives, "
                      "without a buzz. /loud ends it.", ping=False)
        return "quiet"
    if word == "/loud":
        with transaction(conn):
            outbox.pref_set(conn, "quiet_until", None, at=stamp(now))
        telegram.send("Buzzing again.", ping=False)
        return "loud"
    if word == "/status":
        return _status(conn, now)
    if word in notify_horse.WORDS:
        return notify_horse.command(conn, word, rest, now)
    if word in notify_ask.WORDS:
        return notify_ask.command(conn, word, rest, now)
    telegram.send(HELP, ping=False)
    return "help"


def handle(update: dict[str, Any], *, db: Path | None = None,
           now: dt.datetime | None = None) -> dict[str, Any]:
    """Act on one Telegram update. Returns what was done, for the route's answer."""
    now = now or dt.datetime.now(dt.timezone.utc)
    owner = setting("TELEGRAM_CHAT_ID")
    cq = update.get("callback_query")
    msg = (cq or {}).get("message") if cq else update.get("message")
    # His by who SENT it: the private chat's id is his user id, and in his
    # group the chat is the group's while the sender is still him.
    who = str(((cq or msg or {}).get("from") or {}).get("id", ""))
    chat = str(((msg or {}).get("chat") or {}).get("id", ""))
    if not owner or who != owner:
        return {"handled": False, "why": "not the owner"}
    conn = get_conn(db)
    try:
        init_db(conn)
        setup = not cq and (msg.get("text") or "").split("@")[0].strip().lower().startswith("/setup")
        if chat != owner and chat != notify_topics.group(conn) and not setup:
            return {"handled": False, "why": "not the owner's chat"}
        thread = msg.get("message_thread_id") if msg.get("is_topic_message") else None
        try:
            with telegram.conversation(chat, thread):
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
    text = (msg.get("text") or "").strip()
    if text.startswith("/"):
        return _command(conn, text, now, msg)
    # The question this text answers: the one it replies to, or else the latest
    # still open. On 8 Dec the first trial note from the phone replied to the
    # trials list rather than to the question under it, and went nowhere; a
    # note typed without pressing reply at all is just as clear in intent.
    reply = msg.get("reply_to_message") or {}
    prompt = outbox.prompt_get(conn, telegram.ref_of(reply)) if reply else None
    if prompt is not None and prompt.get("answered_at"):
        # A reply to a question already answered is never saved over the answer.
        # Until 15 Dec every question was a force reply, which Telegram keeps
        # attached to whatever is typed next: a stuck one would have filed every
        # later message as that horse's note.
        q = ask.parse(conn, text) if text else {"question": False}
        if q["question"]:
            return notify_ask.answer(conn, q, now, text=text)
        telegram.send("That question was answered already, so this was not saved over it. "
                      "Tap ✎ again (or /note NAME) to change a note.", ping=False,
                      reply_to=msg.get("message_id"))
        return "reply to an answered question: not saved"
    if prompt is None and text:
        # Not a reply to one of the bot's questions: a question of his own, if
        # it reads as one and names a horse (11 Dec: "show me the replay of
        # Storming Dragon vs Meowth"); otherwise the latest question still open.
        q = ask.parse(conn, text)
        if q["question"]:
            return notify_ask.answer(conn, q, now, text=text)
        prompt = outbox.prompt_latest(conn, since=stamp(now - ANSWER_WINDOW))
    if prompt:
        did = _reply(conn, msg, prompt, db, now)
        if did not in UNANSWERED:
            with transaction(conn):
                outbox.prompt_answered(conn, prompt["message_id"], at=stamp(now))
        return did
    telegram.send("I couldn't tell what that was for. Tap ✎, 📓 or Take a banker first, "
                  "then send your words; /help lists the commands.", ping=False)
    return "unplaced text"


def _record(conn, *, ok: bool, detail: str, now: dt.datetime) -> None:
    """One row a tap or reply, so a failing webhook shows on the failure check."""
    with transaction(conn):
        job_log.record_source(conn, "notify_inbound", ok=ok, detail=detail[:500],
                              at=stamp(now))
