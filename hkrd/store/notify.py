"""The race messenger's outbox (docs/notify.md): every message, once.

`jobs/notify` runs every minute and re-asks what is worth saying each time, so
the same alert comes back on every tick until its cause clears. This table is
what turns that into one message: a key already here is never queued again.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from .connect import Connection

__all__ = ["known", "queue", "sendable", "mark_sent", "mark_failed",
           "expire", "recent", "MAX_ATTEMPTS"]

# A send that fails is retried each minute until it expires or has failed
# this often, whichever comes first. Five is five minutes of Telegram being
# unreachable, which is long enough that the error itself is the story.
MAX_ATTEMPTS = 5


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def known(conn: Connection, keys: list[str]) -> set[str]:
    """Which of these keys have ever been queued, whatever became of them."""
    if not keys:
        return set()
    marks = ",".join("?" * len(keys))
    return {r[0] for r in conn.execute(
        f"SELECT key FROM notify_outbox WHERE key IN ({marks})", keys)}


def queue(conn: Connection, msg: dict[str, Any], *, at: str | None = None) -> bool:
    """Queue one message. False when its key was queued before: never twice."""
    cur = conn.execute(
        "INSERT INTO notify_outbox (key, kind, race_date, race_no, ping, text,"
        " created_at, expires_at, status) VALUES (?,?,?,?,?,?,?,?,'due')"
        " ON CONFLICT (key) DO NOTHING",
        (msg["key"], msg["kind"], msg.get("race_date"), msg.get("race_no"),
         int(bool(msg["ping"])), msg["text"], at or _now(), msg["expires_at"]))
    return cur.rowcount == 1


def expire(conn: Connection, *, now: str | None = None) -> int:
    """Close every unsent message past its time. How many."""
    return conn.execute(
        "UPDATE notify_outbox SET status = 'expired'"
        " WHERE status IN ('due', 'failed') AND expires_at <= ?",
        (now or _now(),)).rowcount


def sendable(conn: Connection, *, now: str | None = None) -> list[dict[str, Any]]:
    """Messages still to send, oldest first: due, or failed with tries left."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM notify_outbox"
        " WHERE status IN ('due', 'failed') AND expires_at > ? AND attempts < ?"
        " ORDER BY created_at, key", (now or _now(), MAX_ATTEMPTS))]


def mark_sent(conn: Connection, key: str, message_id: str, *, channel: str,
              at: str | None = None) -> None:
    conn.execute(
        "UPDATE notify_outbox SET status = 'sent', sent_at = ?, channel = ?,"
        " channel_message_id = ?, attempts = attempts + 1, error = NULL WHERE key = ?",
        (at or _now(), channel, str(message_id), key))


def mark_failed(conn: Connection, key: str, error: str) -> None:
    conn.execute(
        "UPDATE notify_outbox SET status = 'failed', attempts = attempts + 1,"
        " error = ? WHERE key = ?", (error[:500], key))


def recent(conn: Connection, limit: int = 20) -> list[dict[str, Any]]:
    """The last few messages, newest first, whatever their state."""
    return [dict(r) for r in conn.execute(
        "SELECT key, kind, status, ping, created_at, sent_at, channel, attempts, error"
        " FROM notify_outbox ORDER BY created_at DESC, key LIMIT ?", (limit,))]
