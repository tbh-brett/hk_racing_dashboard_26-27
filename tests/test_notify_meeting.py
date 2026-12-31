"""The race messenger, phase 3: the days around a meeting.

Under test, each because the easy version is wrong:

  * the card is announced once, in the day's hours, and not after the eve
    briefing has taken over;
  * the eve briefing comes the night before at 21:00, an overview that buzzes
    and each race after it, silently, each keeping the field it showed;
  * race morning compares with THAT field, and buzzes only if something changed;
  * a trial day is reported only if a book horse trialled on it or a horse
    not in the book trialled STANDOUT; comments on running only once they are
    HKJC's words and not its placeholder;
  * a ✎ tap asks for the note and the reply is written through the Trials
    page's own write;
  * no message can be refused for its length.
"""
from __future__ import annotations

import datetime as dt
import types

import pytest

from hkrd.jobs import notify as job, notify_inbound as inbound, write_notes
from hkrd.notify import compose_brief, fit, telegram, transport
from hkrd.query import meeting_calls, meeting_facts
from hkrd.store import notify as outbox
from hkrd.store.connect import get_conn, init_db

HK = meeting_calls.HK
DAY = "2026-12-09"


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "meet.db"
    monkeypatch.setenv("HKRD_DB", str(path))
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "NTFY_TOPIC", "TELEGRAM_WEBHOOK_SECRET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    conn = get_conn(path)
    init_db(conn)
    for no, off in ((1, "18:30"), (2, "19:00")):
        conn.execute("INSERT INTO races (race_date, race_no, venue, distance, off_time)"
                     " VALUES (?, ?, 'HV', 1200, ?)", (DAY, no, off))
        for h, rider in ((1, "Z Purton"), (2, "H Bowman")):
            conn.execute("INSERT INTO runners (race_date, race_no, horse_no, horse_name, jockey)"
                         " VALUES (?, ?, ?, ?, ?)", (DAY, no, h, f"HORSE {no}{h}", rider))
    yield conn
    conn.close()


def at(day: str, hhmm: str) -> dt.datetime:
    hh, mm = (int(x) for x in hhmm.split(":"))
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(hh, mm), tzinfo=HK)


def kinds(found) -> list[str]:
    return sorted({c["kind"] for c in found})


def book(conn, name: str) -> None:
    conn.execute("INSERT INTO blackbook (id, horse_name, added_date, status) VALUES (?, ?,"
                 " '2026-11-01', 'active')", (f"bb_{name}", name))


# ── when ─────────────────────────────────────────────────────────────────────
def test_the_card_is_announced_in_the_day_and_not_after_the_eve(db):
    assert "card_out" not in kinds(meeting_calls.due(db, now=at("2026-12-07", "07:30")))
    assert "card_out" in kinds(meeting_calls.due(db, now=at("2026-12-07", "08:00")))
    assert "card_out" not in kinds(meeting_calls.due(db, now=at("2026-12-07", "22:30")))
    assert "card_out" not in kinds(meeting_calls.due(db, now=at("2026-12-08", "21:30")))


def test_the_eve_is_the_night_before_at_nine(db):
    assert "eve" not in kinds(meeting_calls.due(db, now=at("2026-12-08", "20:59")))
    found = meeting_calls.due(db, now=at("2026-12-08", "21:00"))
    eve = [c for c in found if c["kind"] in ("eve", "eve_race")]
    assert [c["key"] for c in eve] == [f"eve:{DAY}", f"eve:{DAY}:R1", f"eve:{DAY}:R2"]
    assert [c["ping"] for c in eve] == [True, False, False]


def test_race_morning_is_four_hours_before_race_one(db):
    assert "morning" not in kinds(meeting_calls.due(db, now=at(DAY, "14:29")))
    assert "morning" in kinds(meeting_calls.due(db, now=at(DAY, "14:30")))


def test_a_trial_day_counts_only_with_a_book_horse_in_it(db):
    db.execute("INSERT INTO trials (trial_date, venue, trial_no, horse_name) VALUES ('2026-12-08', 'ST', 3, 'NOBODY')")
    assert "trials_book" not in kinds(meeting_calls.due(db, now=at("2026-12-08", "13:00")))
    book(db, "GEORGIAN SIGMA")
    db.execute("INSERT INTO trials (trial_date, venue, trial_no, horse_name) VALUES"
               " ('2026-12-08', 'ST', 4, 'GEORGIAN SIGMA')")
    found = [c for c in meeting_calls.due(db, now=at("2026-12-08", "13:00"))
             if c["kind"] == "trials_book"]
    assert [c["key"] for c in found] == ["trials_book:2026-12-08"]


