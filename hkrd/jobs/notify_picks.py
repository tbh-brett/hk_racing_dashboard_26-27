"""The owner's horses on the phone: YES or NO, the evening before (docs/notify.md).

Asked for on 31 Dec 2026, in place of the question on every race. From 9 to 29
December the phone asked "Banker or Pass?" about 68 races and got 5 answers,
while the strikes (`query/day_one`) count only a YES given before race 1. So it
asks once: one list, at 21:00 the day before, of the horses that can be a strike.

    picks            the list, when the eve comes and the model has rated the card
    picks (again)    race morning, four hours before race 1, only if he has
                     answered nothing at all
    /picks           the list now, for the next meeting

ONE LIST, TWO PLACES. The horses, their order and the answers are the top of the
Briefing's (`query/day_picks`), and a tap here is the same write as a click there
(`jobs/decide_ticket`), so a YES on either is a YES on both. An answer given on
the page, a scratching, a new rating or a new note shows here within the minute,
as a silent edit: the message never buzzes twice.

THE NEWEST COPY IS THE LIST. A second copy (race morning, /picks) goes to the
foot of the chat where it can be reached, and the one before it becomes a line
saying so.

IT LOCKS WITH THE FIRST RACE, as the page does: HKJC shutting race 1's pool, or
its result, never the clock. The buttons go and the message says what stands.

WHAT A MINUTE COSTS. The list is rebuilt only when something it shows has changed
(`meeting_calls.picks_mark`, one query); everything heavy is imported inside the
functions that build, so a minute with nothing new does not pay for it.
"""
from __future__ import annotations

import datetime as dt
import threading
from pathlib import Path
from types import ModuleType
from typing import Any

from hkrd.jobs.notify_common import HK, date_of, runner, stamp
from hkrd.notify import SendError, compose_picks, setting, telegram
from hkrd.query import meeting_calls
from hkrd.store import notify as outbox
from hkrd.store.connect import Connection, transaction
from hkrd.store.tips import races_gone_off

__all__ = ["KIND", "facts", "build", "refresh", "tap", "command"]

KIND = "picks"
# He goes down the list faster than Telegram answers, and the webhook takes taps side
# by side: one redraw at a time, so the last one drawn is the last one read.
_DRAWING = threading.Lock()
# A message he has deleted, or one Telegram no longer lets be changed: finished.
_LOST = ("to edit not found", "can't be edited")


def facts(conn: Connection, date: str) -> dict[str, Any]:
    """The list as `notify/compose_picks` words it: each horse's line from the
    Briefing (`day_picks.waiting`), his answer to it, and what the answers make."""
    from hkrd.query import day_one, day_picks
    from hkrd.query.race_facts import STATE_MARK

    got, day = day_picks.waiting(date, conn=conn), day_one.today(date, conn=conn)
    venue = conn.execute("SELECT venue FROM races WHERE race_date = ? LIMIT 1", (date,)).fetchone()

    def shown(h: dict[str, Any]) -> dict[str, Any]:
        d = h["decision"]
        answer = (None if not d or d["late"] else
                  "no" if d["decision"] == "rejected" else "yes")
        return {**h, "answer": answer, "confidence": (d or {}).get("confidence"),
                "mark": STATE_MARK.get(h.get("state") or "", "📓")}

    listed = {(r["race_no"], r["horse_no"]) for r in day["strikes"] + day["next"]}
    return {"race_date": date, "venue": (venue[0] if venue else "") or "",
            "first_off": day["first_off"], "closed": day["closed"],
            "strikes": day["plan"]["strikes"], "rated_at": got["rated_at"],
            "noted": got["noted"], "horses": [shown(h) for h in got["horses"]],
            "bets": day["strikes"],
            "next": [r for r in day["next"] if not r["withdrawn"]],
            # A yes that is not on the list. One already a bet, or next in line, stays
            # that and needs no explaining; any of them can still be taken back.
            "others": [{**shown(h), "listed": (h["race_no"], h["horse_no"]) in listed}
                       for h in got["others"]]}


