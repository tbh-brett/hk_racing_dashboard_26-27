"""Once, after 15 Dec 2026: take down the questions the bot asked with a force reply.

Until then every question the bot asked for a line of text (✎ note, 📓 why
book it, banker number, reason, partners, night note) was a Telegram force
reply, and Telegram keeps a force reply attached to whatever is typed next, in
every chat and on every device, until that question is answered. One
unanswered ✎ on CASA ROCHESTER rode along on every message the owner sent.

New questions are plain messages (notify/telegram.send). The old ones still
carry the force reply, and the only sure way to take it away is to delete the
message, which Telegram allows for 48 hours. Deleting it does not close the
question: notify_prompts keeps the row, so an answer typed in the next twenty
minutes still finds it. Run once, by the minute job, and remembered in
notify_prefs so it never runs again.
"""
from __future__ import annotations

import datetime as dt

from hkrd.jobs.notify_common import stamp
from hkrd.notify import telegram
from hkrd.store import notify as outbox
from hkrd.store.connect import Connection, transaction

__all__ = ["DONE", "unstick_once"]

DONE = "force_reply_cleared"
DELETABLE = dt.timedelta(hours=47)      # Telegram's 48, with a margin


def unstick_once(conn: Connection, now: dt.datetime) -> tuple[list[str], list[str]]:
    """(deleted, could not) -- each a prompt's message reference and kind.
    Answered questions are left: a reply to one clears it, and the inbound
    side no longer saves anything over an answer."""
    if outbox.pref_get(conn, DONE):
        return [], []
    deleted, missed = [], []
    for p in outbox.prompts_open(conn, since=stamp(now - DELETABLE)):
        try:
            telegram.delete(p["message_id"])
            deleted.append(f"{p['message_id']} {p['kind']}")
        except telegram.TelegramError as exc:
            # Gone already, or past Telegram's window: said in the job's report.
            missed.append(f"{p['message_id']} {p['kind']}: {exc}")
    with transaction(conn):
        outbox.pref_set(conn, DONE, stamp(now), at=stamp(now))
    return deleted, missed
