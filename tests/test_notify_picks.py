"""The owner's horses on the phone: YES or NO, the evening before (31 Dec 2026).

Under test, each because the easy version is wrong:

  * one buzz at 21:00, and it is this: the eve overview goes silent beside it, and
    the list is the last message of the minute, where a thumb is;
  * it waits for the model: a card not rated yet has no list, not an empty one;
  * a YES is the page's own write: the same row, the same bets, the same rules, and
    one said again loses nothing the Desk had on it;
  * one row a horse whatever was answered, so no tap moves the next one;
  * an answer on the page, a scratching or a new rating shows as a silent edit, a
    minute with nothing new builds nothing, and a failed edit is tried again;
  * the newest copy is the list, and the one before it says so in a line;
  * two quick taps leave both answers on the phone;
  * one reminder at most, and only when nothing at all was answered;
  * it locks with race 1, as the page does, and nothing is written after;
  * twenty horses with long notes still fit in one message, every horse on it;
  * no message says what is on a bet.
"""
from __future__ import annotations

import datetime as dt
import threading
import time

import pytest

from test_day_one import (DAY, _book, _names, _run_note, _score, _shut, _take, _trial_note,
                          db)  # noqa: F401 -- `db` is the fixture

from hkrd.jobs import day_one as day_job, notify as job, notify_inbound as inbound, notify_picks
from hkrd.notify import LIMIT, compose_picks, telegram, transport, visible
from hkrd.query import day_one, meeting_calls, meeting_facts
from hkrd.store import notify as outbox, tickets

HK = meeting_calls.HK
EVE = "2026-12-31"
OWNER = "876"
D = DAY.replace("-", "")


@pytest.fixture()
def phone(db, monkeypatch, tmp_path):  # noqa: F811
    """The phone, with everything else the messenger might say kept out of the way."""
    log = {"send": [], "edit": [], "answer": [], "fail": False}
    for name, value in (("TELEGRAM_BOT_TOKEN", "t"), ("TELEGRAM_CHAT_ID", OWNER),
                        ("TELEGRAM_WEBHOOK_SECRET", "s")):
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(tmp_path)

    def send(text, *, ping=True, buttons=None, reply_to=None, to=None):
        log["send"].append({"text": text, "ping": ping, "buttons": buttons})
        return str(100 + len(log["send"]))

    def edit(mid, text, buttons=None):
        if log["fail"]:
            raise telegram.TelegramError("editMessageText: ReadTimeout")
        log["edit"].append({"id": str(mid), "text": text, "buttons": buttons})

    monkeypatch.setattr(telegram, "send", send)
    monkeypatch.setattr(telegram, "edit", edit)
    monkeypatch.setattr(telegram, "answer", lambda cid, text="": log["answer"].append(text))
    monkeypatch.setattr(transport, "active", lambda: telegram)
    monkeypatch.setattr(job.alerts_q, "current", lambda conn, *, now: [])
    monkeypatch.setattr(meeting_calls, "_cards", lambda *a, **k: [], raising=False)
    monkeypatch.setattr(meeting_facts, "eve", lambda conn, date: {
        "race_date": date, "venue": "ST", "races": []})
    monkeypatch.setattr(meeting_facts, "eve_race", lambda conn, date, race_no: {
        "race_date": date, "race_no": race_no, "context": {"field": []}})
    monkeypatch.setattr(meeting_facts, "morning", lambda conn, date, fields: {
        "race_date": date, "changes": []})
    monkeypatch.setattr(job.notify_meeting.compose_brief, "eve", lambda f: "🌙 Tomorrow")
    monkeypatch.setattr(job.notify_meeting.compose_brief, "eve_race",
                        lambda f: f"Eve R{f['race_no']}")
    monkeypatch.setattr(job.notify_meeting.compose_brief, "morning", lambda f, **k: "Morning")
    # Only the messages of the meeting under test: a card out, the sweep and the
    # race calls have their own tests.
    real = meeting_calls.due
    monkeypatch.setattr(meeting_calls, "due", lambda conn, *, now: [
        c for c in real(conn, now=now)
        if c["race_date"] == DAY and c["kind"] in ("eve", "eve_race", "morning", "picks")])
    monkeypatch.setattr(job.notify_race.race_calls, "due", lambda conn, *, now: [])
    return log