def build(conn: Connection, call: dict[str, Any]) -> dict[str, Any]:
    """One due copy of the list for `jobs/notify_meeting`: words, buttons, and the
    mark it was built at, which is what says later that it has gone stale."""
    date, mark = call["race_date"], meeting_calls.picks_mark(conn, call["race_date"])
    f = {**facts(conn, date), "again": call["key"].endswith(":again")}
    if f["again"] and not f["horses"]:
        return {"text": None}                       # nothing to remind him of
    return {"text": compose_picks.text(f), "buttons": compose_picks.buttons(f),
            "live": {"mark": mark}}


def _buttons(f: dict[str, Any]) -> list[list[dict[str, str]]] | None:
    """None until the webhook can hear a tap (`notify_race.queue` has why)."""
    return compose_picks.buttons(f) if setting("TELEGRAM_WEBHOOK_SECRET") else None


def _edit(channel: ModuleType, ref: str, text: str, buttons: Any) -> None:
    """An edit that would change nothing is not an error."""
    try:
        channel.edit(ref, text, buttons)
    except SendError as exc:
        if "not modified" not in str(exc):
            raise


def _keep(conn: Connection, key: str, text: str, buttons: Any, mark: str, *,
          closed: bool, at: str) -> None:
    """What the phone now shows, on record: the next minute compares with it."""
    with transaction(conn):
        outbox.live_edited(conn, key, text, context={"mark": mark}, at=at)
        outbox.buttons_put(conn, key, buttons or [])
        if closed:
            outbox.live_close(conn, key)


def refresh(conn: Connection, channel: ModuleType, *, now: dt.datetime
            ) -> tuple[list[str], list[str]]:
    """Bring the list up to date where something it shows has changed. (edited
    keys, errors): one that fails is tried again by the next minute."""
    rows = [r for r in outbox.live_of(conn, KIND) if r["status"] == "sent"]
    newest = {r["race_date"]: r["key"] for r in rows}         # oldest first, so the last wins
    today, at = now.astimezone(HK).date().isoformat(), stamp(now)
    can_edit = hasattr(channel, "edit")
    edited, errors = [], []
    for r in rows:
        key, date = r["key"], r["race_date"]
        if not can_edit or r["channel"] != channel.__name__.rsplit(".", 1)[-1] or date < today:
            with transaction(conn):
                outbox.live_close(conn, key)
            continue
        moved = newest[date] != key
        mark = meeting_calls.picks_mark(conn, date)
        if not moved and mark == r["context"].get("mark"):
            continue
        f = None if moved else facts(conn, date)
        text = compose_picks.MOVED if f is None else compose_picks.text(f)
        buttons = None if f is None else _buttons(f)
        changed = text != r["text"] or (buttons or []) != (outbox.buttons_get(conn, key) or [])
        if changed:
            try:
                _edit(channel, r["channel_message_id"], text, buttons)
            except SendError as exc:
                with transaction(conn):
                    outbox.live_error(conn, key, str(exc))
                    if any(x in str(exc) for x in _LOST):
                        outbox.live_close(conn, key)
                errors.append(f"edit {key}: {exc}")
                continue
            edited.append(key)
        _keep(conn, key, text, buttons, mark, closed=moved or bool(f and f["closed"]), at=at)
    return edited, errors


# ── from the phone ───────────────────────────────────────────────────────────
def _answer(conn: Connection, cq: dict[str, Any], date: str, now: dt.datetime,
            say: Any) -> str:
    """The line over the chat first, which is what tells him the tap was taken, then
    the message he tapped as it now stands. `say` is the line, or a function of the
    list as it stands. Returns nothing, or why the message could not be redrawn:
    the answer is saved by then, so that is kept with the tap's record, and the next
    minute redraws it. Telegram allows a group some twenty changes a minute, and nine
    o'clock with a dozen quick taps is more."""
    with _DRAWING:
        mark, f = meeting_calls.picks_mark(conn, date), facts(conn, date)
        telegram.answer(cq["id"], say(f) if callable(say) else say)
        ref = telegram.ref_of(cq["message"])
        text, buttons = compose_picks.text(f), compose_picks.buttons(f)
        key = outbox.key_for_message(conn, ref)
        try:
            _edit(telegram, ref, text, buttons)
        except SendError as exc:
            if key:
                with transaction(conn):
                    outbox.live_error(conn, key, str(exc))
            return f" · not redrawn yet: {exc}"
        if key:
            _keep(conn, key, text, buttons, mark, closed=f["closed"], at=stamp(now))
    return ""


