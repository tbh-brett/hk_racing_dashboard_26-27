"""The race messenger's outbox (docs/notify.md): every message, once.

`jobs/notify` runs every minute and re-asks what is worth saying each time, so
the same alert comes back on every tick until its cause clears. This table is
what turns that into one message: a key already here is never queued again.
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Any

from .connect import Connection

__all__ = ["known", "queue", "sendable", "mark_sent", "mark_failed",
           "expire", "expire_keys", "recent", "MAX_ATTEMPTS",
           "live_put", "live_open", "live_edited", "live_context", "live_error",
           "live_close", "sent_id", "key_for_message", "buttons_put", "buttons_get",
           "prompt_put", "prompt_get", "pref_get", "pref_set", "draft_get", "draft_put",
           "answer_put", "answer_get", "answers", "live_contexts", "prompt_latest", "prompts_open",
           "prompt_answered", "skip"]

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
        # Alerts first, then by race -- R5's result before R6's call when both
        # fall due in the same minute -- and the night's summary last.
        " ORDER BY created_at, kind = 'night', coalesce(race_no, 0), key",
        (now or _now(), MAX_ATTEMPTS))]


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


def expire_keys(conn: Connection, keys: list[str]) -> int:
    """Close these messages unsent: a race call whose pool has shut is no use."""
    if not keys:
        return 0
    marks = ",".join("?" * len(keys))
    return conn.execute(
        f"UPDATE notify_outbox SET status = 'expired' WHERE key IN ({marks})"
        " AND status IN ('due', 'failed')", keys).rowcount


def sent_id(conn: Connection, key: str) -> tuple[str, str] | None:
    """(channel, message id) of a sent message, or None if it never went."""
    row = conn.execute("SELECT channel, channel_message_id FROM notify_outbox"
                       " WHERE key = ? AND status = 'sent'", (key,)).fetchone()
    return (row[0], row[1]) if row and row[1] else None


# ── messages that can still change ───────────────────────────────────────────
def live_put(conn: Connection, key: str, kind: str, race_date: str | None,
             race_no: int | None, context: dict[str, Any], text: str) -> None:
    """Register a queued message as live, with what it was built from. A second
    call for the same key changes nothing: the first build is the record."""
    conn.execute(
        "INSERT INTO notify_live (key, kind, race_date, race_no, context_json, text)"
        " VALUES (?,?,?,?,?,?) ON CONFLICT (key) DO NOTHING",
        (key, kind, race_date, race_no, json.dumps(context, separators=(",", ":")), text))


def live_open(conn: Connection, race_date: str) -> list[dict[str, Any]]:
    """Live messages of one meeting that may still change, with how they were sent."""
    rows = conn.execute(
        "SELECT l.*, o.status, o.channel, o.channel_message_id, o.sent_at"
        " FROM notify_live l JOIN notify_outbox o ON o.key = l.key"
        " WHERE l.race_date = ? AND l.closed = 0 ORDER BY l.race_no, l.key",
        (race_date,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["context"] = json.loads(d.pop("context_json"))
        out.append(d)
    return out


def live_edited(conn: Connection, key: str, text: str, *, at: str | None = None,
                context: dict[str, Any] | None = None) -> None:
    sets, args = ["text = ?", "edits = edits + 1", "edited_at = ?", "error = NULL"], [text, at or _now()]
    if context is not None:
        sets.append("context_json = ?")
        args.append(json.dumps(context, separators=(",", ":")))
    conn.execute(f"UPDATE notify_live SET {', '.join(sets)} WHERE key = ?", (*args, key))


def live_context(conn: Connection, key: str, context: dict[str, Any]) -> None:
    """Replace what a live message is built from (a changed field) without
    counting an edit: the edit is counted when the new text is sent."""
    conn.execute("UPDATE notify_live SET context_json = ? WHERE key = ?",
                 (json.dumps(context, separators=(",", ":")), key))


def live_error(conn: Connection, key: str, error: str) -> None:
    conn.execute("UPDATE notify_live SET error = ? WHERE key = ?", (error[:500], key))


def live_close(conn: Connection, key: str) -> None:
    conn.execute("UPDATE notify_live SET closed = 1 WHERE key = ?", (key,))


def key_for_message(conn: Connection, message_id: str) -> str | None:
    """The outbox key of the message Telegram knows by this id."""
    row = conn.execute("SELECT key FROM notify_outbox WHERE channel_message_id = ?"
                       " AND status = 'sent' ORDER BY sent_at DESC LIMIT 1",
                       (str(message_id),)).fetchone()
    return row[0] if row else None


# ── buttons, questions, settings ─────────────────────────────────────────────
def buttons_put(conn: Connection, key: str, buttons: list[list[dict[str, str]]]) -> None:
    conn.execute("INSERT INTO notify_buttons (key, buttons_json) VALUES (?, ?)"
                 " ON CONFLICT (key) DO UPDATE SET buttons_json = excluded.buttons_json",
                 (key, json.dumps(buttons, separators=(",", ":"), ensure_ascii=False)))


def buttons_get(conn: Connection, key: str) -> list[list[dict[str, str]]] | None:
    row = conn.execute("SELECT buttons_json FROM notify_buttons WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def prompt_put(conn: Connection, message_id: str, kind: str, race_date: str, race_no: int,
               horse_no: int | None, payload: dict[str, Any], *, at: str | None = None) -> None:
    conn.execute("INSERT INTO notify_prompts (message_id, kind, race_date, race_no, horse_no,"
                 " payload_json, created_at) VALUES (?,?,?,?,?,?,?)"
                 " ON CONFLICT (message_id) DO NOTHING",
                 (str(message_id), kind, race_date, race_no, horse_no,
                  json.dumps(payload, separators=(",", ":")), at or _now()))


def prompt_get(conn: Connection, message_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM notify_prompts WHERE message_id = ?",
                       (str(message_id),)).fetchone()
    if row is None:
        return None
    d = dict(row)
    d["payload"] = json.loads(d.pop("payload_json"))
    return d


def pref_get(conn: Connection, name: str) -> str | None:
    row = conn.execute("SELECT value FROM notify_prefs WHERE name = ?", (name,)).fetchone()
    return row[0] if row else None


def pref_set(conn: Connection, name: str, value: str | None, *, at: str | None = None) -> None:
    conn.execute("INSERT INTO notify_prefs (name, value, updated_at) VALUES (?,?,?)"
                 " ON CONFLICT (name) DO UPDATE SET value = excluded.value,"
                 " updated_at = excluded.updated_at", (name, value, at or _now()))


# ── a claim made tap by tap, and every race answered ─────────────────────────
def draft_get(conn: Connection, race_date: str, race_no: int, horse_no: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM notify_claim_draft WHERE race_date = ? AND race_no = ?"
                       " AND horse_no = ?", (race_date, race_no, horse_no)).fetchone()
    if row is None:
        return {"race_date": race_date, "race_no": race_no, "horse_no": horse_no,
                "confidence": None, "picked_by": None, "reasons": [], "partners": None,
                "reason": None}
    d = dict(row)
    d["reasons"] = json.loads(d.pop("reasons_json"))
    partners = d.pop("partners_json")
    d["partners"] = json.loads(partners) if partners else None
    return d


def draft_put(conn: Connection, draft: dict[str, Any], *, at: str | None = None) -> None:
    conn.execute(
        "INSERT INTO notify_claim_draft (race_date, race_no, horse_no, confidence, picked_by,"
        " reasons_json, partners_json, reason, updated_at) VALUES (?,?,?,?,?,?,?,?,?)"
        " ON CONFLICT (race_date, race_no, horse_no) DO UPDATE SET"
        " confidence = excluded.confidence, picked_by = excluded.picked_by,"
        " reasons_json = excluded.reasons_json, partners_json = excluded.partners_json,"
        " reason = excluded.reason, updated_at = excluded.updated_at",
        (draft["race_date"], draft["race_no"], draft["horse_no"], draft.get("confidence"),
         draft.get("picked_by"), json.dumps(sorted(draft.get("reasons") or [])),
         json.dumps(draft["partners"]) if draft.get("partners") else None,
         draft.get("reason"), at or _now()))


def answer_put(conn: Connection, race_date: str, race_no: int, answer: str,
               horse_no: int | None, *, at: str | None = None) -> None:
    if answer not in ("banker", "pass"):
        raise ValueError(f"an answer is banker or pass, not {answer!r}")
    conn.execute(
        "INSERT INTO notify_race_answer (race_date, race_no, answer, horse_no, answered_at)"
        " VALUES (?,?,?,?,?) ON CONFLICT (race_date, race_no) DO UPDATE SET"
        " answer = excluded.answer, horse_no = excluded.horse_no,"
        " answered_at = excluded.answered_at",
        (race_date, race_no, answer, horse_no, at or _now()))


def answer_get(conn: Connection, race_date: str, race_no: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM notify_race_answer WHERE race_date = ? AND race_no = ?",
                       (race_date, race_no)).fetchone()
    return dict(row) if row else None


def answers(conn: Connection, race_date: str) -> dict[int, dict[str, Any]]:
    return {r["race_no"]: dict(r) for r in conn.execute(
        "SELECT * FROM notify_race_answer WHERE race_date = ?", (race_date,))}


def live_contexts(conn: Connection, keys: list[str]) -> dict[str, dict[str, Any]]:
    """What these messages were built from, closed or not: the eve briefing's
    fields, which the race morning compares with."""
    if not keys:
        return {}
    marks = ",".join("?" * len(keys))
    return {r[0]: json.loads(r[1]) for r in conn.execute(
        f"SELECT key, context_json FROM notify_live WHERE key IN ({marks})", keys)}


def prompt_latest(conn: Connection, *, since: str) -> dict[str, Any] | None:
    """The newest question still unanswered, asked since `since` (UTC ISO)."""
    row = conn.execute("SELECT message_id FROM notify_prompts WHERE answered_at IS NULL"
                       " AND created_at >= ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                       (since,)).fetchone()
    return prompt_get(conn, row[0]) if row else None


def prompts_open(conn: Connection, *, since: str) -> list[dict[str, Any]]:
    """Every question still unanswered, asked since `since` (UTC ISO), oldest first."""
    return [dict(r) for r in conn.execute(
        "SELECT message_id, kind, created_at FROM notify_prompts WHERE answered_at IS NULL"
        " AND created_at >= ? ORDER BY created_at, rowid", (since,))]


def prompt_answered(conn: Connection, message_id: str, *, at: str | None = None) -> None:
    conn.execute("UPDATE notify_prompts SET answered_at = coalesce(answered_at, ?)"
                 " WHERE message_id = ?", (at or _now(), str(message_id)))


def skip(conn: Connection, due: dict[str, Any], *, at: str | None = None) -> None:
    """A message that was due with nothing in it (no asleep horses this Monday):
    remembered as 'skipped', so the minute does not build it again."""
    conn.execute(
        "INSERT INTO notify_outbox (key, kind, race_date, race_no, ping, text, created_at,"
        " expires_at, status) VALUES (?,?,?,?,0,'',?,?,'skipped') ON CONFLICT (key) DO NOTHING",
        (due["key"], due["kind"], due.get("race_date"), due.get("race_no"), at or _now(),
         due["expires_at"]))
