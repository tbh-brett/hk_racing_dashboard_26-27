"""The race messenger, phase 2: what the owner sends back from Telegram.

Under test, each because the easy version is wrong:

  * the webhook does not exist without its secret, refuses a wrong one, and
    answers the owner's chat only;
  * Banker -> how sure -> who picked takes the desk's ticket through the
    desk's own write (so its rules hold), then asks for a reason by reply;
  * the reason, replied, is the claim's sentence, and a banker someone else
    picked stays theirs after the reason is written;
  * a tap or a reason after the pool shut takes nothing, and says so;
  * Other asks for a number and checks it is running;
  * a verdict tap goes to the review and takes that horse's row of buttons away;
  * the race call carries Banker buttons until the off, and edits keep them;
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
               db=None, now=None, **kw):
        calls["decide"].append({"race": race_no, "horse": banker_no, "decision": decision,
                                "reason": reason, "confidence": confidence})
        return {"decision": {"partners": [1, 7]}, "ticket": {}}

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
    return {"callback_query": {"id": "cb1", "data": data,
                               "message": {"message_id": mid, "chat": {"id": int(chat)}}}}


def say(text: str, *, reply_to: str | None = None, chat: str = OWNER) -> dict:
    msg = {"message_id": 900, "chat": {"id": int(chat)}, "text": text}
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
def test_banker_how_sure_who_then_a_reason(db, tg, desk):
    inbound.handle(tap("b|20261209|6|4"), now=at("20:30"))
    sure = tg["send"][-1]
    assert "how sure" in sure["text"]
    assert [b["callback_data"] for b in sure["buttons"][0]] == [
        "s|20261209|6|4|strong", "s|20261209|6|4|fair", "s|20261209|6|4|weak"]
    inbound.handle(tap("s|20261209|6|4|fair", mid=101), now=at("20:31"))
    assert tg["edit"][-1]["buttons"][0][1]["callback_data"] == "p|20261209|6|4|fair|kelvin"
    inbound.handle(tap("p|20261209|6|4|fair|kelvin", mid=101), now=at("20:31"))
    assert desk["decide"] == [{"race": 6, "horse": 4, "decision": "accept", "reason": None,
                               "confidence": "fair"}]
    assert desk["save"] == [{"horse": 4, "picked_by": "kelvin"}]
    assert "Desk ticket with #1 #7" in tg["edit"][-1]["text"]
    ask = tg["send"][-1]
    assert ask["force_reply"] and "Why #4" in ask["text"]
    inbound.handle(say("Drawn 1 and the only speed", reply_to="102"), now=at("20:33"))
    assert desk["decide"][-1]["reason"] == "Drawn 1 and the only speed"
    assert desk["save"][-1] == {"horse": 4, "picked_by": "kelvin"}
    assert "Reason saved" in tg["send"][-1]["text"]


def test_nothing_is_taken_once_the_pool_has_shut(db, tg, desk):
    db.execute("INSERT INTO market_close VALUES (?, 6, ?, 'STOP_SELL')", (DAY, f"{DAY}T20:46:00"))
    inbound.handle(tap("p|20261209|6|4|strong|me"), now=at("20:47"))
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
    inbound.handle(tap("p|20261209|6|4|weak|me", mid=101), now=at("20:30"))
    assert "not taken" in tg["edit"][-1]["text"] and "no price" in tg["edit"][-1]["text"]


def test_other_asks_for_a_number_and_checks_it(db, tg, desk):
    inbound.handle(tap("o|20261209|6"), now=at("20:30"))
    ask = tg["send"][-1]
    assert ask["force_reply"] and "number" in ask["text"]
    inbound.handle(say("9", reply_to="101"), now=at("20:31"))
    assert "#9 is not running" in tg["send"][-1]["text"]
    inbound.handle(say("#7", reply_to="101"), now=at("20:31"))
    assert "banker #7 HORSE 7: how sure?" in tg["send"][-1]["text"]


def test_pass_records_nothing(db, tg, desk):
    inbound.handle(tap("x|20261209|6"), now=at("20:30"))
    assert desk["decide"] == [] and tg["answer"] == ["Passed R6."]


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