def test_comments_count_once_they_are_words_not_the_placeholder(db):
    book(db, "HORSE 11")
    db.execute("INSERT INTO runner_comments (race_date, race_no, horse_no, comment_text, source)"
               " VALUES (?, 1, 1, 'No Comments on Running for this race.', 'corunning')", (DAY,))
    assert "comments_in" not in kinds(meeting_calls.due(db, now=at("2026-12-13", "08:00")))
    db.execute("UPDATE runner_comments SET comment_text = 'Slow away, closed off well.'")
    assert "comments_in" in kinds(meeting_calls.due(db, now=at("2026-12-13", "08:00")))


# ── the job ──────────────────────────────────────────────────────────────────
@pytest.fixture()
def phone(monkeypatch):
    log = {"send": []}
    tg = types.ModuleType("hkrd.notify.telegram")
    tg.send = lambda text, *, ping=True, buttons=None: log["send"].append(
        {"text": text, "ping": ping, "buttons": buttons}) or str(len(log["send"]))
    tg.edit = lambda *a, **k: None
    monkeypatch.setattr(transport, "active", lambda: tg)
    monkeypatch.setattr(job.alerts_q, "current", lambda conn, *, now: [])
    return log


@pytest.fixture()
def facts(monkeypatch, db):
    def eve_race(conn, date, race_no):
        return {"race_date": date, "race_no": race_no, "venue": "HV", "distance": 1200,
                "race_class": "4", "surface": "Turf", "off_time": "18:30", "field_size": 2,
                "runners": [], "pairs": [], "money": {}, "band": None, "watch": [],
                "reasons": ["#2 has a clear chance to lead"],
                "context": {"field": meeting_facts.race_facts.field(conn, date, race_no)}}
    monkeypatch.setattr(meeting_facts, "eve_race", eve_race)
    monkeypatch.setattr(meeting_facts, "eve", lambda conn, date: {
        "race_date": date, "venue": "HV",
        "races": [{"race_no": 1, "off_time": "18:30", "distance": 1200, "race_class": "4",
                   "surface": "Turf", "reasons": 3, "booked": 1,
                   "clear_leader": {"horse_no": 2, "horse_name": "HORSE 12", "pct": 60}}]})
    monkeypatch.setattr(meeting_facts, "card_out", lambda conn, date: {
        "race_date": date, "venue": "HV", "races": [], "watch": []})


def test_the_eve_keeps_each_field_and_the_morning_compares_with_it(db, facts, phone):
    job.run(now=at("2026-12-08", "21:00"))
    texts = [m["text"] for m in phone["send"]]
    assert texts[0].startswith("🌙 <b>Tomorrow: HV") and "1 book · #2 to lead 60%" in texts[0]
    assert sum("Eve · <b>R" in t for t in texts) == 2 and "Why read it" in texts[1]
    assert [m["ping"] for m in phone["send"]] == [True, False, False]
    job.run(now=at(DAY, "14:30"))
    calm = phone["send"][-1]
    assert "No changes overnight" in calm["text"] and calm["ping"] is False
    db.execute("UPDATE runners SET jockey = 'A Badel' WHERE race_date = ? AND race_no = 2"
               " AND horse_no = 1", (DAY,))
    db.execute("DELETE FROM notify_outbox WHERE key = ?", (f"morning:{DAY}",))
    job.run(now=at(DAY, "14:31"))
    changed = phone["send"][-1]
    assert "<b>R2</b>: #1 HORSE 21: rider Z Purton → A Badel" in changed["text"] and changed["ping"]


def test_the_eve_rows_are_never_edited(db, facts, phone):
    job.run(now=at("2026-12-08", "21:00"))
    assert all(r["closed"] for r in db.execute("SELECT closed FROM notify_live"))


