"""Questions about horses from the phone (11 Dec 2026): /vs, /stats, /runs, and
the same typed as words.

Under test, each because the easy version is wrong:

  * a name inside a sentence is found as whole words, longest first, so RUN
    RUN SMART is not read as RUN SMART and "class" in a question is not the
    horse CLASS when a longer name is there;
  * a line is a question only when it reads as one AND names a horse, so a
    note typed without pressing reply still goes to the open question;
  * a direct reply to the bot's question always goes to that question;
  * head to head counts who finished in front, a non-finisher behind a finisher;
  * the record's expected wins are each race's de-vigged share, not 1/odds;
  * the conditions narrow the runs and are said back in words.
"""
from __future__ import annotations

import datetime as dt

import pytest

from hkrd.jobs import notify_inbound as inbound
from hkrd.notify import compose_ask, telegram
from hkrd.query import ask
from hkrd.store import notify as outbox
from hkrd.store.connect import get_conn, init_db

OWNER = "876"
HK = dt.timezone(dt.timedelta(hours=8))
NOW = dt.datetime(2026, 12, 11, 12, 0, tzinfo=HK)

# (date, race, venue, surface, distance, class, going, [(no, name, place, code, odds)])
RACES = [
    ("2026-11-01", 1, "HV", "Turf", 1200, "3", "G",
     [(1, "STORMING DRAGON", 4, None, 5.0), (2, "MEOWTH", 2, None, 4.0),
      (3, "RUN RUN SMART", 1, None, 2.0), (4, "CLASS", 3, None, 9.0)]),
    ("2026-11-15", 2, "ST", "Turf", 1400, "3", "GY",
     [(1, "STORMING DRAGON", None, "PU", 6.0), (2, "MEOWTH", 5, None, 3.0),
      (3, "RUN RUN SMART", 2, None, 4.0)]),
    ("2026-11-29", 3, "ST", "AWT", 1200, "4", "WS",
     [(1, "RUN RUN SMART", 1, None, 3.0), (2, "MEOWTH", None, "WV", None),
      (3, "LUCK IS BACK", 2, None, 3.0)]),
]


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "ask.db"
    monkeypatch.setenv("HKRD_DB", str(path))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", OWNER)
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "s")
    monkeypatch.chdir(tmp_path)
    conn = get_conn(path)
    init_db(conn)
    for d, n, venue, surface, dist, cls, going, field in RACES:
        conn.execute("INSERT INTO races (race_date, race_no, venue, surface, distance,"
                     " race_class, going) VALUES (?,?,?,?,?,?,?)",
                     (d, n, venue, surface, dist, cls, going))
        for no, name, place, code, odds in field:
            conn.execute("INSERT INTO runners (race_date, race_no, horse_no, horse_name, place,"
                         " place_code, win_odds, draw) VALUES (?,?,?,?,?,?,?,?)",
                         (d, n, no, name, place, code, odds, no))
    conn.execute("INSERT INTO trials (trial_date, trial_no, venue, horse_name, place)"
                 " VALUES ('2026-11-20', 3, 'ST', 'STORMING DRAGON', 1)")
    conn.execute("INSERT INTO trials (trial_date, trial_no, venue, horse_name, place)"
                 " VALUES ('2026-11-20', 3, 'ST', 'MEOWTH', 6)")
    conn.commit()
    yield conn
    conn.close()


@pytest.fixture()
def tg(monkeypatch):
    sent: list[dict] = []
    monkeypatch.setattr(telegram, "send", lambda text, **kw: sent.append({"text": text, **kw})
                        or str(500 + len(sent)))
    monkeypatch.setattr(telegram, "answer", lambda *a, **k: None)
    return sent


def say(text: str, *, reply_to: int | None = None) -> dict:
    msg = {"message_id": 900, "chat": {"id": int(OWNER)}, "from": {"id": int(OWNER)},
           "text": text}
    if reply_to:
        msg["reply_to_message"] = {"message_id": reply_to}
    return {"message": msg}


def test_the_three_questions_asked_on_11_dec(db):
    q = ask.parse(db, "can you show me the replay of Storming Dragon vs Meowth")
    assert (q["question"], q["kind"], q["names"]) == (True, "vs", ["STORMING DRAGON", "MEOWTH"])
    q = ask.parse(db, "show me the stats of Run Run Smart running in different class and distance")
    assert (q["kind"], q["names"]) == ("stats", ["RUN RUN SMART"])       # not CLASS
    q = ask.parse(db, "show me the last run Run Run Smart had on ST turf")
    assert (q["kind"], q["names"]) == ("runs", ["RUN RUN SMART"])
    assert q["filters"] == {"venue": "ST", "surface": "Turf", "limit": 1}


def test_a_note_is_not_a_question(db):
    for note in ("Ran on well, should improve", "Meowth was held up badly",
                 "storming dragon looked flat in the run"):
        assert ask.parse(db, note)["question"] is False, note
    assert ask.parse(db, "Meowth record?")["question"] is True