def at(day: str, hhmm: str) -> dt.datetime:
    hh, mm = (int(x) for x in hhmm.split(":"))
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(hh, mm), tzinfo=HK)


def tap(race_no: int, horse_no: int, act: str, *, mid: str, now: dt.datetime) -> str:
    out = inbound.handle({"callback_query": {
        "id": "cb", "data": f"y|{D}|{race_no}|{horse_no}|{act}", "from": {"id": int(OWNER)},
        "message": {"message_id": int(mid), "chat": {"id": int(OWNER)}}}}, now=now)
    assert out["handled"], out
    return out.get("did", "")


def say(text: str, *, now: dt.datetime) -> str:
    return inbound.handle({"message": {"message_id": 900, "text": text, "from": {"id": int(OWNER)},
                                       "chat": {"id": int(OWNER)}}}, now=now)["did"]


def picks(log) -> list[dict]:
    return [m for m in log["send"] if m["text"].startswith("🗳")]


def the_list(db, phone) -> str:  # noqa: F811
    """The evening's message sent, and its id."""
    job.run(now=at(EVE, "21:00"))
    assert len(picks(phone)) == 1
    return db.execute("SELECT channel_message_id FROM notify_outbox WHERE key = ?",
                      (f"picks:{DAY}",)).fetchone()[0]


def names(buttons) -> list[str]:
    return [row[0]["text"].split(" ", 1)[1] for row in buttons if row[0]["callback_data"].endswith("|a")]


# ── when it comes ────────────────────────────────────────────────────────────
def test_one_buzz_at_nine_and_it_is_the_list(db, phone):  # noqa: F811
    job.run(now=at(EVE, "20:59"))
    assert phone["send"] == []
    job.run(now=at(EVE, "21:00"))
    assert [m["text"].split("\n")[0] for m in phone["send"]] == [
        "🌙 Tomorrow", "Eve R1", "Eve R2", "Eve R3", "🗳 <b>Your horses: ST Fri 1 Jan</b>"]
    assert [m["ping"] for m in phone["send"]] == [False, False, False, False, True]
    job.run(now=at(EVE, "21:01"))
    assert len(phone["send"]) == 5 and phone["edit"] == []


def test_it_waits_for_the_model(db, phone):  # noqa: F811
    held = db.execute("SELECT * FROM runner_gbm WHERE race_date = ?", (DAY,)).fetchall()
    db.execute("DELETE FROM runner_gbm WHERE race_date = ?", (DAY,))
    job.run(now=at(EVE, "21:00"))
    assert picks(phone) == [] and phone["send"][0]["ping"] is True       # the eve buzzes alone
    db.executemany(f"INSERT INTO runner_gbm VALUES ({','.join('?' * len(held[0]))})",
                   [tuple(r) for r in held])
    job.run(now=at(EVE, "21:10"))
    assert len(picks(phone)) == 1 and picks(phone)[0]["ping"] is True


def test_quiet_and_no_webhook_are_kept(db, phone, monkeypatch):  # noqa: F811
    say("/quiet 60", now=at(EVE, "20:50"))
    phone["send"].clear()
    monkeypatch.delenv("TELEGRAM_WEBHOOK_SECRET")
    job.run(now=at(EVE, "21:00"))
    (m,) = picks(phone)
    assert m["ping"] is False and m["buttons"] is None       # nothing could hear a tap


