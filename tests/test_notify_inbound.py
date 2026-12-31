"""The race messenger, phase 2: what the owner sends back from Telegram.

Under test, each because the easy version is wrong:

  * the webhook does not exist without its secret, refuses a wrong one, and
    answers the owner's chat only;
  * Banker -> how sure -> who picked takes the desk's ticket through the
    desk's own write (so its rules hold), then asks for a reason by reply;
  * the reason, replied, is the claim's sentence, and a banker someone else
    picked stays theirs after the reason is written;
  * a tap or a reason after the pool shut takes nothing, and says so;
  * Take a banker offers the race's runners, and a button from before
    31 Dec 2026 (Other, Pass) is answered and does nothing;
  * /next and /race send the call;
  * a verdict tap goes to the review and takes that horse's row of buttons away;
  * the race call carries its banker button until the off, and edits keep it;
  * /quiet makes the minute job deliver silently until it runs out;
  * a failure answering the phone is recorded and answered 200, so Telegram
    does not deliver the same tap twice.
"""
from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from hkrd.jobs import decide_ticket, notify as job, notify_inbound as inbound, review_banker
from hkrd.notify import telegram
from hkrd.query import race_calls, suggest
from hkrd.store import notify as outbox
from hkrd.store.connect import get_conn, init_db

HK = race_calls.HK
DAY = "2026-12-09"
OWNER = "876"


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "in.db"
    monkeypatch.setenv("HKRD_DB", str(path))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", OWNER)
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "s3cret")
    monkeypatch.chdir(tmp_path)
    conn = get_conn(path)
    init_db(conn)
    conn.execute("INSERT INTO races (race_date, race_no, venue, distance, off_time)"
                 " VALUES (?, 6, 'HV', 1200, '20:45')", (DAY,))
    for h in (1, 4, 7):
        conn.execute("INSERT INTO runners (race_date, race_no, horse_no, horse_name)"
                     " VALUES (?, 6, ?, ?)", (DAY, h, f"HORSE {h}"))
    yield conn
    conn.close()


@pytest.fixture()
def tg(monkeypatch):
    log = {"send": [], "edit": [], "buttons": [], "answer": []}

    def send(text, *, ping=True, buttons=None, reply_to=None, force_reply=False):
        log["send"].append({"text": text, "buttons": buttons, "force_reply": force_reply})
        return str(100 + len(log["send"]))

    monkeypatch.setattr(telegram, "send", send)
    monkeypatch.setattr(telegram, "edit",
                        lambda mid, text, buttons=None: log["edit"].append(
                            {"id": str(mid), "text": text, "buttons": buttons}))
    monkeypatch.setattr(telegram, "edit_buttons",
                        lambda mid, buttons: log["buttons"].append((str(mid), buttons)))
    monkeypatch.setattr(telegram, "answer", lambda cid, text="": log["answer"].append(text))
    return log


@pytest.fixture()
def desk(monkeypatch):
    calls = {"decide": [], "save": []}

    def decide(date, race_no, banker_no, *, decision, reason=None, confidence=None,
               partners=None, reasons=None, db=None, now=None, **kw):
        calls["decide"].append({"race": race_no, "horse": banker_no, "decision": decision,
                                "reason": reason, "confidence": confidence,
                                "partners": partners, "reasons": reasons})
        return {"decision": {"partners": partners or [1, 7]}, "ticket": {}}

    def save(date, race_no, horse_no, *, db=None, now=None, **fields):
        calls["save"].append({"horse": horse_no, **fields})
        return {}

    monkeypatch.setattr(decide_ticket, "decide", decide)
    monkeypatch.setattr(review_banker, "save", save)
    return calls


def at(hhmm: str) -> dt.datetime:
    hh, mm = (int(x) for x in hhmm.split(":"))
    return dt.datetime.combine(dt.date.fromisoformat(DAY), dt.time(hh, mm), tzinfo=HK)


def tap(data: str, *, chat: str = OWNER, mid: int = 50) -> dict:
    return {"callback_query": {"id": "cb1", "data": data, "from": {"id": int(OWNER)},
                               "message": {"message_id": mid, "chat": {"id": int(chat)}}}}


