"""Booking a horse and noting a run from a result, and replies that find their question.

Under test, each because the easy version is wrong:

  * a note sent as a reply to the wrong message, or with no reply at all, goes
    to the latest question still open (8 Dec: the first trial note from the
    phone replied to the trials list and went nowhere);
  * a question is answered once: the next stray text is not filed under it;
  * a question older than twenty minutes is not guessed at;
  * 📓 lists the field in finishing order, asks for the thesis, then the tags
    with the stewards' findings already ticked, and books through the
    Blackbook page's own write, sourced to the race;
  * a horse already in the book is not booked twice: the line is a run note;
  * every result carries 📓 and ✎;
  * an old database gains the answered column on the way in.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest

from hkrd.jobs import notify_inbound as inbound, write_book, write_notes
from hkrd.notify import compose_race, telegram
from hkrd.query import race_calls
from hkrd.store import notify as outbox
from hkrd.store.connect import get_conn, init_db

HK = race_calls.HK
DAY = "2026-12-09"
OWNER = "876"


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "book.db"
    monkeypatch.setenv("HKRD_DB", str(path))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", OWNER)
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "s")
    monkeypatch.chdir(tmp_path)
    conn = get_conn(path)
    init_db(conn)
    conn.execute("INSERT INTO races (race_date, race_no, venue, distance, off_time)"
                 " VALUES (?, 6, 'HV', 1200, '21:10')", (DAY,))
    for h, place in ((1, 3), (4, 1), (7, 2), (9, None)):
        conn.execute("INSERT INTO runners (race_date, race_no, horse_no, horse_name, place)"
                     " VALUES (?, 6, ?, ?, ?)", (DAY, h, f"HORSE {h}", place))
    yield conn
    conn.close()


@pytest.fixture()
def tg(monkeypatch):
    log = {"send": [], "edit": [], "buttons": [], "answer": []}

    def send(text, *, ping=True, buttons=None, reply_to=None, force_reply=False):
        log["send"].append({"text": text, "buttons": buttons, "force_reply": force_reply})
        return str(200 + len(log["send"]))

    monkeypatch.setattr(telegram, "send", send)
    monkeypatch.setattr(telegram, "edit", lambda mid, text, buttons=None: log["edit"].append(text))
    monkeypatch.setattr(telegram, "edit_buttons", lambda mid, b: log["buttons"].append(b))
    monkeypatch.setattr(telegram, "answer", lambda cid, text="": log["answer"].append(text))
    return log


@pytest.fixture()
def writes(monkeypatch):
    got = {"book": [], "note": [], "trial": []}
    monkeypatch.setattr(write_book, "promote_to_blackbook",
                        lambda name, **k: got["book"].append({"name": name, **k}) or {"id": "bb_9"})
    monkeypatch.setattr(write_notes, "save_note",
                        lambda name, d, n, note, db=None: got["note"].append((name, d, n, note)))
    monkeypatch.setattr(write_notes, "save_trial_note",
                        lambda name, d, n, note, db=None, **k: got["trial"].append((name, note)))
    return got


def at(hhmm: str) -> dt.datetime:
    hh, mm = (int(x) for x in hhmm.split(":"))
    return dt.datetime.combine(dt.date.fromisoformat(DAY), dt.time(hh, mm), tzinfo=HK)


def tap(data: str, mid: int = 50) -> dict:
    return {"callback_query": {"id": "cb", "data": data, "from": {"id": int(OWNER)},
                               "message": {"message_id": mid, "chat": {"id": int(OWNER)}}}}


def say(text: str, reply_to: str | None = None) -> dict:
    msg = {"message_id": 900, "chat": {"id": int(OWNER)}, "from": {"id": int(OWNER)}, "text": text}
    if reply_to:
        msg["reply_to_message"] = {"message_id": int(reply_to)}
    return {"message": msg}


def stamp(when: dt.datetime) -> str:
    return when.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat()


# ── replies that find their question ─────────────────────────────────────────
def test_a_reply_to_the_wrong_message_finds_the_open_question(db, tg, writes):
    db.execute("INSERT INTO trials (trial_date, venue, trial_no, horse_name) VALUES ('2026-12-07', 'ST', 1, 'JIN SHENG')")
    outbox.prompt_put(db, "60", "trial_note", "2026-12-07", 1, None,
                      {"horse_name": "JIN SHENG"}, at=stamp(at("17:36")))
    # Replied to the trials list (message 41), not to the question (60).
    inbound.handle(say("Went forward, led alone outside", reply_to="41"), now=at("17:38"))
    assert writes["trial"] == [("JIN SHENG", "Went forward, led alone outside")]
    # Answered: the next stray text is not filed under it.
    inbound.handle(say("and another thing"), now=at("17:39"))
    assert writes["trial"] == [("JIN SHENG", "Went forward, led alone outside")]
    assert "couldn't tell what that was for" in tg["send"][-1]["text"]


def test_plain_text_with_no_reply_finds_it_too(db, tg, writes):
    outbox.prompt_put(db, "61", "run_note", DAY, 6, 4, {"horse_name": "HORSE 4"},
                      at=stamp(at("21:20")))
    inbound.handle(say("Raced wide throughout"), now=at("21:25"))
    assert writes["note"] == [("HORSE 4", DAY, 6, "Raced wide throughout")]


def test_an_old_question_is_not_guessed_at(db, tg, writes):
    outbox.prompt_put(db, "62", "run_note", DAY, 6, 4, {"horse_name": "HORSE 4"},
                      at=stamp(at("20:00")))
    inbound.handle(say("Raced wide throughout"), now=at("20:30"))
    assert writes["note"] == [] and "couldn't tell" in tg["send"][-1]["text"]


# ── 📓 and ✎ from a result ───────────────────────────────────────────────────
def test_every_result_offers_book_and_note():
    rows = compose_race.result_buttons({"race_date": DAY, "race_no": 6, "claims": []})
    assert [b["callback_data"] for b in rows[-1]] == ["bk|20261209|6", "nk|20261209|6"]


def test_book_a_horse_from_the_result(db, tg, writes):
    db.execute("INSERT INTO runner_comments (race_date, race_no, horse_no, comment_text, source)"
               " VALUES (?, 6, 7, 'Over the concluding stages was held up for clear running.',"
               " 'incident')", (DAY,))
    inbound.handle(tap("bk|20261209|6"), now=at("21:20"))
    picker = [b["text"] for row in tg["send"][-1]["buttons"] for b in row]
    assert picker == ["1. #4 HORSE 4", "2. #7 HORSE 7", "3. #1 HORSE 1", "#9 HORSE 9"]
    inbound.handle(tap("bb|20261209|6|7"), now=at("21:20"))
    ask = tg["send"][-1]
    assert not ask["force_reply"] and "why book it" in ask["text"]
    inbound.handle(say("Held up, flew late; next time in clear running",
                       reply_to=str(200 + len(tg["send"]))), now=at("21:21"))
    tags = tg["send"][-1]
    ticked = [b["text"] for row in tags["buttons"] for b in row if b["text"].startswith("✓")]
    assert ticked == ["✓ Held up"] and "stewards named" in tags["text"]
    done = [b["callback_data"] for row in tags["buttons"] for b in row if "Book it" in b["text"]][0]
    inbound.handle(tap(done.replace("|1|d", "|65|d")), now=at("21:22"))   # + Strong finish
    (entry,) = writes["book"]
    assert entry["name"] == "HORSE 7" and entry["source_date"] == DAY
    assert entry["source_race_no"] == 6 and entry["reasoning"].startswith("Held up, flew late")
    assert sorted(entry["tags"]) == ["strong_finish", "traffic"]
    assert "Booked HORSE 7" in tg["edit"][-1]


def test_a_horse_already_booked_gets_a_run_note_instead(db, tg, writes):
    db.execute("INSERT INTO blackbook (id, horse_name, added_date, status) VALUES"
               " ('bb_1', 'HORSE 4', '2026-11-01', 'active')")
    inbound.handle(tap("bb|20261209|6|4"), now=at("21:20"))
    assert "already in your book" in tg["send"][-1]["text"]
    inbound.handle(say("Won with a lot in hand"), now=at("21:21"))
    assert writes["note"] == [("HORSE 4", DAY, 6, "Won with a lot in hand")] and writes["book"] == []


def test_note_a_run(db, tg, writes):
    inbound.handle(tap("nk|20261209|6"), now=at("21:20"))
    inbound.handle(tap("nr|20261209|6|1"), now=at("21:20"))
    inbound.handle(say("Never travelled", reply_to=str(200 + len(tg["send"]))), now=at("21:21"))
    assert writes["note"] == [("HORSE 1", DAY, 6, "Never travelled")]


# ── the column ───────────────────────────────────────────────────────────────
def test_an_old_prompts_table_gains_the_answered_column(tmp_path):
    path = tmp_path / "old.db"
    raw = sqlite3.connect(path)
    raw.execute("CREATE TABLE notify_prompts (message_id TEXT PRIMARY KEY, kind TEXT NOT NULL,"
                " race_date TEXT NOT NULL, race_no INTEGER NOT NULL, horse_no INTEGER,"
                " payload_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL)")
    raw.commit()
    raw.close()
    conn = get_conn(path)
    init_db(conn)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(notify_prompts)")}
    conn.close()
    assert "answered_at" in cols