# ── what it says ─────────────────────────────────────────────────────────────
def test_the_words_and_the_buttons(db, phone):  # noqa: F811
    db.execute("UPDATE runners SET jockey = 'Z Purton', draw = 3 WHERE race_date = ? AND "
               "race_no = 2 AND horse_no = 2", (DAY,))
    db.execute("DELETE FROM blackbook WHERE horse_name = 'R1H1'")
    _run_note(db, "R1H1")
    the_list(db, phone)
    (m,) = picks(phone)
    order = ["R2H2", "R1H1", "R3H1", "R2H1", "R1H2", "R3H2", "R1H3", "R3H3", "R2H3"]
    assert names(m["buttons"]) == order                      # the Briefing's own order
    assert [m["text"].index(f"{n}</b>") for n in order] == sorted(
        m["text"].index(f"{n}</b>") for n in order)
    assert "9 to go through, likeliest winner first. They lock when race 1 goes, 12:30." in m["text"]
    assert "The two likeliest winners among them, one a race, are the day's bets." in m["text"]
    assert "<b>R2 #2 R2H2</b> · dr 3 · Z Purton\n40% win · 80% place" in m["text"]
    assert "<i>“checked in the straight”</i> 1 Nov" in m["text"]
    assert "<i>“never clear”</i> your run note, 20 Dec" in m["text"]
    assert m["buttons"][0] == [{"text": "YES R2H2", "callback_data": f"y|{D}|2|2|a"},
                               {"text": "NO", "callback_data": f"y|{D}|2|2|r"}]
    assert all(len(b["callback_data"]) <= 64 for row in m["buttons"] for b in row)


def test_a_newer_trial_note_is_said_under_the_entry(db, phone):  # noqa: F811
    _trial_note(db, "R1H1")
    the_list(db, phone)
    text = picks(phone)[0]["text"]
    assert ("<i>“checked in the straight”</i> 1 Nov\n<i>“moved well”</i> your trial note, 20 Dec"
            in text)


def test_no_horse_of_his_says_so_and_never_reminds(db, phone):  # noqa: F811
    db.execute("DELETE FROM blackbook")
    _book(db, "R1H9")                                        # his, and the model's ninth
    the_list(db, phone)
    (m,) = picks(phone)
    assert "1 of your horses run" in m["text"] and "Nothing to decide" in m["text"]
    assert m["buttons"] is None
    job.run(now=at(DAY, "08:30"))
    assert len(picks(phone)) == 1


def test_every_horse_fits_however_long_the_notes(db, phone):  # noqa: F811
    db.execute("UPDATE blackbook SET reasoning = ?",
               ("Slow away, five wide the trip with no cover, ran on late when it was over & <ok> " * 9,))
    horses = [{**h, "race_no": n} for n in range(1, 9)
              for h in notify_picks.facts(db, DAY)["horses"][:3]]
    f = {**notify_picks.facts(db, DAY), "horses": horses}
    text = compose_picks.text(f)
    assert visible(text) <= LIMIT and text.count("% win") == 24
    assert text.count("<i>") == text.count("</i>") and "<ok>" not in text


# ── YES and NO ───────────────────────────────────────────────────────────────
def test_a_yes_is_the_pages_own_write(db, phone):  # noqa: F811
    mid = the_list(db, phone)
    assert tap(2, 2, "a", mid=mid, now=at(EVE, "21:05")) == "yes 2-2"
    assert phone["answer"][-1] == "YES to R2H2: one of the day's bets."
    kept = tickets.decision(db, DAY, 2, 2)
    assert (kept["decision"], kept["account"], kept["partners"], kept["late"]) == (
        "accepted", "brett", [], 0)
    assert _names(day_one.today(DAY, conn=db)) == ["R2H2"]
    now_ = phone["edit"][-1]
    assert now_["id"] == mid and "✅ <b>R2 #2 R2H2</b>" in now_["text"]
    assert "8 of 9 still to answer" in now_["text"]
    assert "🎯 <b>The day's bet</b>\nR2 #2 R2H2" in now_["text"]
    assert now_["buttons"][0][0]["text"] == "✅ R2H2"
    # The tap already drew it: the next minute has nothing to add.
    n = len(phone["edit"])
    job.run(now=at(EVE, "21:08"))
    assert len(phone["edit"]) == n and len(picks(phone)) == 1