def test_head_to_head_counts_who_finished_in_front(db):
    h = ask.head_to_head(db, "STORMING DRAGON", "MEOWTH")
    # 1 Nov: Meowth 2nd ahead of 4th; 15 Nov: Meowth 5th ahead of a pull-up.
    # 29 Nov does not count: Meowth was withdrawn.
    assert h["met"] == 2 and h["ahead"] == {"STORMING DRAGON": 0, "MEOWTH": 2}
    assert h["trialled"] == 1
    text = compose_ask.head_to_head(h)
    assert "   Storming Dragon <b>PU</b>\n   Meowth <b>5th</b>\n" in text
    assert "▶ hkrd.fly.dev/v/20261115-2" in text and "▶ hkrd.fly.dev/v/20261120-st3" in text


def test_the_record_is_read_against_the_price(db):
    r = ask.record(db, "RUN RUN SMART")
    assert (r["total"]["runs"], r["total"]["won"], r["total"]["placed"]) == (3, 2, 3)
    # 1 Nov: 1/2.0 over a book of 1/5+1/4+1/2+1/9 -> 0.474; its share, not 0.5.
    book = 1 / 5 + 1 / 4 + 1 / 2 + 1 / 9
    first = next(g for g in r["splits"]["Trip"] if g["label"] == "1200m")
    assert first["runs"] == 2 and first["won"] == 2
    assert first["exp"] == pytest.approx(0.5 / book + (1 / 3) / (1 / 3 + 1 / 3))
    assert {g["label"] for g in r["splits"]["Track"]} == {"HV turf", "ST turf", "ST AWT"}
    assert {g["label"] for g in r["splits"]["Going"]} == {"good", "good to yielding", "wet (AWT)"}


def test_conditions_narrow_the_runs_and_are_said_back(db):
    q = ask.parse(db, "last 2 runs run run smart at ST")
    found = ask.runs(db, q["names"][0], q["filters"])
    assert found["matched"] == 2 and [r["race_date"] for r in found["runs"]] == [
        "2026-11-29", "2026-11-15"]
    text = compose_ask.runs(ask.runs(db, "RUN RUN SMART", ask.parse(
        db, "run run smart awt 1200", kind="runs")["filters"]))
    assert "· ST AWT 1200m" not in text and "RUN RUN SMART</b> · AWT 1200m" in text
    assert "The last of its 1 run AWT 1200m (3 in all)" in text


def test_a_race_calls_last_run_is_before_that_race(db):
    """A call rebuilt after its race (/race, a replay) once named the race itself
    as each book horse's last run."""
    from hkrd.query import horses
    assert horses.last_run(db, "RUN RUN SMART")["race_date"] == "2026-11-29"
    assert horses.last_run(db, "RUN RUN SMART", before="2026-11-29")["race_date"] == "2026-11-15"


def test_typed_questions_and_commands_from_the_phone(db, tg):
    out = inbound.handle(say("replay storming dragon vs meowth"), now=NOW)
    assert out["did"] == "ask vs: STORMING DRAGON v MEOWTH"
    assert tg[-1]["text"].startswith("⚔ <b>STORMING DRAGON v MEOWTH</b>")
    assert inbound.handle(say("/stats run run smart"), now=NOW)["did"] == "ask stats: RUN RUN SMART"
    assert "<pre>Class" in tg[-1]["text"]
    out = inbound.handle(say("/vs storming dragn, meowth"), now=NOW)
    assert out["did"] == "ask vs: no horse" and "Did you mean" in tg[-1]["text"]
    assert inbound.handle(say("/runs"), now=NOW)["did"] == "ask: how"


def test_an_open_question_still_gets_its_answer(db, tg, monkeypatch):
    outbox.prompt_put(db, "77", "trial_note", "2026-11-20", 3, None,
                      {"horse_name": "MEOWTH"}, at="2026-12-11T03:55:00+00:00")
    db.commit()
    got = []
    monkeypatch.setattr(inbound, "_reply", lambda conn, msg, prompt, d, now:
                        got.append(msg["text"]) or "trial note saved")
    # A note typed without pressing reply: still the note.
    assert inbound.handle(say("Held up, never asked"), now=NOW)["did"] == "trial note saved"
    # A question typed while the note is open: answered, not saved as the note.
    assert inbound.handle(say("show me meowth record"), now=NOW)["did"] == "ask stats: MEOWTH"
    # A direct reply is always the answer to that question, whatever it says.
    outbox.prompt_put(db, "78", "trial_note", "2026-11-20", 3, None,
                      {"horse_name": "MEOWTH"}, at="2026-12-11T03:58:00+00:00")
    db.commit()
    assert inbound.handle(say("show me how it hung right", reply_to=78),
                          now=NOW)["did"] == "trial note saved"
    assert got == ["Held up, never asked", "show me how it hung right"]


