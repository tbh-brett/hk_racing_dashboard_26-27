"""The owner's group with Topics: set it up from the phone, and route to it.

`/setup`, typed in a group where Topics are on and the bot is an admin, makes
one topic a stream (`notify/topics.TOPICS`), says in each what it is for, and
from the next minute every message goes to its topic instead of the private
chat. `/setup private` sends them back. The private chat keeps working either
way: a command typed there is answered there.

Kept in `notify_prefs`, so a deploy or a restart changes nothing:

    tg_group                 the group's chat id; absent or empty = private chat
    tg_topic:{group}:{key}   each topic's thread id, per group, so a second
                             group never posts into the first one's threads
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from hkrd.jobs.notify_common import e, stamp
from hkrd.notify import telegram
from hkrd.notify.topics import TOPICS, topic_for
from hkrd.store import notify as outbox
from hkrd.store.connect import Connection, transaction

__all__ = ["GROUP", "group", "where", "setup"]

GROUP = "tg_group"

HOW = ("To split the messages into topics:\n"
       "1. Make a Telegram group with just you and me (@hkrd_brief_bot).\n"
       "2. Group settings → turn on <b>Topics</b>.\n"
       "3. Make me an <b>admin</b> with “Manage topics” on.\n"
       "4. Type /setup in the group.")


def _key(group_id: str, topic: str) -> str:
    return f"tg_topic:{group_id}:{topic}"


def group(conn: Connection) -> str | None:
    """The group messages go to, or None for the private chat."""
    return outbox.pref_get(conn, GROUP) or None


def where(conn: Connection, kind: str) -> tuple[str, int | None] | None:
    """(group, topic) for a message kind, or None while delivery is private.
    A topic with no thread on record goes to the group's General."""
    gid = group(conn)
    if gid is None:
        return None
    tid = outbox.pref_get(conn, _key(gid, topic_for(kind)))
    return gid, (int(tid) if tid else None)


def setup(conn: Connection, msg: dict[str, Any], rest: str, now: dt.datetime) -> str:
    if rest.strip().lower() in ("private", "off"):
        with transaction(conn):
            outbox.pref_set(conn, GROUP, None, at=stamp(now))
        telegram.send("Back to the private chat: messages come there from the next minute. "
                      "/setup in the group moves them again.", ping=False)
        return "setup: private"
    chat = msg.get("chat") or {}
    if chat.get("type") == "private":
        telegram.send(HOW, ping=False)
        return "setup: asked in private"
    if not chat.get("is_forum"):
        telegram.send("Topics are off in this group. Group settings → turn on Topics, "
                      "then /setup again.", ping=False)
        return "setup: topics off"
    gid = str(chat["id"])
    ids: dict[str, int] = {}
    for key, topic in TOPICS.items():
        old = outbox.pref_get(conn, _key(gid, key))
        if old:
            # Set up before: say what the topic is for in it again, which also
            # proves the thread still exists. A topic he deleted is made anew.
            try:
                telegram.send(f"<b>{e(topic.name)}</b>: {e(topic.about)}", ping=False,
                              to=(gid, int(old)))
                ids[key] = int(old)
                continue
            except telegram.TelegramError as exc:
                if "thread" not in str(exc).lower():
                    raise
        try:
            tid = telegram.create_topic(gid, topic.name, topic.color)
        except telegram.TelegramError as exc:
            telegram.send(f"I couldn't make the topics ({e(exc)}). Make me an admin with "
                          "“Manage topics” on, then /setup again.", ping=False)
            return f"setup: {exc}"
        telegram.send(f"<b>{e(topic.name)}</b>: {e(topic.about)}", ping=False, to=(gid, tid))
        ids[key] = tid
    with transaction(conn):
        for key, tid in ids.items():
            outbox.pref_set(conn, _key(gid, key), str(tid), at=stamp(now))
        outbox.pref_set(conn, GROUP, gid, at=stamp(now))
    telegram.send("✓ <b>Set up.</b> From the next minute every message comes to this group, "
                  "each in its topic. Mute a topic from its ⋯ menu: Race day and System "
                  "are the ones to keep loud. Your private chat still answers commands; "
                  "/setup private sends everything back there.", ping=False)
    return f"setup: {len(ids)} topics in {gid}"
