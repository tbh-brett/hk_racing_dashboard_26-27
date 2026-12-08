"""The race-day half of the messenger's minute (docs/proposal-messenger.md, phase 1).

`jobs/notify` calls `plan` to find the race-day messages that are new this
minute, queues them in the same outbox as the failure alerts, sends what is
due, and then calls `edit` to keep the live ones current:

  a race call is sent at T-20; from T-10 it is edited each minute with the
  late money, and when the pool shuts it is stamped OFF and closed;
  a result is edited when HKJC posts its incident lines after the placings.

An edit never makes the phone buzz. What does, besides each call and result,
is a CHANGE: the field a sent call showed has changed.

THE LATE MONEY NEVER BUZZES. The proposal had one extra buzz when a horse the
call named moved 15% in the last ten minutes. Measured on 200 races since
1 Oct: a horse in the market's top four moved 25% or more in that window in 88%
of races, and 50% or more in 53%. A buzz that fires in most races says nothing,
so the move is shown in the call, edited each minute, and nowhere else.

A message whose facts cannot be built is left out and named in `errors`, which
`jobs/notify` records as a failed run -- and so the failure check says so on
the next tick. One race failing to build must not hold up every other message.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import dataclass, field
from types import ModuleType
from typing import Any

from hkrd.notify import SendError, compose_race, fit, setting
from hkrd.query import race_calls
from hkrd.store import notify as outbox
from hkrd.store.connect import Connection, transaction

__all__ = ["RaceTick", "plan", "queue", "edit"]

RESULT_LIVE = dt.timedelta(hours=3)     # how long a result waits for its incidents


@dataclass
class RaceTick:
    fresh: list[dict[str, Any]] = field(default_factory=list)
    expire: list[str] = field(default_factory=list)       # calls whose race has gone
    contexts: list[tuple[str, dict, list]] = field(default_factory=list)   # changed fields
    skip: list[dict[str, Any]] = field(default_factory=list)   # due, but nothing to say
    errors: list[str] = field(default_factory=list)


def _facts() -> ModuleType:
    """`query/race_facts`, loaded only on a minute that builds something: it
    pulls in the Race Day card and the Screen (about 1.7 s), which an idle
    minute -- most minutes of most days -- must not pay for."""
    from hkrd.query import race_facts
    return race_facts


Built = tuple[str, "dict[str, Any] | None", "list[list[dict[str, str]]] | None"]


def _build(conn: Connection, c: dict[str, Any]) -> Built:
    """The text of a due message, its context if it stays live, its buttons."""
    race_facts = _facts()
    if c["kind"] == "race_call":
        facts = race_facts.call(conn, c["race_date"], c["race_no"])
        text = compose_race.call(facts)
        return (text, {**facts["context"], "base": text, "off_time": facts["off_time"]},
                compose_race.call_buttons(facts))
    if c["kind"] == "result":
        facts = race_facts.result(conn, c["race_date"], c["race_no"])
        return compose_race.result(facts), facts["context"], compose_race.result_buttons(facts)
    if c["kind"] == "night":
        return compose_race.night(race_facts.night(conn, c["race_date"])), None, None
    if c["kind"] == "answer_nudge":
        call = f"race_call:{c['race_date']}:R{c['race_no']}"
        return compose_race.nudge(c["race_no"]), None, outbox.buttons_get(conn, call)
    raise ValueError(f"no wording for race-day message {c['kind']!r}")


def _diff(old: list[list[Any]], new: list[list[Any]]) -> list[str]:
    """What changed between the field a call showed and the field now."""
    was = {r[0]: r for r in old}
    now = {r[0]: r for r in new}
    out = []
    for no in sorted(set(was) | set(now)):
        a, b = was.get(no), now.get(no)
        if b is None:
            out.append(f"#{no} {a[1]} withdrawn")
        elif a is None:
            out.append(f"#{no} {b[1]} added to the field")
        elif a[2] != b[2]:
            out.append(f"#{no} {b[1]}: rider {a[2]} → {b[2]}")
    return out


def plan(conn: Connection, *, now: dt.datetime, quiet: bool) -> RaceTick:
    """The race-day messages new at `now`, worded, and what has gone stale."""
    tick = RaceTick()
    today = now.astimezone(race_calls.HK).date().isoformat()
    due = race_calls.due(conn, now=now)
    seen = outbox.known(conn, [c["key"] for c in due])
    for c in due:
        if c["key"] in seen:
            continue
        try:
            text, context, buttons = _build(conn, c)
        except Exception as exc:                    # noqa: BLE001 — recorded, not swallowed
            tick.errors.append(f"{c['key']}: {type(exc).__name__}: {exc}")
            continue
        tick.fresh.append({**c, "ping": c["ping"] and not quiet, "text": text,
                           "live": context, "buttons": buttons})
    card = {r["race_no"]: r for r in race_calls.races(conn, today, now=now)}
    extra = []
    for row in outbox.live_open(conn, today):
        if row["kind"] != "race_call":
            continue
        r = card.get(row["race_no"])
        if r is None:
            continue
        if r["closed_at"] or r["has_result"]:
            tick.expire.append(row["key"])          # if it never went, it never will
            continue
        if row["status"] != "sent":
            continue
        ctx, key = row["context"], f"{today}:R{row['race_no']}"
        now_field = race_calls.field(conn, today, row["race_no"])
        if now_field != ctx["field"]:
            changes = _diff(ctx["field"], now_field)
            stamp = hashlib.sha1(json.dumps(now_field).encode()).hexdigest()[:10]
            extra.append({"kind": "change", "key": f"change:{key}:{stamp}",
                          "race_date": today, "race_no": row["race_no"], "ping": not quiet,
                          "expires_at": row_expiry(r), "text": compose_race.change(
                              row["race_no"], changes), "live": None})
            try:
                facts = _facts().call(conn, today, row["race_no"])
            except Exception as exc:                # noqa: BLE001 — recorded, not swallowed
                tick.errors.append(f"recall R{row['race_no']}: {type(exc).__name__}: {exc}")
            else:
                text = compose_race.call(facts)
                tick.contexts.append((row["key"], {**facts["context"], "base": text,
                                                   "off_time": facts["off_time"]},
                                      compose_race.call_buttons(facts)))
    known = outbox.known(conn, [x["key"] for x in extra])
    tick.fresh += [x for x in extra if x["key"] not in known]
    return tick


def row_expiry(race: dict[str, Any]) -> str:
    """A change is worth sending until fifteen minutes past the scheduled off."""
    off = race["off"] + dt.timedelta(minutes=race_calls.CALL_GRACE_MIN)
    return off.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat()


def queue(conn: Connection, tick: RaceTick, *, stamp: str) -> list[str]:
    """Queue the new messages, register the live ones, expire the stale calls.

    Buttons only once the webhook's secret is set: until Telegram is pointed at
    the dashboard a tap goes nowhere, and a button that does nothing teaches
    the owner not to trust the ones that will."""
    taps = bool(setting("TELEGRAM_WEBHOOK_SECRET"))
    queued = []
    for m in tick.fresh:
        m["text"] = fit(m["text"])
        if outbox.queue(conn, m, at=stamp):
            queued.append(m["key"])
            if m.get("live") is not None:
                outbox.live_put(conn, m["key"], m["kind"], m["race_date"], m["race_no"],
                                m["live"], m["text"])
                if m.get("live_closed"):
                    outbox.live_close(conn, m["key"])      # kept for reading, never edited
            if m.get("buttons") and taps:
                outbox.buttons_put(conn, m["key"], m["buttons"])
    outbox.expire_keys(conn, tick.expire)
    for c in tick.skip:
        outbox.skip(conn, c, at=stamp)
    for key, ctx, buttons in tick.contexts:
        outbox.live_context(conn, key, ctx)
        if taps:
            outbox.buttons_put(conn, key, buttons)
    return queued


def _call_text(conn: Connection, row: dict[str, Any], race: dict[str, Any]) -> str:
    ctx = row["context"]
    text = ctx["base"]
    if race["closed_at"] or (race["to_off"] is not None and race["to_off"] <= race_calls.LATE_MIN):
        moves = race_calls.late_moves(conn, row["race_date"], row["race_no"], ctx["interest"],
                                      off_time=ctx.get("off_time"))
        text += compose_race.late_block(moves, {int(k): v for k, v in ctx["names"].items()})
    if race["closed_at"]:
        text += compose_race.off_stamp(race["closed_at"])
    return text


def _incidents(conn: Connection, date: str, race_no: int) -> int:
    return conn.execute(
        "SELECT count(*) FROM runner_comments WHERE race_date = ? AND race_no = ?"
        " AND source = 'incident'", (date, race_no)).fetchone()[0]


def edit(conn: Connection, channel: ModuleType, *, now: dt.datetime) -> tuple[list[str], list[str]]:
    """Bring every sent, live message up to date. (edited keys, errors). A
    channel that cannot edit (ntfy) edits nothing; its live rows are closed."""
    today = now.astimezone(race_calls.HK).date().isoformat()
    rows = [r for r in outbox.live_open(conn, today) if r["status"] == "sent"]
    edited, errors = [], []
    can_edit = hasattr(channel, "edit")
    card = {r["race_no"]: r for r in race_calls.races(conn, today, now=now)}
    for row in rows:
        if not can_edit or row["channel"] != channel.__name__.rsplit(".", 1)[-1]:
            with transaction(conn):
                outbox.live_close(conn, row["key"])
            continue
        race = card.get(row["race_no"])
        if race is None:
            continue
        done = False
        buttons = outbox.buttons_get(conn, row["key"])
        if row["kind"] == "race_call":
            text = _call_text(conn, row, race)
            done = bool(race["closed_at"] or race["has_result"])
            context = None
            if done:
                buttons = None              # the off takes the Banker taps away
        elif row["kind"] != "result":
            with transaction(conn):
                outbox.live_close(conn, row["key"])
            continue
        else:                                       # a result, waiting for incidents
            count = _incidents(conn, today, row["race_no"])
            text, context = row["text"], None
            if count > row["context"].get("incidents", 0):
                facts = _facts().result(conn, today, row["race_no"])
                text, context = compose_race.result(facts), facts["context"]
            sent = dt.datetime.fromisoformat(row["sent_at"])
            done = now - sent > RESULT_LIVE
        if text != row["text"] or (done and row["kind"] == "race_call"):
            try:
                channel.edit(int(row["channel_message_id"]), text, buttons)
            except SendError as exc:
                if "not modified" not in str(exc):
                    with transaction(conn):
                        outbox.live_error(conn, row["key"], str(exc))
                    errors.append(f"edit {row['key']}: {exc}")
                    continue
            with transaction(conn):
                outbox.live_edited(conn, row["key"], text, context=context,
                                   at=now.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat())
            edited.append(row["key"])
        if done:
            with transaction(conn):
                outbox.live_close(conn, row["key"])
    return edited, errors


def after_send(conn: Connection, channel: ModuleType, message: dict[str, Any],
               message_id: str, *, now: dt.datetime) -> None:
    """What follows a message once it has gone: under the night's summary, the
    question his night note answers. Telegram only, and only once the webhook
    can hear the reply."""
    if (message["kind"] == "night" and getattr(channel, "__name__", "").endswith("telegram")
            and setting("TELEGRAM_WEBHOOK_SECRET")):
        from hkrd.jobs import notify_review
        notify_review.ask_night_note(conn, message["race_date"], message_id, now)