def test_no_tap_moves_the_next_button(db, phone):  # noqa: F811
    mid = the_list(db, phone)
    data = lambda rows: [[b["callback_data"] for b in row] for row in rows]
    before = data(picks(phone)[0]["buttons"])
    for race_no, horse_no, act in ((2, 2, "a"), (1, 1, "r"), (3, 1, "a"), (2, 2, "r")):
        tap(race_no, horse_no, act, mid=mid, now=at(EVE, "21:05"))
        assert data(phone["edit"][-1]["buttons"]) == before


def test_the_likeliest_two_are_the_bets_and_the_rest_wait(db, phone):  # noqa: F811
    mid = the_list(db, phone)
    for race_no, horse_no in ((3, 1), (1, 2), (1, 1)):
        tap(race_no, horse_no, "a", mid=mid, now=at(EVE, "21:05"))
    assert phone["answer"] == ["YES to R3H1: one of the day's bets.",
                               "YES to R1H2: one of the day's bets.",
                               "YES to R1H1: one of the day's bets."]
    text = phone["edit"][-1]["text"]
    assert "🎯 <b>The day's bets</b>\nR1 #1 R1H1\nR3 #1 R3H1" in text
    assert "Next in line: R1 #2 R1H2" in text
    assert sorted(_names(day_one.today(DAY, conn=db))) == ["R1H1", "R3H1"]


def test_a_no_is_one_line_and_can_be_changed(db, phone):  # noqa: F811
    mid = the_list(db, phone)
    assert tap(2, 2, "r", mid=mid, now=at(EVE, "21:05")) == "no 2-2"
    assert tickets.decision(db, DAY, 2, 2)["decision"] == "rejected"
    last = phone["edit"][-1]
    assert "✖ R2 #2 R2H2\n" in last["text"] and last["buttons"][0][1]["text"] == "✖ NO"
    assert day_one.today(DAY, conn=db)["strikes"] == []
    tap(2, 2, "a", mid=mid, now=at(EVE, "21:06"))
    assert _names(day_one.today(DAY, conn=db)) == ["R2H2"]


def test_a_yes_said_again_loses_nothing_the_desk_had(db, phone):  # noqa: F811
    _take(2, 2, bet="ticket", partners=[1, 3], reason="the only speed", reasons=["pace"],
          confidence="strong", account="brett")
    mid = the_list(db, phone)
    assert "✅ <b>R2 #2 R2H2</b> · strong" in picks(phone)[0]["text"]
    before = tickets.decision(db, DAY, 2, 2)
    assert tap(2, 2, "a", mid=mid, now=at(EVE, "21:05")) == "yes 2-2"
    assert phone["answer"][-1] == "YES to R2H2: one of the day's bets."
    assert tickets.decision(db, DAY, 2, 2) == before


def test_only_yes_says_yes(db, phone):  # noqa: F811
    mid = the_list(db, phone)
    assert tap(1, 1, "zz", mid=mid, now=at(EVE, "21:06")) == "unknown tap"
    assert tickets.decision(db, DAY, 1, 1) is None


def test_a_yes_that_leaves_the_list_can_still_be_taken_back(db, phone):  # noqa: F811
    mid = the_list(db, phone)
    tap(1, 1, "a", mid=mid, now=at(EVE, "21:05"))
    for h, p in ((1, 0.05), (2, 0.30), (3, 0.20), (4, 0.14)):
        _score(db, DAY, 1, h, p)
    db.execute("UPDATE runner_gbm SET scored_at = 'later' WHERE race_date = ?", (DAY,))
    job.run(now=at(EVE, "21:10"))
    last = phone["edit"][-1]
    assert "R1H1</b>" not in last["text"]                    # off the list ...
    assert "R1 #1 R1H1" in last["text"]                      # ... and still said
    assert last["buttons"][-1][0]["text"] == "✅ R1H1"
    tap(1, 1, "r", mid=mid, now=at(EVE, "21:11"))
    assert tickets.decision(db, DAY, 1, 1)["decision"] == "rejected"
    assert "R1H1" not in str(phone["edit"][-1]["buttons"])


