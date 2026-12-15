"""Once, after 15 Dec 2026: take down the questions the bot asked with a force reply.

Until then every question the bot asked for a line of text (✎ note, 📓 why
book it, banker number, reason, partners, night note) was a Telegram force
reply, and Telegram keeps a force reply attached to whatever is typed next, in
every chat and on every device. Answering it on one device did not clear it on
the others: the owner answered the ✎ on CASA ROCHESTER on 14 Dec and it still
rode along on every message he sent the next morning.

New questions are plain messages (notify/telegram.send). For the old ones, two
things, because no single one is sure on every Telegram app:

  * every question message of the last 48 hours is deleted, answered or not --
    Telegram lets a bot delete for 48 hours, and a deleted message cannot hold
    a reply box. The rows in notify_prompts stay as they were, so the notes are
    untouched and an open question still takes the next message;
  * one silent message in the private chat, and in the group if there is one,
    tells Telegram to drop any reply box still open there (ReplyKeyboardRemove).

Run once, by the minute job, and remembered in notify_prefs so it never runs
again.
"""
from __future__ import annotations

import datetime as dt

from hkrd.jobs import notify_topics
from hkrd.jobs.notify_common import stamp
from hkrd.notify import telegram
from hkrd.store import notify as outbox
from hkrd.store.connect import Connection, transaction

__all__ = ["DONE", "NOTICE", "unstick_once"]

DONE = "force_reply_cleared"
DELETABLE = dt.timedelta(hours=47)      # Telegram's 48, with a margin
NOTICE = ("✓ The reply box no longer opens by itself. To answer one of my questions, "
          "just send your next message; your notes are all kept.")


def unstick_once(conn: Connection, now: dt.datetime) -> tuple[list[str], list[str]]:
    """(done, could not): each a message reference and what it was."""
    if outbox.pref_get(conn, DONE):
        return [], []
    done, missed = [], []
    for p in outbox.prompts_since(conn, since=stamp(now - DELETABLE)):
        try:
            telegram.delete(p["message_id"])
            done.append(f"{p['message_id']} {p['kind']} deleted")
        except telegram.TelegramError as exc:
            # Gone already, or past Telegram's window: said in the job's report.
            missed.append(f"{p['message_id']} {p['kind']}: {exc}")
    group = notify_topics.group(conn)
    for to in [None] + ([(group, None)] if group else []):
        try:
            done.append(f"{telegram.clear_reply_box(NOTICE, to=to)} reply box cleared")
        except telegram.TelegramError as exc:
            missed.append(f"reply box in {to[0] if to else 'private chat'}: {exc}")
    with transaction(conn):
        outbox.pref_set(conn, DONE, stamp(now), at=stamp(now))
    return done, missed