# ── trial notes ──────────────────────────────────────────────────────────────
def test_a_note_tap_asks_and_the_reply_is_written(db, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "876")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "s")
    sent, saved = [], []
    monkeypatch.setattr(telegram, "send", lambda text, **k: sent.append(text) or "41")
    monkeypatch.setattr(telegram, "answer", lambda *a, **k: None)
    monkeypatch.setattr(write_notes, "save_trial_note",
                        lambda horse, td, no, note, db=None, **k: saved.append((horse, td, no, note)))
    db.execute("INSERT INTO trials (trial_date, venue, trial_no, horse_name) VALUES"
               " ('2026-12-04', 'ST', 3, 'GEORGIAN SIGMA')")
    cq = {"callback_query": {"id": "c", "data": "n|20261204|3|GEORGIAN SIGMA", "from": {"id": 876},
                             "message": {"message_id": 9, "chat": {"id": 876}}}}
    inbound.handle(cq, now=at("2026-12-08", "13:00"))
    assert "GEORGIAN SIGMA, trial 4 Dec batch 3" in sent[-1]
    inbound.handle({"message": {"message_id": 10, "chat": {"id": 876}, "from": {"id": 876}, "text": "Cruised, never asked",
                                "reply_to_message": {"message_id": 41}}},
                   now=at("2026-12-08", "13:02"))
    assert saved == [("GEORGIAN SIGMA", "2026-12-04", 3, "Cruised, never asked")]


def test_note_buttons_stay_inside_telegrams_limit():
    rows = [{"trial_date": "2026-12-04", "trial_no": 3, "horse_name": "GEORGIAN SIGMA", "horse_no": 1},
            {"trial_date": "2026-12-04", "trial_no": 4, "horse_name": "X" * 70}]
    buttons = compose_brief.note_buttons(rows)
    assert [b["callback_data"] for row in buttons for b in row] == ["n|20261204|3|GEORGIAN SIGMA"]


def test_no_message_is_too_long_for_telegram():
    text = "<pre>head\n" + "a line of a table\n" * 600
    out = fit(text)
    assert len(out) <= 4096 and out.count("<pre>") == out.count("</pre>")
    assert out.endswith("the rest is on the dashboard.</i>")
    assert fit("short") == "short"


def test_a_standout_trial_by_a_horse_not_in_the_book_is_named_on_the_phone(db):
    """Since 10 Dec 2026 the automatic book no longer books a STANDOUT trial;
    the trial-day message names it instead, with a note button, and a day
    with a winner that was not STANDOUT says nothing at all."""
    from hkrd.jobs import notify_meeting
    db.execute("INSERT INTO trials (trial_date, trial_no, horse_name, place, venue, comment_text)"
               " VALUES ('2026-12-08', 2, 'BRIGHT SPARK', 1, 'ST', 'Led early; drew away to score.')")
    db.execute("INSERT INTO trials (trial_date, trial_no, horse_name, place, venue, comment_text)"
               " VALUES ('2026-12-08', 2, 'ALSO RAN', 2, 'ST', 'Raced wide.')")
    due = [c for c in meeting_calls.due(db, now=at("2026-12-08", "13:00"))
           if c["kind"] == "trials_book"]
    assert [c["key"] for c in due] == ["trials_book:2026-12-08"]
    facts = meeting_facts.trials_book(db, "2026-12-08")
    assert facts["rows"] == []
    assert [r["horse_name"] for r in facts["standout"]] == ["BRIGHT SPARK"]
    built = notify_meeting._build(db, due[0])
    assert "Standout trials" in built["text"] and "BRIGHT SPARK" in built["text"]
    assert "Standout, not in the book" not in built["text"]
    assert any("BRIGHT SPARK" in b["callback_data"] for row in built["buttons"] for b in row)
    # Booked, it is the book's line and not the watch's.
    book(db, "BRIGHT SPARK")
    again = meeting_facts.trials_book(db, "2026-12-08")
    assert again["standout"] == [] and [r["horse_name"] for r in again["rows"]] == ["BRIGHT SPARK"]


def test_a_trial_day_with_no_book_horse_and_no_standout_is_skipped(db):
    from hkrd.jobs import notify_meeting
    db.execute("INSERT INTO trials (trial_date, trial_no, horse_name, place, venue, comment_text)"
               " VALUES ('2026-12-08', 2, 'PLAIN WINNER', 1, 'ST', 'Raced wide.')")
    due = [c for c in meeting_calls.due(db, now=at("2026-12-08", "13:00"))
           if c["kind"] == "trials_book"]
    assert notify_meeting._build(db, due[0]) == {"text": None}