def test_kelvins_answer_is_not_shown_as_his(db, phone):  # noqa: F811
    _take(2, 2, account="kelvin")
    the_list(db, phone)
    (m,) = picks(phone)
    assert m["buttons"][0][0]["text"] == "YES R2H2" and "9 to go through" in m["text"]


# ── kept up to date, quietly ─────────────────────────────────────────────────
def test_the_page_the_card_and_the_model_show_as_silent_edits(db, phone, monkeypatch):  # noqa: F811
    mid = the_list(db, phone)
    _take(3, 1, account="brett", confidence="fair")          # on the Briefing
    job.run(now=at(EVE, "21:20"))
    assert "✅ <b>R3 #1 R3H1</b> · fair" in phone["edit"][-1]["text"]
    db.execute("UPDATE runners SET place_code = 'WV' WHERE race_date = ? AND race_no = 2 AND "
               "horse_no = 2", (DAY,))
    job.run(now=at(EVE, "21:21"))
    assert "R2H2" not in phone["edit"][-1]["text"] + str(phone["edit"][-1]["buttons"])
    assert tap(2, 2, "a", mid=mid, now=at(EVE, "21:22")) == "not in race"
    assert tickets.decision(db, DAY, 2, 2) is None
    assert len(picks(phone)) == 1                            # one message, never another buzz
    # Nothing new: the list is not even built.
    monkeypatch.setattr(notify_picks, "facts", lambda *a: pytest.fail("built for nothing"))
    job.run(now=at(EVE, "21:23"))


@pytest.mark.parametrize("change", [
    "UPDATE runners SET jockey = 'A Badel' WHERE race_date = :d AND race_no = 1 AND horse_no = 1",
    "UPDATE races SET off_time = '12:45' WHERE race_date = :d AND race_no = 1",
    "UPDATE runner_gbm SET scored_at = 'z' WHERE race_date = :d AND race_no = 3",
    "UPDATE blackbook SET reasoning = 'words changed since' WHERE horse_name = 'R1H1'",
    "UPDATE blackbook SET status = 'closed' WHERE horse_name = 'R1H1'",
    "UPDATE runners SET place = 1 WHERE race_date = :d AND race_no = 1 AND horse_no = 1",
    "INSERT INTO market_close VALUES (:d, 1, 'x', 'STOP_SELL')",
    "INSERT INTO trial_notes (horse_name, trial_date, trial_no, note, written_at)"
    " VALUES ('R1H1', '2026-12-28', 1, 'n', 'x')",
])
def test_the_mark_moves_with_everything_the_list_shows(db, change):  # noqa: F811
    before = meeting_calls.picks_mark(db, DAY)
    assert meeting_calls.picks_mark(db, DAY) == before
    db.execute(change, {"d": DAY} if ":d" in change else {})
    assert meeting_calls.picks_mark(db, DAY) != before


def test_the_number_played_moves_the_mark_and_the_words(db, phone):  # noqa: F811
    the_list(db, phone)
    day_job.set_plan(DAY, strikes=3, now=at(EVE, "21:10"))
    job.run(now=at(EVE, "21:11"))
    assert "The three likeliest winners among them" in phone["edit"][-1]["text"]
    # Set on an earlier day it stands until changed, so that moves the mark as well.
    before = meeting_calls.picks_mark(db, "2027-01-06")
    day_job.set_plan(DAY, strikes=1, now=at(EVE, "21:12"))
    assert meeting_calls.picks_mark(db, "2027-01-06") != before


def test_a_failed_edit_is_tried_again(db, phone):  # noqa: F811
    the_list(db, phone)
    _take(3, 1, account="brett")
    phone["fail"] = True
    r = job.run(now=at(EVE, "21:20"))
    assert "ReadTimeout" in r.edit_errors[0] and r.failed == [] and phone["edit"] == []
    phone["fail"] = False
    job.run(now=at(EVE, "21:21"))
    assert "✅ <b>R3 #1 R3H1</b>" in phone["edit"][-1]["text"]


