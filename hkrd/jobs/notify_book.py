"""The blackbook from the phone: booking a horse, noting a run, keeping the book tidy.

Asked for on 8 Dec 2026: "add horses to keep track of ... via Telegram right
after the race concludes", then /book, /note, adopting the automatic book's
picks and a weekly sweep of the horses gone asleep.

    📓 Book a horse  (under a result, or /book NAME)
                     -> "why book it?" one line by reply (the thesis)
                     -> what you saw, tapped: the blackbook's own tags, the
                        stewards' report ticking what it names -> Book it
                     = jobs/write_book.promote_to_blackbook, the Blackbook page's
                       own write, sourced to the run (or, for a horse that has
                       only trialled, to its trial)
    ✎ Note a run     -> the note by reply = jobs/write_notes.save_note
    ✓ Adopt / ✗ Drop an automatic pick -> write_book.adopt / set_status retired
    💤 Retire / ↺ Keep an asleep horse -> set_status retired / write_book.renew

A horse already in the book is not booked twice: its line is kept as a run note
on the run instead. A note is a record of one run and an entry a judgement
(design brief 06), and the two stay apart here as they do on the pages.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from hkrd.derive import circumstances
from hkrd.jobs import write_book, write_notes
from hkrd.jobs.notify_common import compact, date_of, e, picked, stamp, toggle
from hkrd.notify import telegram
from hkrd.notify.links import play, race_replay, trial_replay
from hkrd.store import notify as outbox
from hkrd.store.connect import Connection, transaction

__all__ = ["tap", "reply", "ask_book", "ask_run_note", "BOOK_TAGS", "ENTRY_TAPS"]

# The tags the book is written with most, as the phone shows them.
BOOK_TAGS: tuple[tuple[str, str], ...] = (
    ("traffic", "Held up"), ("bad_draw", "Bad draw"), ("bad_run", "Wide / bad run"),
    ("slow_start", "Slow away"), ("jockey_error", "The ride"),
    ("pace_not_suited", "Pace against"), ("strong_finish", "Strong finish"),
    ("final_sectional", "Fast last 400"), ("improvement", "Improver"),
    ("exceptional_performer", "Standout"))
KEYS = [k for k, _ in BOOK_TAGS]
# What the stewards' report and the comments on running can name, as book tags.
FROM_RECORD = {"traffic": "traffic", "start": "slow_start", "wide": "bad_run",
               "ride": "jockey_error", "pace": "pace_not_suited"}
# Taps on an entry rather than a run: ad|bb_0405, dr|..., rt|..., kp|...
ENTRY_TAPS = ("ad", "dr", "rt", "kp")


def _field(conn: Connection, date: str, race_no: int) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(
        "SELECT horse_no, horse_name, place FROM runners WHERE race_date = ? AND race_no = ?"
        " AND coalesce(place_code, '') NOT LIKE 'W%' ORDER BY coalesce(place, 99), horse_no",
        (date, race_no))]


def _picker(kind: str, d: str, race_no: int, field: list[dict[str, Any]]) -> list[list[dict[str, str]]]:
    taps = [{"text": (f"{r['place']}. " if r["place"] else "") + f"#{r['horse_no']} "
             + r["horse_name"][:14], "callback_data": f"{kind}|{d}|{race_no}|{r['horse_no']}"}
            for r in field]
    return [taps[i:i + 2] for i in range(0, len(taps), 2)]


def _horse(conn: Connection, date: str, race_no: int, horse_no: int) -> str | None:
    row = conn.execute("SELECT horse_name FROM runners WHERE race_date = ? AND race_no = ?"
                       " AND horse_no = ?", (date, race_no, horse_no)).fetchone()
    return row[0] if row else None


def _booked(conn: Connection, name: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT id, added_date FROM blackbook WHERE horse_name = ?"
                       " AND status = 'active' ORDER BY added_date DESC LIMIT 1", (name,)).fetchone()
    return dict(row) if row else None


def _from_record(conn: Connection, date: str, race_no: int, horse_no: int) -> int:
    texts = {r["source"]: r["comment_text"] for r in conn.execute(
        "SELECT source, comment_text FROM runner_comments WHERE race_date = ? AND race_no = ?"
        " AND horse_no = ? AND source IN ('incident', 'corunning')", (date, race_no, horse_no))}
    found = {FROM_RECORD[c["key"]] for c in circumstances.read(texts.get("incident"),
                                                              texts.get("corunning"))
             if c["key"] in FROM_RECORD}
    return sum(1 << i for i, k in enumerate(KEYS) if k in found)


def _tag_buttons(d: str, race_no: int, horse_no: int, mask: int) -> list[list[dict[str, str]]]:
    taps = [{"text": ("✓ " if mask & (1 << i) else "") + label,
             "callback_data": f"bt|{d}|{race_no}|{horse_no}|{mask}|{i}"}
            for i, (_, label) in enumerate(BOOK_TAGS)]
    rows = [taps[i:i + 2] for i in range(0, len(taps), 2)]
    rows.append([{"text": "📓 Book it", "callback_data": f"bt|{d}|{race_no}|{horse_no}|{mask}|d"}])
    return rows


def _ask(conn: Connection, kind: str, text: str, date: str, race_no: int, horse_no: int,
         payload: dict[str, Any], reply_to: Any, now: dt.datetime) -> None:
    asked = telegram.send(text, ping=False, reply_to=reply_to, force_reply=True)
    with transaction(conn):
        outbox.prompt_put(conn, asked, kind, date, race_no, horse_no, payload, at=stamp(now))


def ask_run_note(conn: Connection, date: str, race_no: int, horse_no: int, name: str,
                 reply_to: Any, now: dt.datetime) -> None:
    video = play(race_replay(date, race_no), "▶ watch it")
    _ask(conn, "run_note", f"✎ {e(name)}, {date} R{race_no}:"
                           f"{video + ', then' if video else ''} reply with your note on the run.",
         date, race_no, horse_no, {"horse_name": name}, reply_to, now)


def ask_book(conn: Connection, date: str, race_no: int, horse_no: int, name: str,
             reply_to: Any, now: dt.datetime, *, trial: bool = False) -> str:
    """Start booking `name` from a run (date, race, number) or, for a horse that
    has only trialled, from a trial (date, batch, 0)."""
    entry = _booked(conn, name)
    if entry and not trial:
        _ask(conn, "run_note", f"{e(name)} is already in your book (since {entry['added_date']}). "
                               f"Reply with a line and it is kept as a run note on its "
                               f"{date} R{race_no} run.", date, race_no, horse_no,
             {"horse_name": name}, reply_to, now)
        return "already booked: run note asked"
    if entry:
        telegram.send(f"{e(name)} is already in your book (since {entry['added_date']}).",
                      ping=False, reply_to=reply_to)
        return "already booked"
    where = f"its trial {date} batch {race_no}" if trial else f"{date} R{race_no}"
    if trial:
        venue = conn.execute("SELECT venue FROM trials WHERE trial_date = ? AND trial_no = ?"
                             " AND horse_name = ?", (date, race_no, name)).fetchone()
        video = play(trial_replay(date, race_no, venue["venue"] if venue else None))
    else:
        video = play(race_replay(date, race_no))
    _ask(conn, "book_line", f"📓 {e(name)} (from {where}{video}): why book it? Reply with one line.",
         date, race_no, horse_no, {"horse_name": name, "trial": trial}, reply_to, now)
    return "book asked"


def _entry_tap(conn: Connection, data: list[str], cq: dict[str, Any], db: Path | None,
               now: dt.datetime) -> str:
    kind, entry_id = data[0], data[1]
    mid = (cq.get("message") or {}).get("message_id")
    row = conn.execute("SELECT horse_name, status FROM blackbook WHERE id = ?", (entry_id,)).fetchone()
    if row is None:
        telegram.answer(cq["id"], "That entry is not in the book.")
        return "no entry"
    name = row["horse_name"]
    if kind == "ad":
        write_book.adopt(entry_id, db=db)
        said = f"Adopted {name}: it is yours now"
    elif kind == "kp":
        write_book.renew(entry_id, today=now.astimezone(dt.timezone(dt.timedelta(hours=8)))
                         .date().isoformat(), db=db)
        said = f"Kept {name}: its count starts again"
    else:
        why = "dropped from the phone" if kind == "dr" else "retired from the phone: asleep"
        write_book.set_status(entry_id, "retired", reason=why, db=db)
        said = f"{'Dropped' if kind == 'dr' else 'Retired'} {name}"
    key = outbox.key_for_message(conn, telegram.ref_of(cq["message"]))
    if key:
        left = [r for r in (outbox.buttons_get(conn, key) or [])
                if not any(b["callback_data"].endswith(f"|{entry_id}") for b in r)]
        with transaction(conn):
            outbox.buttons_put(conn, key, left)
        telegram.edit_buttons(mid, left or None)
    telegram.answer(cq["id"], said)
    return f"{kind} {entry_id}"


def tap(conn: Connection, data: list[str], cq: dict[str, Any], db: Path | None,
        now: dt.datetime) -> str:
    if data[0] in ENTRY_TAPS:
        return _entry_tap(conn, data, cq, db, now)
    kind, d, race_no = data[0], data[1], int(data[2])
    date, mid = date_of(d), (cq.get("message") or {}).get("message_id")
    if kind in ("bk", "nk"):
        field = _field(conn, date, race_no)
        what = "book" if kind == "bk" else "note"
        telegram.send(f"R{race_no}: which horse to {what}?", ping=False, reply_to=mid,
                      buttons=_picker("bb" if kind == "bk" else "nr", d, race_no, field))
        telegram.answer(cq["id"])
        return f"{what} picker"
    horse = int(data[3])
    draft = json.loads(outbox.pref_get(conn, f"book:{date}:{race_no}:{horse}") or "{}")
    name = draft.get("name") or _horse(conn, date, race_no, horse)
    if name is None:
        telegram.answer(cq["id"], f"#{horse} did not run in R{race_no}.")
        return "not in race"
    if kind == "nr":
        ask_run_note(conn, date, race_no, horse, name, mid, now)
        telegram.answer(cq["id"])
        return "run note asked"
    if kind == "bb":
        did = ask_book(conn, date, race_no, horse, name, mid, now)
        telegram.answer(cq["id"])
        return did
    if kind == "bt":
        mask = int(data[4])
        if data[5] != "d":
            telegram.edit_buttons(mid, _tag_buttons(d, race_no, horse, toggle(mask, int(data[5]))))
            telegram.answer(cq["id"])
            return "tag toggled"
        if _booked(conn, name):
            telegram.answer(cq["id"], f"{name} is already in your book.")
            return "already booked"
        tags, line = picked(mask, KEYS), draft.get("line")
        source = ({"source_date": date, "source_trial_no": race_no} if draft.get("trial")
                  else {"source_date": date, "source_race_no": race_no})
        where = f"trial {date}" if draft.get("trial") else f"R{race_no}"
        entry = write_book.promote_to_blackbook(
            name, reasoning=line or f"Booked from {date} {where}.", tags=tags, db=db, **source)
        labels = ", ".join(lbl for k, lbl in BOOK_TAGS if k in tags) or "no tags"
        telegram.edit(mid, f"📓 ✓ Booked {e(name)} from {where} ({e(labels)})"
                           + (f"\n“{e(line)}”" if line else ""))
        telegram.answer(cq["id"], f"Booked {name}")
        return f"booked {entry.get('id', '')}".strip()
    telegram.answer(cq["id"], "That button is from an older version.")
    return "unknown tap"


def reply(conn: Connection, msg: dict[str, Any], prompt: dict[str, Any], db: Path | None,
          now: dt.datetime) -> str | None:
    if prompt["kind"] not in ("book_line", "run_note"):
        return None
    text = (msg.get("text") or "").strip()
    if not text:
        telegram.send("An empty line is not saved.", ping=False, reply_to=msg["message_id"])
        return "empty note"
    date, race_no, horse = prompt["race_date"], prompt["race_no"], prompt["horse_no"] or 0
    name = prompt["payload"]["horse_name"]
    if prompt["kind"] == "run_note":
        write_notes.save_note(name, date, race_no, text, db=db)
        telegram.send(f"✓ Run note saved for {e(name)}.", ping=False, reply_to=msg["message_id"])
        return "run note"
    trial = bool(prompt["payload"].get("trial"))
    with transaction(conn):
        outbox.pref_set(conn, f"book:{date}:{race_no}:{horse}",
                        json.dumps({"line": text, "name": name, "trial": trial}), at=stamp(now))
    mask = 0 if trial else _from_record(conn, date, race_no, horse)
    telegram.send(f"📓 {e(name)}: what did you see? "
                  + ("The stewards named the ticked ones. " if mask else "")
                  + "Tap, then Book it.", ping=False, reply_to=msg["message_id"],
                  buttons=_tag_buttons(compact(date), race_no, horse, mask))
    return "book line"