def say(text: str, *, reply_to: str | None = None, chat: str = OWNER) -> dict:
    msg = {"message_id": 900, "chat": {"id": int(chat)}, "from": {"id": int(OWNER)}, "text": text}
    if reply_to:
        msg["reply_to_message"] = {"message_id": int(reply_to)}
    return {"message": msg}


# ── the route ────────────────────────────────────────────────────────────────
def test_the_webhook_needs_its_secret(db, tg, monkeypatch):
    from hkrd.api.app import app
    client = TestClient(app)
    body = say("/help")
    assert client.post("/api/telegram/hook", json=body).status_code == 403
    r = client.post("/api/telegram/hook", json=body,
                    headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret"})
    assert r.status_code == 200 and r.json()["handled"] is True
    monkeypatch.delenv("TELEGRAM_WEBHOOK_SECRET")
    assert client.post("/api/telegram/hook", json=body,
                       headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret"}).status_code == 404


def test_only_the_owner_is_answered(db, tg, desk):
    out = inbound.handle(tap("b|20261209|6|4", chat="999"), now=at("20:30"))
    assert out["handled"] is False and tg["send"] == [] and desk["decide"] == []


# ── the banker, in taps ──────────────────────────────────────────────────────
def test_banker_how_sure_who_reasons_then_a_reason(db, tg, desk):
    inbound.handle(tap("b|20261209|6|4"), now=at("20:30"))
    sure = tg["send"][-1]
    assert "how sure" in sure["text"]
    assert [b["callback_data"] for b in sure["buttons"][0]] == [
        "s|20261209|6|4|strong", "s|20261209|6|4|fair", "s|20261209|6|4|weak"]
    inbound.handle(tap("s|20261209|6|4|fair", mid=101), now=at("20:31"))
    assert tg["edit"][-1]["buttons"][0][1]["callback_data"] == "p|20261209|6|4|kelvin"
    inbound.handle(tap("p|20261209|6|4|kelvin", mid=101), now=at("20:31"))
    assert "built on" in tg["edit"][-1]["text"] and desk["decide"] == []
    # Trial (bit 0) and Draw (bit 7) on, then Trial off again, then Run on.
    inbound.handle(tap("r|20261209|6|4|0|0", mid=101), now=at("20:31"))
    first = tg["buttons"][-1][1]
    assert first[0][0]["text"] == "✓ Trial" and first[0][0]["callback_data"] == "r|20261209|6|4|1|0"
    inbound.handle(tap("r|20261209|6|4|1|7", mid=101), now=at("20:31"))
    inbound.handle(tap("r|20261209|6|4|129|0", mid=101), now=at("20:31"))
    inbound.handle(tap("r|20261209|6|4|128|1", mid=101), now=at("20:31"))
    inbound.handle(tap("r|20261209|6|4|130|d", mid=101), now=at("20:32"))
    assert desk["decide"] == [{"race": 6, "horse": 4, "decision": "accept", "reason": None,
                               "confidence": "fair", "partners": None,
                               "reasons": ["run", "draw"]}]
    assert desk["save"] == [{"horse": 4, "picked_by": "kelvin"}]
    assert "Built on: Run, Draw" in tg["edit"][-1]["text"]
    assert tg["edit"][-1]["buttons"][0][0]["callback_data"] == "k|20261209|6|4"
    ask = tg["send"][-1]
    assert not ask["force_reply"] and "Why #4" in ask["text"]
    inbound.handle(say("Drawn 1 and the only speed", reply_to=str(100 + len(tg["send"]))),
                   now=at("20:33"))
    last = desk["decide"][-1]
    assert last["reason"] == "Drawn 1 and the only speed"
    assert sorted(last["reasons"]) == ["draw", "run"]      # the reasons tapped survive the reason
    assert desk["save"][-1] == {"horse": 4, "picked_by": "kelvin"}
    assert "Reason saved" in tg["send"][-1]["text"]


def test_partners_by_reply_keep_the_rest_of_the_claim(db, tg, desk):
    outbox.draft_put(db, {"race_date": DAY, "race_no": 6, "horse_no": 4, "confidence": "strong",
                          "picked_by": "me", "reasons": ["trial"], "partners": None,
                          "reason": "the only speed"})
    outbox.prompt_put(db, "300", "partners", DAY, 6, 4, {})
    inbound.handle(say("#1, 7", reply_to="300"), now=at("20:34"))
    last = desk["decide"][-1]
    assert last["partners"] == [1, 7] and last["reasons"] == ["trial"]
    assert last["reason"] == "the only speed" and last["confidence"] == "strong"
    assert "desk ticket with #1 #7" in tg["send"][-1]["text"]


def test_nothing_is_taken_once_the_pool_has_shut(db, tg, desk):
    db.execute("INSERT INTO market_close VALUES (?, 6, ?, 'STOP_SELL')", (DAY, f"{DAY}T20:46:00"))
    inbound.handle(tap("r|20261209|6|4|1|d"), now=at("20:47"))
    assert desk["decide"] == [] and "pool has shut" in tg["answer"][-1]


def test_a_reason_after_the_off_leaves_the_claim_as_written(db, tg, desk, monkeypatch):
    outbox.prompt_put(db, "102", "reason", DAY, 6, 4, {"confidence": "strong", "picked_by": "me"})

    def closed(*a, **k):
        raise decide_ticket.DecisionClosed("the pool has shut")
    monkeypatch.setattr(decide_ticket, "decide", closed)
    inbound.handle(say("too late", reply_to="102"), now=at("20:50"))
    assert "stands as written" in tg["send"][-1]["text"]


def test_a_desk_refusal_comes_back_as_a_sentence(db, tg, monkeypatch):
    def refuse(*a, **k):
        raise suggest.TicketError("no price has been captured for this race")
    monkeypatch.setattr(decide_ticket, "decide", refuse)
    inbound.handle(tap("r|20261209|6|4|0|d", mid=101), now=at("20:30"))
    assert "not taken" in tg["edit"][-1]["text"] and "no price" in tg["edit"][-1]["text"]


def test_take_a_banker_offers_the_runners(db, tg, desk):
    db.execute("UPDATE runners SET place_code = 'WV' WHERE race_date = ? AND horse_no = 1", (DAY,))
    inbound.handle(tap("w|20261209|6"), now=at("20:30"))
    ask = tg["send"][-1]
    assert "which horse is your banker" in ask["text"]
    assert [b["callback_data"] for row in ask["buttons"] for b in row] == [
        "b|20261209|6|4", "b|20261209|6|7"]
    inbound.handle(tap("b|20261209|6|1"), now=at("20:31"))
    assert tg["answer"][-1] == "#1 is not running in R6."
    inbound.handle(tap("b|20261209|6|7"), now=at("20:31"))
    assert "banker #7 HORSE 7: how sure?" in tg["send"][-1]["text"]


def test_a_button_from_before_the_change_is_answered_and_does_nothing(db, tg, desk):
    for old in ("x|20261209|6", "o|20261209|6"):
        inbound.handle(tap(old), now=at("20:30"))
        assert tg["answer"][-1] == "That button is from an older version."
    assert desk["decide"] == [] and tg["send"] == []


# ── the review, in taps ──────────────────────────────────────────────────────
def test_a_verdict_goes_to_the_review_and_takes_its_row_away(db, tg, desk):
    key = f"result:{DAY}:R6"
    outbox.queue(db, {"key": key, "kind": "result", "race_date": DAY, "race_no": 6,
                      "ping": True, "text": "R6 result", "expires_at": "2099-01-01T00:00:00+00:00"})
    outbox.mark_sent(db, key, "77", channel="telegram")
    outbox.buttons_put(db, key, [
        [{"text": "#4 ✓ Read it right", "callback_data": "v|20261209|6|4|right_paid"}],
        [{"text": "#7 ✓ Read it right", "callback_data": "v|20261209|6|7|right_paid"}]])
    inbound.handle(tap("v|20261209|6|4|right_paid", mid=77), now=at("21:00"))
    assert desk["save"] == [{"horse": 4, "verdict": "right_paid"}]
    mid, left = tg["buttons"][-1]
    assert mid == "77" and [r[0]["callback_data"] for r in left] == ["v|20261209|6|7|right_paid"]
    assert outbox.buttons_get(db, key) == left


def test_a_verdict_the_result_contradicts_is_refused(db, tg, monkeypatch):
    def refuse(*a, **k):
        raise review_banker.ReviewError("'right_paid' says it placed; it finished 9th")
    monkeypatch.setattr(review_banker, "save", refuse)
    inbound.handle(tap("v|20261209|6|4|right_paid", mid=77), now=at("21:00"))
    assert "finished 9th" in tg["answer"][-1]


# ── commands ─────────────────────────────────────────────────────────────────
def test_quiet_makes_the_minute_silent_until_it_runs_out(db, tg):
    inbound.handle(say("/quiet 30"), now=at("20:00"))
    assert "Quiet until 20:30" in tg["send"][-1]["text"]
    assert job.quiet_now(db, at("20:10")) is True
    assert job.quiet_now(db, at("20:31")) is False
    inbound.handle(say("/quiet 30"), now=at("20:40"))
    inbound.handle(say("/loud"), now=at("20:41"))
    assert job.quiet_now(db, at("20:42")) is False


def test_race_asks_for_a_number(db, tg):
    inbound.handle(say("/race six"), now=at("20:00"))
    assert "Which race" in tg["send"][-1]["text"]


def test_next_and_race_send_the_call_until_its_pool_shuts(db, tg, monkeypatch):
    """Until 31 Dec 2026 both failed on every race day: a local named `shut` hid the
    function it was meant to call, and no test had asked."""
    from hkrd.query import race_facts
    monkeypatch.setattr(race_facts, "call", lambda conn, date, race_no: {
        "race_date": date, "race_no": race_no, "venue": "HV", "distance": 1200, "race_class": "4",
        "surface": "Turf", "off_time": "20:45", "field_size": 3, "runners": [], "pairs": [],
        "money": {}, "band": None, "watch": []})
    assert inbound.handle(say("/next"), now=at("20:00"))["did"] == "call R6"
    assert "R6" in tg["send"][-1]["text"] and tg["send"][-1]["buttons"]
    assert inbound.handle(say("/race 6"), now=at("20:00"))["did"] == "call R6"
    db.execute("INSERT INTO market_close VALUES (?, 6, ?, 'STOP_SELL')", (DAY, f"{DAY}T20:46:00"))
    inbound.handle(say("/race 6"), now=at("20:47"))
    assert tg["send"][-1]["buttons"] is None
    assert inbound.handle(say("/next"), now=at("20:47"))["did"] == "all run"


def test_status_answers(db, tg):
    inbound.handle(say("/status"), now=at("20:00"))
    assert tg["send"][-1]["text"].startswith("<b>Status</b> 20:00")


def test_an_answer_that_fails_is_recorded_and_not_retried(db, monkeypatch, desk):
    def down(*a, **k):
        raise telegram.TelegramError("answerCallbackQuery: ConnectionError")
    monkeypatch.setattr(telegram, "answer", down)
    out = inbound.handle(tap("x|20261209|6"), now=at("20:30"))
    assert out["handled"] and "error" in out
    row = db.execute("SELECT ok, detail FROM job_runs WHERE job = 'notify_inbound'").fetchone()
    assert row["ok"] == 0 and "ConnectionError" in row["detail"]


def test_circumstances_come_pre_marked_from_the_stewards(db, tg, desk):
    db.execute("INSERT INTO runner_comments (race_date, race_no, horse_no, comment_text, source)"
               " VALUES (?, 6, 4, 'Over the concluding stages was held up for clear running.',"
               " 'incident')", (DAY,))
    inbound.handle(tap("v|20261209|6|4|circumstances", mid=77), now=at("21:00"))
    ask = tg["send"][-1]
    marked = [b["text"] for row in ask["buttons"] for b in row if b["text"].startswith("✓")]
    assert marked == ["✓ Held up"] and "stewards named" in ask["text"]
    held = [b["callback_data"] for row in ask["buttons"] for b in row if b["text"] == "Done"][0]
    inbound.handle(tap(held, mid=120), now=at("21:01"))
    assert desk["save"][-1] == {"horse": 4, "circumstances": ["traffic"]}


def test_the_night_note_is_saved_from_a_reply(db, tg, monkeypatch):
    notes = []
    monkeypatch.setattr(review_banker, "reflect",
                        lambda date, race_no, note, db=None, now=None: notes.append((race_no, note)))
    outbox.prompt_put(db, "500", "night", DAY, 0, None, {})
    inbound.handle(say("Pace held up all night; closers had no chance", reply_to="500"),
                   now=at("23:10"))
    assert notes == [(0, "Pace held up all night; closers had no chance")]