def test_a_tap_whose_redraw_fails_is_saved_and_put_right(db, phone):  # noqa: F811
    mid = the_list(db, phone)
    phone["fail"] = True
    out = inbound.handle({"callback_query": {
        "id": "cb", "data": f"y|{D}|2|2|a", "from": {"id": int(OWNER)},
        "message": {"message_id": int(mid), "chat": {"id": int(OWNER)}}}}, now=at(EVE, "21:05"))
    # The answer is saved, so it is not a failed run (which would buzz): the reason is
    # kept with the tap and with the message.
    assert out["did"] == "yes 2-2 · not redrawn yet: editMessageText: ReadTimeout"
    assert db.execute("SELECT ok FROM job_runs WHERE job = 'notify_inbound'").fetchone()[0] == 1
    assert "ReadTimeout" in db.execute("SELECT error FROM notify_live WHERE kind = 'picks'").fetchone()[0]
    assert tickets.decision(db, DAY, 2, 2)["decision"] == "accepted"
    assert "one of the day's bets" in phone["answer"][-1]    # he was told before the redraw
    phone["fail"] = False
    job.run(now=at(EVE, "21:06"))
    assert "✅ <b>R2 #2 R2H2</b>" in phone["edit"][-1]["text"]


def test_two_quick_taps_leave_both_answers_on_the_phone(db, phone, monkeypatch):  # noqa: F811
    """The webhook takes them side by side. The first is held at Telegram while the
    second is saved: whichever is drawn last has to show both."""
    mid = the_list(db, phone)
    drawing, go, real = threading.Event(), threading.Event(), telegram.edit

    def slow(ref, text, buttons=None):
        if not drawing.is_set():
            drawing.set()
            go.wait(10)
        real(ref, text, buttons)

    monkeypatch.setattr(telegram, "edit", slow)
    one = threading.Thread(target=tap, args=(2, 2, "a"), kwargs={"mid": mid, "now": at(EVE, "21:05")})
    two = threading.Thread(target=tap, args=(3, 1, "r"), kwargs={"mid": mid, "now": at(EVE, "21:05")})
    one.start()
    assert drawing.wait(10)
    two.start()
    for _ in range(200):
        if tickets.decision(db, DAY, 3, 1):
            break
        time.sleep(0.05)
    go.set()
    one.join(10)
    two.join(10)
    last = phone["edit"][-1]["text"]
    assert "✅ <b>R2 #2 R2H2</b>" in last and "✖ R3 #1 R3H1" in last


def test_a_list_he_deleted_is_let_go(db, phone, monkeypatch):  # noqa: F811
    the_list(db, phone)
    _take(3, 1, account="brett")

    def gone(ref, text, buttons=None):
        raise telegram.TelegramError("editMessageText: 400 Bad Request: message to edit not found")

    monkeypatch.setattr(telegram, "edit", gone)
    assert job.run(now=at(EVE, "21:20")).edit_errors
    assert outbox.live_of(db, "picks") == []
    assert job.run(now=at(EVE, "21:21")).edit_errors == []   # not asked for every minute after


# ── the newest copy, the reminder, the command ───────────────────────────────
def test_one_reminder_only_when_nothing_was_answered(db, phone):  # noqa: F811
    first = the_list(db, phone)
    job.run(now=at(DAY, "08:29"))
    assert len(picks(phone)) == 1
    job.run(now=at(DAY, "08:30"))
    job.run(now=at(DAY, "08:31"))
    again = picks(phone)
    assert len(again) == 2 and again[1]["ping"] is True
    assert "No YES or NO yet. 9 to go through" in again[1]["text"]
    moved = [e for e in phone["edit"] if e["id"] == first]
    assert len(moved) == 1 and moved[0]["buttons"] is None
    assert moved[0]["text"] == compose_picks.MOVED and "/picks" in moved[0]["text"]
    job.run(now=at(DAY, "11:00"))
    assert len(picks(phone)) == 2


