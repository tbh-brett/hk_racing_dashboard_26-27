"""/horse, /book, /note; adopting the automatic book's picks; the Monday sweep;
book horses declared after their card was announced.

Under test, each because the easy version is wrong:

  * a name is matched whole, then as a start; several are offered, none said;
  * /book books from the last RUN, or from the trial for a horse yet to race;
  * /note offers the trial when the horse has trialled since its last run;
  * adopt, drop, keep and retire go through the Blackbook page's own writes and
    take their row of buttons away;
  * a book horse declared after the card was announced is told of once -- not a
    horse that has already run today, and not for a card announced before
    names were kept;
  * a message due with nothing in it (no asleep horses) is remembered, so the
    minute does not build it again.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from hkrd.jobs import notify_inbound as inbound, notify_meeting, write_book
from hkrd.notify import telegram
from hkrd.query import meeting_calls, meeting_facts
from hkrd.store import notify as outbox
from hkrd.store.connect import get_conn, init_db

HK = meeting_calls.HK
OWNER = "876"


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "horse.db"
    monkeypatch.setenv("HKRD_DB", str(path))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", OWNER)
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "s")
    monkeypatch.chdir(tmp_path)
    conn = get_conn(path)
    init_db(conn)
    conn.execute("INSERT INTO races (race_date, race_no, venue, distance, off_time)"
                 " VALUES ('2026-12-06', 4, 'ST', 1200, '14:15')")
    for h, name, place in ((1, "JIN SHENG", 2), (2, "JIN YING", 1), (3, "GOLDEN ACE", 3)):
        conn.execute("INSERT INTO runners (race_date, race_no, horse_no, horse_name, place)"
                     " VALUES ('2026-12-06', 4, ?, ?, ?)", (h, name, place))
    yield conn
    conn.close()


@pytest.fixture()
def tg(monkeypatch):
    log = {"send": [], "edit": [], "buttons": [], "answer": []}

    def send(text, *, ping=True, buttons=None, reply_to=None, force_reply=False):
        log["send"].append({"text": text, "buttons": buttons, "force_reply": force_reply})
        return str(300 + len(log["send"]))

    monkeypatch.setattr(telegram, "send", send)
    monkeypatch.setattr(telegram, "edit", lambda mid, text, buttons=None: log["edit"].append(text))
    monkeypatch.setattr(telegram, "edit_buttons", lambda mid, b: log["buttons"].append(b))
    monkeypatch.setattr(telegram, "answer", lambda cid, text="": log["answer"].append(text))
    return log


def at(day: str, hhmm: str) -> dt.datetime:
    hh, mm = (int(x) for x in hhmm.split(":"))
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(hh, mm), tzinfo=HK)


def say(text: str) -> dict:
    return {"message": {"message_id": 900, "chat": {"id": int(OWNER)}, "from": {"id": int(OWNER)},
                        "text": text}}


def tap(data: str, mid: int = 77) -> dict:
    return {"callback_query": {"id": "c", "data": data, "from": {"id": int(OWNER)},
                               "message": {"message_id": mid, "chat": {"id": int(OWNER)}}}}


NOW = at("2026-12-08", "12:00")


# ── /horse, /book, /note ─────────────────────────────────────────────────────
def test_a_name_is_found_whole_then_as_a_start(db, tg):
    inbound.handle(say("/horse jin sheng"), now=NOW)
    assert tg["send"][-1]["text"].startswith("🐎 <b>JIN SHENG</b>")
    inbound.handle(say("/horse jin"), now=NOW)
    names = [b["text"] for row in tg["send"][-1]["buttons"] for b in row]
    assert names == ["JIN SHENG", "JIN YING"]
    inbound.handle(say("/horse nobody at all"), now=NOW)
    assert "No horse called" in tg["send"][-1]["text"]


def test_book_from_the_last_run(db, tg, monkeypatch):
    booked = []
    monkeypatch.setattr(write_book, "promote_to_blackbook",
                        lambda name, **k: booked.append({"name": name, **k}) or {"id": "bb_1"})
    inbound.handle(say("/book golden ace"), now=NOW)
    assert "from 2026-12-06 R4" in tg["send"][-1]["text"]
    inbound.handle(say("Flew home from last"), now=NOW + dt.timedelta(minutes=1))
    done = [b["callback_data"] for row in tg["send"][-1]["buttons"] for b in row
            if "Book it" in b["text"]][0]
    inbound.handle(tap(done), now=NOW + dt.timedelta(minutes=2))
    assert booked[0]["name"] == "GOLDEN ACE" and booked[0]["source_race_no"] == 4
    assert booked[0]["reasoning"] == "Flew home from last"


def test_book_a_horse_that_has_only_trialled(db, tg, monkeypatch):
    booked = []
    monkeypatch.setattr(write_book, "promote_to_blackbook",
                        lambda name, **k: booked.append({"name": name, **k}) or {"id": "bb_2"})
    db.execute("INSERT INTO trials (trial_date, venue, trial_no, horse_name) VALUES ('2026-12-04', 'ST', 3, 'NEW STAR')")
    inbound.handle(say("/book new star"), now=NOW)
    assert "its trial 2026-12-04 batch 3" in tg["send"][-1]["text"]
    inbound.handle(say("Drew away like a good one"), now=NOW + dt.timedelta(minutes=1))
    done = [b["callback_data"] for row in tg["send"][-1]["buttons"] for b in row
            if "Book it" in b["text"]][0]
    inbound.handle(tap(done), now=NOW + dt.timedelta(minutes=2))
    assert booked[0]["source_trial_no"] == 3 and "source_race_no" not in booked[0]


def test_note_offers_the_trial_when_it_is_newer(db, tg):
    db.execute("INSERT INTO trials (trial_date, venue, trial_no, horse_name) VALUES ('2026-12-07', 'ST', 1, 'JIN SHENG')")
    inbound.handle(say("/note jin sheng"), now=NOW)
    data = [b["callback_data"] for row in tg["send"][-1]["buttons"] for b in row]
    assert data == ["n|20261207|1|JIN SHENG", "nr|20261206|4|1"]
    inbound.handle(say("/note golden ace"), now=NOW)
    assert not tg["send"][-1]["force_reply"] and "2026-12-06 R4" in tg["send"][-1]["text"]


# ── adopt, drop, keep, retire ────────────────────────────────────────────────
def test_entry_taps_use_the_blackbook_writes_and_take_their_row(db, tg, monkeypatch):
    calls = []
    monkeypatch.setattr(write_book, "adopt", lambda i, db=None: calls.append(("adopt", i)))
    monkeypatch.setattr(write_book, "renew", lambda i, today=None, db=None: calls.append(("renew", i)))
    monkeypatch.setattr(write_book, "set_status",
                        lambda i, s, reason=None, db=None: calls.append((s, i, reason)))
    for i in ("bb_7", "bb_8"):
        db.execute("INSERT INTO blackbook (id, horse_name, added_date, status) VALUES (?, ?,"
                   " '2026-12-05', 'active')", (i, f"HORSE {i}"))
    key = "auto_added:2026-12-04"
    outbox.queue(db, {"key": key, "kind": "auto_added", "ping": False, "text": "x",
                      "expires_at": "2099-01-01T00:00:00+00:00"})
    outbox.mark_sent(db, key, "77", channel="telegram")
    outbox.buttons_put(db, key, [[{"text": "Adopt", "callback_data": "ad|bb_7"},
                                  {"text": "Drop", "callback_data": "dr|bb_7"}],
                                 [{"text": "Adopt", "callback_data": "ad|bb_8"},
                                  {"text": "Drop", "callback_data": "dr|bb_8"}]])
    inbound.handle(tap("ad|bb_7"), now=NOW)
    inbound.handle(tap("dr|bb_8"), now=NOW)
    inbound.handle(tap("kp|bb_8"), now=NOW)
    inbound.handle(tap("rt|bb_7"), now=NOW)
    assert calls[0] == ("adopt", "bb_7") and calls[1] == ("retired", "bb_8", "dropped from the phone")
    assert calls[2] == ("renew", "bb_8") and calls[3][0] == "retired"
    assert tg["buttons"][0] == [[{"text": "Adopt", "callback_data": "ad|bb_8"},
                                 {"text": "Drop", "callback_data": "dr|bb_8"}]]


# ── what is due ──────────────────────────────────────────────────────────────
def _meeting(conn, day="2026-12-09"):
    conn.execute("INSERT INTO races (race_date, race_no, venue, distance, off_time)"
                 " VALUES (?, 1, 'HV', 1200, '18:30')", (day,))
    for h, name in ((1, "CASA PRIMO"), (2, "LATE BOOKING")):
        conn.execute("INSERT INTO runners (race_date, race_no, horse_no, horse_name)"
                     " VALUES (?, 1, ?, ?)", (day, h, name))
        conn.execute("INSERT INTO blackbook (id, horse_name, added_date, status) VALUES (?, ?,"
                     " '2026-12-01', 'active')", (f"bb_{h}", name))


def _announce(conn, names, day="2026-12-09"):
    key = f"card_out:{day}"
    outbox.queue(conn, {"key": key, "kind": "card_out", "race_date": day, "ping": True,
                        "text": "card", "expires_at": "2099-01-01T00:00:00+00:00"})
    outbox.mark_sent(conn, key, "5", channel="telegram")
    outbox.live_put(conn, key, "card_out", day, None, {"book_names": names}, "card")


def kinds(found):
    return [c["key"] for c in found if c["kind"] == "book_declared"]


def test_a_book_horse_declared_after_the_card_is_told_once(db):
    _meeting(db)
    assert kinds(meeting_calls.due(db, now=NOW)) == []          # no names kept: no diff
    _announce(db, ["CASA PRIMO"])
    assert kinds(meeting_calls.due(db, now=NOW)) == ["book_declared:2026-12-09:LATE BOOKING"]


def test_a_horse_booked_from_todays_result_is_not_declared(db):
    _meeting(db, "2026-12-08")
    _announce(db, ["CASA PRIMO"], "2026-12-08")
    db.execute("INSERT INTO market_close VALUES ('2026-12-08', 1, '2026-12-08T18:31:00', 'STOP_SELL')")
    assert kinds(meeting_calls.due(db, now=at("2026-12-08", "18:40"))) == []


def test_auto_book_picks_and_the_monday_sweep_are_due(db):
    db.execute("INSERT INTO blackbook (id, horse_name, added_date, status, origin, source_date)"
               " VALUES ('bb_9', 'X', '2026-12-07', 'active', 'system', '2026-12-04')")
    keys = [c["key"] for c in meeting_calls.due(db, now=at("2026-12-07", "10:00"))]
    assert "auto_added:2026-12-04" in keys and "sweep:2026-W50" in keys   # 7 Dec is a Monday
    assert not any(k.startswith("sweep") for k in
                   (c["key"] for c in meeting_calls.due(db, now=at("2026-12-08", "10:00"))))


def test_a_sweep_with_nothing_in_it_is_remembered(db, monkeypatch):
    calls = []
    monkeypatch.setattr(meeting_facts, "sweep",
                        lambda conn, today: calls.append(today) or {"entries": [], "more": 0})
    from hkrd.jobs import notify_race
    for minute in ("10:00", "10:01"):
        tick = notify_meeting.plan(db, now=at("2026-12-07", minute), quiet=False)
        notify_race.queue(db, tick, stamp=minute)
    assert len(calls) == 1
    assert outbox.recent(db)[0]["status"] == "skipped"


def test_each_past_race_shows_its_first_four(db, tg):
    """One a line since 11 Dec ("each competitor shown on a new line"), each with
    its gate, weight and running positions, and the run's replay on its own line."""
    db.execute("INSERT INTO runners (race_date, race_no, horse_no, horse_name, place, win_odds,"
               " draw, actual_weight, running_positions)"
               " VALUES ('2026-12-06', 4, 4, 'KING''S ARROW', 4, 9.5, 3, 126, '2 2 4')")
    inbound.handle(say("/horse jin sheng"), now=NOW)
    text = tg["send"][-1]["text"]
    assert ("\n   1 Jin Ying\n   2 <b>Jin Sheng</b>\n   3 Golden Ace\n"
            "   4 King's Arrow 9.5 · gate 3 · 126lb · ran 2-2-4") in text
    assert "\n  ▶ hkrd.fly.dev/v/20261206-4\n" in text and "<a href" not in text.split("Last runs")[1]


def test_a_name_is_found_however_it_is_typed(db, tg):
    """10 Dec: the phone's curly apostrophe, and none at all, both missed LET'S
    HAVE FUN. A typo is offered as "did you mean", never acted on."""
    db.execute("INSERT INTO races (race_date, race_no, venue, distance) VALUES"
               " ('2026-11-29', 1, 'ST', 1200)")
    db.execute("INSERT INTO runners (race_date, race_no, horse_no, horse_name, place)"
               " VALUES ('2026-11-29', 1, 14, 'LET''S HAVE FUN', 1)")
    for typed in ("let’s have fun", "lets have fun", "LET'S HAVE-FUN"):
        inbound.handle(say(f"/horse {typed}"), now=NOW)
        assert tg["send"][-1]["text"].startswith("🐎 <b>LET'S HAVE FUN</b>"), typed
    inbound.handle(say("/horse lets hav fun"), now=NOW)
    sent = tg["send"][-1]
    assert "Did you mean" in sent["text"]
    assert sent["buttons"][0][0]["callback_data"] == "hp|LET'S HAVE FUN"