def test_each_run_carries_its_tags_from_the_results(db, tg):
    """15 Dec: "add race tags (generated from results scrape) of each race that
    were looked up". The Form Guide's filter: routine tags dropped, a vet finding
    apart and first, lanes left to the lane notes."""
    for no, tag in ((3, "held_up"), (3, "sampling"), (3, "bled"), (3, "lane:wide"),
                    (2, "steadied")):
        db.execute("INSERT INTO runner_tags (race_date, race_no, horse_no, tag)"
                   " VALUES ('2026-11-15', 2, ?, ?)", (no, tag))
    db.commit()
    inbound.handle(say("/runs run run smart st turf"), now=NOW)
    text = tg[-1]["text"]
    assert "   🩺 <b>bled</b>\n   ⚑ held up\n" in text
    assert "sampling" not in text and "lane" not in text
    inbound.handle(say("/vs run run smart, meowth"), now=NOW)
    text = tg[-1]["text"]
    assert "Run Run Smart <b>2nd</b>\n     🩺 <b>bled</b>\n     ⚑ held up" in text
    assert "Meowth <b>5th</b>\n     ⚑ steadied" in text


# ── 15 Dec: no force reply, and nothing saved over an answer ─────────────────
def test_the_bot_never_asks_with_a_force_reply():
    """A force reply stays attached to whatever is typed next, on every device,
    until answered: one unanswered ✎ rode along on every message sent."""
    import inspect
    assert "force_reply" not in inspect.signature(telegram.send).parameters


def test_a_reply_to_an_answered_question_is_not_saved_over_it(db, tg, monkeypatch):
    outbox.prompt_put(db, "88", "run_note", "2026-11-15", 2, 3,
                      {"horse_name": "RUN RUN SMART"}, at="2026-12-11T03:50:00+00:00")
    outbox.prompt_answered(db, "88", at="2026-12-11T03:51:00+00:00")
    db.commit()
    got = []
    monkeypatch.setattr(inbound, "_reply", lambda *a, **k: got.append(1) or "run note saved")
    out = inbound.handle(say("Majestic Delight looked big", reply_to=88), now=NOW)
    assert out["did"] == "reply to an answered question: not saved" and got == []
    assert "not saved over it" in tg[-1]["text"]
    # A question with the old reply attached is still answered as a question.
    out = inbound.handle(say("show me meowth record", reply_to=88), now=NOW)
    assert out["did"] == "ask stats: MEOWTH" and got == []


def test_the_old_force_replies_are_taken_down_once(db, monkeypatch):
    """The stuck one on 15 Dec had been ANSWERED the night before, on another
    device: answered questions are taken down too, and each chat is told to
    drop its reply box. The notes and the question rows are left as they were."""
    from hkrd.jobs import notify_topics, notify_unstick
    for mid, at, answered in (("101", "2026-12-11T02:00:00+00:00", None),      # open
                              ("-1001/102", "2026-12-10T08:00:00+00:00", None),  # group, gone
                              ("103", "2026-12-11T01:00:00+00:00", "x"),       # answered
                              ("104", "2026-12-08T01:00:00+00:00", None)):     # past 48 h
        outbox.prompt_put(db, mid, "run_note", "2026-11-25", 3, 1, {"horse_name": "CASA ROCHESTER"},
                          at=at)
        if answered:
            outbox.prompt_answered(db, mid, at=at)
    outbox.pref_set(db, notify_topics.GROUP, "-1001", at="2026-12-10T00:00:00+00:00")
    db.commit()
    deleted: list[str] = []
    cleared: list = []

    def delete(ref):
        deleted.append(str(ref))
        if ref == "-1001/102":
            raise telegram.TelegramError("deleteMessage: 400 message to delete not found")

    monkeypatch.setattr(telegram, "delete", delete)
    monkeypatch.setattr(telegram, "clear_reply_box",
                        lambda text, to=None: cleared.append(to) or f"9{len(cleared)}")
    done, missed = notify_unstick.unstick_once(db, NOW)
    assert deleted == ["-1001/102", "103", "101"]
    assert done[:2] == ["103 run_note deleted", "101 run_note deleted"]
    assert missed[0].startswith("-1001/102 run_note: deleteMessage")
    assert cleared == [None, ("-1001", None)]            # the private chat and the group
    # Nothing about the questions themselves changed.
    assert outbox.prompt_get(db, "101")["answered_at"] is None
    assert outbox.prompt_get(db, "103")["answered_at"] == "2026-12-11T01:00:00+00:00"
    assert notify_unstick.unstick_once(db, NOW) == ([], []) and len(deleted) == 3


def test_the_reply_box_reset_is_a_silent_remove_keyboard(monkeypatch):
    calls = []
    monkeypatch.setattr(telegram, "_call", lambda m, p: calls.append((m, p)) or
                        {"message_id": 5, "chat": {"id": int(OWNER)}})
    monkeypatch.setenv("TELEGRAM_CHAT_ID", OWNER)
    telegram.clear_reply_box("✓ fixed", to=("-1001", 7))
    method, payload = calls[0]
    assert method == "sendMessage" and payload["reply_markup"] == {"remove_keyboard": True}
    assert payload["disable_notification"] is True and payload["message_thread_id"] == 7