@pytest.mark.parametrize("decision", ["accept", "reject"])
def test_any_answer_at_all_and_there_is_no_reminder(db, phone, decision):  # noqa: F811
    the_list(db, phone)
    _take(3, 3, decision=decision, bet="place" if decision == "accept" else "ticket",
          account="brett")
    job.run(now=at(DAY, "08:30"))
    assert len(picks(phone)) == 1


def test_a_list_first_sent_on_race_morning_is_not_sent_twice(db, phone):  # noqa: F811
    job.run(now=at(DAY, "09:00"))
    job.run(now=at(DAY, "09:01"))
    assert len(picks(phone)) == 1


def test_picks_sends_the_list_now_and_the_older_copy_moves(db, phone):  # noqa: F811
    first = the_list(db, phone)
    assert say("/picks", now=at(EVE, "22:00")) == f"picks {DAY}"
    assert len(picks(phone)) == 2 and picks(phone)[1]["ping"] is False
    assert names(picks(phone)[1]["buttons"])[0] == "R2H2"
    job.run(now=at(EVE, "22:01"))
    assert [e["id"] for e in phone["edit"]] == [first]
    # The new copy is the live one: a tap on it, and the page, both reach it.
    new = db.execute("SELECT channel_message_id FROM notify_outbox WHERE kind = 'picks'"
                     " ORDER BY sent_at DESC LIMIT 1").fetchone()[0]
    _take(3, 1, account="brett")
    job.run(now=at(EVE, "22:02"))
    assert phone["edit"][-1]["id"] == new and "✅ <b>R3 #1" in phone["edit"][-1]["text"]


def test_picks_before_a_card_is_rated(db, phone):  # noqa: F811
    db.execute("DELETE FROM runner_gbm")
    assert say("/picks", now=at(EVE, "12:00")) == "picks: no card"
    assert "No card is rated yet" in phone["send"][-1]["text"]


# ── locked with race 1 ───────────────────────────────────────────────────────
def test_it_locks_with_race_one(db, phone):  # noqa: F811
    mid = the_list(db, phone)
    for race_no, horse_no, act in ((2, 2, "a"), (3, 1, "a"), (1, 1, "a"), (1, 2, "r")):
        tap(race_no, horse_no, act, mid=mid, now=at(EVE, "21:05"))
    _shut(db, 1)
    job.run(now=at(DAY, "12:32"))
    last = phone["edit"][-1]
    assert "🔒" in last["text"] and last["buttons"] is None
    assert "🎯 <b>The day's bets</b>\nR1 #1 R1H1\nR2 #2 R2H2" in last["text"]
    assert "<b>Also YES</b>: R3 #1 R3H1" in last["text"]
    assert "<b>NO</b>: R1 #2 R1H2" in last["text"] and "<b>No answer</b>: R2 #1 R2H1" in last["text"]
    assert outbox.live_of(db, "picks") == []                 # finished: never edited again
    n = len(phone["edit"])
    job.run(now=at(DAY, "12:33"))
    assert len(phone["edit"]) == n
    # A tap from a phone that still shows the buttons writes nothing.
    assert tap(3, 2, "a", mid=mid, now=at(DAY, "12:34")) == "late pick"
    assert tickets.decision(db, DAY, 3, 2) is None
    assert "Race 1 has gone" in phone["answer"][-1]


def test_a_day_with_no_yes_says_no_bets(db, phone):  # noqa: F811
    the_list(db, phone)
    _shut(db, 1)
    job.run(now=at(DAY, "12:32"))
    assert "No bets today: no horse got a YES." in phone["edit"][-1]["text"]


def test_no_message_says_what_is_on_a_bet(db, phone):  # noqa: F811
    mid = the_list(db, phone)
    tap(2, 2, "a", mid=mid, now=at(EVE, "21:05"))
    _shut(db, 1)
    job.run(now=at(DAY, "12:32"))
    said = [m["text"] for m in phone["send"] + phone["edit"]] + phone["answer"]
    assert not [t for t in said if "$" in t or "stake" in t.lower() or "320" in t]
