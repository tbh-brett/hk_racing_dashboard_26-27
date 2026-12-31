"""The race messenger's minute: what is worth saying, said once (docs/notify.md).

    python -m hkrd.jobs.notify [--db PATH] [--quiet]
    python -m hkrd.jobs.notify --dry-run          # print what would go, send nothing
    python -m hkrd.jobs.notify --test             # two messages, to check the phone

The schedule is the dumbest line in the crontab, as the odds capture's is: every
minute, and the job decides. It asks `query/alerts` what is broken now and
`jobs/notify_race` what a race day owes (a call at T-20 for every race, a
result when the placings land, the night's summary), has `notify/compose` and
`notify/compose_race` word anything new, queues it in the outbox
(`store/notify`) so that each key is said once, sends what the outbox holds,
and then edits the live race calls with the late money and the owner's list with
his answers (`jobs/notify_picks`). A tick with nothing
new and nothing to retry is a few reads and no network.

QUIET HOURS. 00:30 to 07:30 in Hong Kong a message still goes, but silently: a
04:10 model fit that failed is worth reading at breakfast, not at 04:10. Race
nights end before 00:30. /quiet from the phone does the same for as long as
it says (`jobs/notify_inbound`).

WHICH CHANNEL. Telegram if its token and chat id are set, otherwise ntfy if a
topic is (`notify/transport`). A machine with neither queues nothing and says
how much it would have sent; switching a channel on later sends only what is
still within its time.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hkrd.jobs import (notify_meeting, notify_picks, notify_race, notify_topics,
                       notify_unstick)
from hkrd.notify import SendError, compose, telegram, transport
from hkrd.query import alerts as alerts_q
from hkrd.store import job_log
from hkrd.store import notify as outbox
from hkrd.store.connect import get_conn, init_db, transaction

__all__ = ["run", "main", "NotifyReport", "quiet_hours", "quiet_now"]

JOB = "notify"
QUIET_FROM = dt.time(0, 30)
QUIET_TO = dt.time(7, 30)


@dataclass
class NotifyReport:
    alerts: int = 0
    queued: list[str] = field(default_factory=list)
    sent: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    expired: int = 0
    edited: list[str] = field(default_factory=list)
    edit_errors: list[str] = field(default_factory=list)   # retried next minute
    unstuck: list[str] = field(default_factory=list)       # old force replies taken down
    errors: list[str] = field(default_factory=list)     # race messages not built
    skipped: str = ""                       # why nothing was sent at all

    @property
    def idle(self) -> bool:
        return not (self.queued or self.sent or self.failed or self.expired
                    or self.edited or self.errors or self.edit_errors or self.unstuck)

    def render(self) -> str:
        line = (f"notify: {self.alerts} alert(s) true · {len(self.queued)} new · "
                f"{len(self.sent)} sent · {len(self.edited)} edited · "
                f"{len(self.failed)} failed · {self.expired} expired"
                + (f" · {len(self.errors)} NOT BUILT" if self.errors else ""))
        lines = [line + (f" — {self.skipped}" if self.skipped else "")]
        lines += [f"  sent    {k}" for k in self.sent]
        lines += [f"  edited  {k}" for k in self.edited]
        lines += [f"  FAILED  {k}" for k in self.failed]
        lines += [f"  edit    {k} (retried next minute)" for k in self.edit_errors]
        lines += [f"  ERROR   {k}" for k in self.errors]
        lines += [f"  unstuck {k}" for k in self.unstuck]
        return "\n".join(lines)


def quiet_hours(now: dt.datetime) -> bool:
    local = now.astimezone(alerts_q.HK).time()
    return QUIET_FROM <= local < QUIET_TO


def quiet_now(conn, now: dt.datetime) -> bool:
    """Overnight, or inside a /quiet the owner sent from the phone."""
    until = outbox.pref_get(conn, "quiet_until")
    stamp = now.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat()
    return quiet_hours(now) or bool(until and until > stamp)


def _messages(conn, now: dt.datetime) -> tuple[int, list[dict[str, Any]]]:
    """Every alert true now that has not been queued before, worded."""
    found = alerts_q.current(conn, now=now)
    keys = [a["key"] for a in found] + [a["after_key"] for a in found if a.get("after_key")]
    seen = outbox.known(conn, keys)
    quiet = quiet_now(conn, now)
    out = []
    for a in found:
        if a["key"] in seen:
            continue
        # "Working again" is only news to someone who was told it broke.
        if a.get("after_key") and a["after_key"] not in seen:
            continue
        out.append({"key": a["key"], "kind": a["kind"],
                    "race_date": a.get("race_date"), "race_no": a.get("race_no"),
                    "ping": a["ping"] and not quiet, "expires_at": a["expires_at"],
                    "text": compose.text(a)})
    return len(found), out


def run(db: Path | None = None, *, now: dt.datetime | None = None,
        dry_run: bool = False) -> NotifyReport:
    now = now or dt.datetime.now(dt.timezone.utc)
    stamp = now.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat()
    report = NotifyReport()
    conn = get_conn(db)
    try:
        init_db(conn)
        report.alerts, fresh = _messages(conn, now)
        channel = transport.active()
        if channel is None and not dry_run:
            # Before the race day is planned: building a race call costs
            # seconds, and with nowhere to send it nothing would remember it
            # was built, so it would be built again every minute.
            report.skipped = (f"no channel configured; {len(fresh)} message(s) not sent "
                              "(TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID, or NTFY_TOPIC)")
            return report
        quiet = quiet_now(conn, now)
        race = notify_race.plan(conn, now=now, quiet=quiet)
        meet = notify_meeting.plan(conn, now=now, quiet=quiet)
        race.fresh += meet.fresh
        race.errors += meet.errors
        report.errors += race.errors
        if dry_run:
            report.queued = [m["key"] for m in fresh + race.fresh]
            report.skipped = "dry run: nothing queued or sent"
            for m in fresh + race.fresh:
                print(f"--- {m['key']} ({'buzz' if m['ping'] else 'silent'})\n{m['text']}")
            return report
        via = transport.name(channel)
        with transaction(conn):
            report.expired = outbox.expire(conn, now=stamp)
            report.queued = [m["key"] for m in fresh if outbox.queue(conn, m, at=stamp)]
            report.queued += notify_race.queue(conn, race, stamp=stamp)
        for m in outbox.sendable(conn, now=stamp):
            try:
                buttons = outbox.buttons_get(conn, m["key"]) if via == "telegram" else None
                # Its topic in the owner's group, once /setup has made one.
                to = notify_topics.where(conn, m["kind"]) if via == "telegram" else None
                extra = {**({"buttons": buttons} if buttons else {}), **({"to": to} if to else {})}
                mid = channel.send(m["text"], ping=bool(m["ping"]), **extra)
            except SendError as exc:
                with transaction(conn):
                    outbox.mark_failed(conn, m["key"], str(exc))
                report.failed.append(f"{m['key']}: {exc}")
                # One timeout a tick, not one per message: the rest stay due
                # for the next minute rather than holding this one for minutes.
                break
            with transaction(conn):
                outbox.mark_sent(conn, m["key"], mid, channel=via, at=stamp)
            report.sent.append(m["key"])
            try:
                # A question asked under it (the night note) goes where it went.
                with telegram.conversation(*to) if to else contextlib.nullcontext():
                    notify_race.after_send(conn, channel, m, mid, now=now)
            except SendError as exc:
                report.failed.append(f"after {m['key']}: {exc}")
        # An edit that fails is retried by the next minute's (its text still
        # differs), so it is reported here and in the log but does not fail the
        # run. On 9 Dec five one-minute edit hiccups each buzzed "notify failed"
        # and then "working again": ten messages for nothing.
        report.edited, report.edit_errors = notify_race.edit(conn, channel, now=now)
        try:
            edited, errors = notify_picks.refresh(conn, channel, now=now)
        except Exception as exc:                    # noqa: BLE001 — recorded, not swallowed
            edited, errors = [], []
            report.errors.append(f"the YES or NO list: {type(exc).__name__}: {exc}")
        report.edited += edited
        report.edit_errors += errors
        if via == "telegram":
            gone, missed = notify_unstick.unstick_once(conn, now)
            report.unstuck = gone + [f"not deleted {m}" for m in missed]
        if not report.idle:
            # Recorded only when something happened: an idle minute writing a
            # row would be 1,440 rows a day saying nothing. A race message that
            # could not be built fails the run, so the failure check says so.
            with transaction(conn):
                job_log.record_source(conn, JOB, ok=not (report.failed or report.errors),
                                      detail="; ".join([report.render().split("\n")[0]]
                                                       + report.errors + report.edit_errors
                                                       + report.unstuck)[:2000], at=stamp)
        return report
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, default=None)
    ap.add_argument("--dry-run", action="store_true",
                    help="print what would be sent; queue and send nothing")
    ap.add_argument("--test", action="store_true",
                    help="send one message to check the bot, and stop")
    ap.add_argument("--quiet", action="store_true",
                    help="say nothing on a tick that did nothing")
    a = ap.parse_args(argv)
    if a.test:
        channel = transport.active()
        if channel is None:
            print("notify: no channel configured "
                  "(TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID, or NTFY_TOPIC)")
            return 1
        # Two, because the difference between them is what is being tested.
        loud = channel.send("✓ <b>hkrd messenger is connected</b>\nThis one should "
                            "buzz. Failures and the race-day check will arrive here.")
        quiet = channel.send("✓ <b>hkrd messenger: a silent one</b>\nThis one should "
                             "arrive without sound, as overnight messages and the "
                             "all-clear do.", ping=False)
        print(f"notify: two test messages sent via {transport.name(channel)} "
              f"(ids {loud}, {quiet})")
        return 0
    report = run(a.db, dry_run=a.dry_run)
    if not (a.quiet and report.idle and not report.skipped.startswith("dry")):
        print(report.render())
    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