def _said(f: dict[str, Any], race_no: int, horse_no: int, name: str) -> str:
    """What a YES made, in the line shown over the chat."""
    k = (race_no, horse_no)
    if k in {(b["race_no"], b["horse_no"]) for b in f["bets"]}:
        return f"YES to {name}: one of the day's bets."
    if k in {(b["race_no"], b["horse_no"]) for b in f["next"]}:
        return f"YES to {name}: next in line."
    return f"YES to {name}, but it can't be a bet now: the list says why."


def tap(conn: Connection, data: list[str], cq: dict[str, Any], db: Path | None,
        now: dt.datetime) -> str:
    """y|date|race|horse|a (yes) or r (no)."""
    from hkrd.jobs import decide_ticket
    from hkrd.jobs.notify_desk import REFUSALS
    from hkrd.store import tickets

    date, race_no, horse_no, act = date_of(data[1]), int(data[2]), int(data[3]), data[4]
    if act not in ("a", "r"):                       # never taken for a yes
        telegram.answer(cq["id"], "That button is from an older version.")
        return "unknown tap"
    if races_gone_off(conn, date):
        return "late pick" + _answer(conn, cq, date, now,
                                     "Race 1 has gone: your answers stand as they were.")
    run = runner(conn, date, race_no, horse_no)
    if run is None:
        return "not in race" + _answer(conn, cq, date, now,
                                       f"#{horse_no} is not running in R{race_no}.")
    # The answer already on this horse, here or on the page. Kelvin's is not his, and
    # neither is one made after the race had gone. Said again, it is not written
    # again: that would drop the reason and the partners the Desk has on it.
    held = tickets.decision(conn, date, race_no, horse_no)
    if held and ((held["account"] or "").lower() == "kelvin" or held["late"]):
        held = None
    was = held and ("r" if held["decision"] == "rejected" else "a")
    if was != act:
        try:
            decide_ticket.decide(date, race_no, horse_no, account="brett", db=db, now=now,
                                 decision="accept" if act == "a" else "reject",
                                 bet="place" if act == "a" else "ticket")
        except REFUSALS as exc:
            telegram.answer(cq["id"], f"Not saved: {exc}"[:190])
            return "refused"
    name = run["horse_name"]
    return f"{'yes' if act == 'a' else 'no'} {race_no}-{horse_no}" + _answer(
        conn, cq, date, now, f"NO to {name}." if act == "r" else
        lambda f: _said(f, race_no, horse_no, name))


def _next_meeting(conn: Connection, today: str) -> str | None:
    """Today's card while it is on, else the next one the model has rated."""
    for (d,) in conn.execute("SELECT DISTINCT race_date FROM races WHERE race_date >= ?"
                             " ORDER BY race_date", (today,)):
        if meeting_calls.rated(conn, d):
            return d
    return None


def command(conn: Connection, now: dt.datetime) -> str:
    """/picks: the list now, at the foot of the chat, and kept up to date there."""
    date = _next_meeting(conn, now.astimezone(HK).date().isoformat())
    if date is None:
        telegram.send("No card is rated yet. The model usually has one by early afternoon on "
                      "the day before a meeting.", ping=False)
        return "picks: no card"
    mark, f, at = meeting_calls.picks_mark(conn, date), facts(conn, date), stamp(now)
    text, buttons = compose_picks.text(f), _buttons(f)
    ref = telegram.send(text, ping=False, buttons=buttons)
    if not f["closed"]:
        key = f"{KIND}:{date}:{at}"
        with transaction(conn):
            outbox.queue(conn, {"key": key, "kind": KIND, "race_date": date, "race_no": None,
                                "ping": False, "text": text, "expires_at": at}, at=at)
            outbox.mark_sent(conn, key, ref, channel="telegram", at=at)
            outbox.live_put(conn, key, KIND, date, None, {"mark": mark}, text)
            outbox.buttons_put(conn, key, buttons or [])
    return f"picks {date}"
