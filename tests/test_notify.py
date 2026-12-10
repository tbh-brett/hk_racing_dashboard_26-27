"""The race messenger, phase 0 (docs/notify.md): it says what is broken, once.

Under test, each because the easy version is wrong:

  * a job failing for an hour is ONE message, and its key does not move while
    the outage lasts, however long that is;
  * the minute odds capture failing once is HKJC being slow, not a message;
  * "working again" is sent only to someone who was told it broke;
  * the odds capture is late against its OWN cadence: twelve minutes is late
    twenty minutes out and on time two hours out;
  * no tips from the PC is noticed at 18:00 the day before, not at noon;
  * the race-day check goes every race day and buzzes only if something is open;
  * the outbox sends each key once across ticks, never sends late, keeps a
    failure and retries it, and delivers silently overnight;
  * with no channel configured nothing is queued, so switching one on later
    does not send a backlog; Telegram is used when set up, ntfy otherwise;
  * ntfy gets plain text with the first line as its title, a buzz and a
    silent message at different priorities, and never sees the topic in an
    error;
  * every kind of alert has wording, and nothing from a log reaches Telegram
    as markup.
"""
from __future__ import annotations

import datetime as dt

import pytest

from hkrd.jobs import notify as job
from hkrd.notify import compose, ntfy, telegram, transport
from hkrd.query import alerts
from hkrd.store import notify as outbox
from hkrd.store.connect import get_conn, init_db

HK = alerts.HK
TODAY = "2026-12-09"
TOMORROW = "2026-12-10"


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "notify.db"
    monkeypatch.setenv("HKRD_DB", str(path))
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "NTFY_TOPIC",
                 "NTFY_SERVER", "NTFY_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)           # no .env of the real repo is read
    conn = get_conn(path)
    init_db(conn)
    yield conn
    conn.close()


def at(hhmm: str, date: str = TODAY) -> dt.datetime:
    hh, mm = (int(x) for x in hhmm.split(":"))
    return dt.datetime.combine(dt.date.fromisoformat(date), dt.time(hh, mm), tzinfo=HK)


def utc(when: dt.datetime) -> str:
    return when.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat()


def run_row(conn, job_name: str, when: dt.datetime, ok: int | None, detail: str = "") -> None:
    conn.execute("INSERT INTO job_runs (job, started_at, finished_at, ok, detail)"
                 " VALUES (?, ?, ?, ?, ?)",
                 (job_name, utc(when), None if ok is None else utc(when), ok, detail))


def meeting(conn, date: str = TODAY, offs=("18:30", "19:00", "19:30")) -> None:
    for no, off in enumerate(offs, start=1):
        conn.execute("INSERT INTO races (race_date, race_no, venue, distance, off_time)"
                     " VALUES (?, ?, 'HV', 1200, ?)", (date, no, off))
        for h in (1, 2):
            conn.execute("INSERT INTO runners (race_date, race_no, horse_no, horse_name)"
                         " VALUES (?, ?, ?, ?)", (date, no, h, f"HORSE {no}{h}"))


def capture(conn, race_no: int, when: dt.datetime, date: str = TODAY) -> None:
    stamp = when.astimezone(HK).replace(tzinfo=None).isoformat()
    conn.execute("INSERT INTO odds_snapshots (race_date, race_no, horse_no, captured_at,"
                 " win_odds) VALUES (?, ?, 1, ?, 3.5)", (date, race_no, stamp))


def kinds(found) -> list[str]:
    return sorted(a["kind"] for a in found)


# ── jobs ─────────────────────────────────────────────────────────────────────
def test_a_failing_job_is_one_message_whose_key_holds(db):
    run_row(db, "nightly", at("07:00"), 1)
    run_row(db, "nightly", at("13:00"), 0, "1 error(s): SARR: CoerceError")
    first = [a for a in alerts.current(db, now=at("13:05")) if a["kind"] == "job_failed"]
    run_row(db, "nightly", at("19:00"), 0, "still broken")
    later = [a for a in alerts.current(db, now=at("19:05")) if a["kind"] == "job_failed"]
    assert len(first) == len(later) == 1
    assert first[0]["key"] == later[0]["key"]
    assert first[0]["ping"] is True
    assert later[0]["facts"]["failures"] == 2


def test_the_key_holds_after_the_first_failure_leaves_the_window(db):
    run_row(db, "nightly", at("07:00") - dt.timedelta(days=4), 1)
    for days in (3, 2, 1, 0):
        run_row(db, "nightly", at("07:00") - dt.timedelta(days=days), 0)
    keys = {a["key"] for now in (at("07:05"), at("23:00"))
            for a in alerts.current(db, now=now) if a["kind"] == "job_failed"}
    assert keys == {f"job_failed:nightly:{utc(at('07:00') - dt.timedelta(days=3))}"}


def test_one_odds_hiccup_is_not_a_message_three_are(db):
    run_row(db, "scrape_odds", at("17:00"), 0)
    assert "job_failed" not in kinds(alerts.current(db, now=at("17:01")))
    run_row(db, "scrape_odds", at("17:01"), 0)
    run_row(db, "scrape_odds", at("17:02"), 0)
    assert "job_failed" in kinds(alerts.current(db, now=at("17:03")))


def test_a_minor_job_arrives_silently(db):
    run_row(db, "scrape_fixed_odds", at("13:00"), 0, "0 prices")
    (a,) = [a for a in alerts.current(db, now=at("13:05")) if a["kind"] == "job_failed"]
    assert a["ping"] is False


def test_recovery_names_the_failure_it_follows(db):
    run_row(db, "nightly", at("13:00"), 0)
    run_row(db, "nightly", at("19:00"), 1)
    (rec,) = [a for a in alerts.current(db, now=at("19:05")) if a["kind"] == "job_recovered"]
    assert rec["after_key"] == f"job_failed:nightly:{utc(at('13:00'))}"
    assert "job_failed" not in kinds(alerts.current(db, now=at("19:05")))


def test_a_run_never_closed_is_killed_after_three_hours(db):
    run_row(db, "sim_card", at("12:00"), None)
    assert "job_killed" not in kinds(alerts.current(db, now=at("13:00")))
    assert "job_killed" in kinds(alerts.current(db, now=at("15:30")))


def test_history_older_than_a_day_is_not_announced(db):
    run_row(db, "nightly", at("07:00") - dt.timedelta(days=5), 0)
    run_row(db, "sim_card", at("07:00") - dt.timedelta(days=5), None)
    assert alerts.current(db, now=at("07:05")) == []


# ── odds ─────────────────────────────────────────────────────────────────────
def test_odds_late_against_its_own_cadence(db):
    meeting(db)
    capture(db, 1, at("18:00"))
    # 20 minutes out the capture runs every 5; twelve minutes old is late.
    (a,) = [a for a in alerts.current(db, now=at("18:12")) if a["kind"] == "odds_silent"]
    assert a["race_no"] == 1 and a["facts"]["expected_min"] == 5
    # Two minutes old is on time.
    capture(db, 1, at("18:10"))
    assert "odds_silent" not in kinds(alerts.current(db, now=at("18:12")))


def test_odds_are_not_watched_more_than_an_hour_out(db):
    meeting(db)
    assert "odds_silent" not in kinds(alerts.current(db, now=at("17:00")))
    assert "odds_silent" in kinds(alerts.current(db, now=at("17:45")))   # none at all


def test_a_dead_capture_is_one_message_and_its_return_follows_it(db):
    meeting(db)
    capture(db, 1, at("18:00"))
    keys = {a["key"] for t in ("18:12", "18:15", "18:20")
            for a in alerts.current(db, now=at(t)) if a["kind"] == "odds_silent"}
    assert len(keys) == 1
    capture(db, 1, at("18:21"))
    (back,) = [a for a in alerts.current(db, now=at("18:22")) if a["kind"] == "odds_back"]
    assert back["after_key"] in keys


def test_a_closed_race_hands_over_to_the_next(db):
    meeting(db)
    db.execute("INSERT INTO market_close VALUES (?, 1, ?, 'STOP_SELL')",
               (TODAY, f"{TODAY}T18:31:00"))
    capture(db, 2, at("18:31"))
    (a,) = [a for a in alerts.current(db, now=at("18:50")) if a["kind"] == "odds_silent"]
    assert a["race_no"] == 2


# ── tips, the race-day check ─────────────────────────────────────────────────
def test_no_tips_from_the_pc_by_six_the_day_before(db):
    meeting(db, TOMORROW)
    assert "tips_missing" not in kinds(alerts.current(db, now=at("17:00")))
    assert "tips_missing" in kinds(alerts.current(db, now=at("18:05")))
    db.execute("INSERT INTO connections_quote (quote_id, race_date, race_no, role, quote,"
               " source, extracted_by, url, fetched_at) VALUES ('q1', ?, 1, 'trainer', 'x',"
               " 'rtw_interview', 'rule:x', 'u', '2026-12-09T09:30:00Z')", (TOMORROW,))
    assert "tips_missing" not in kinds(alerts.current(db, now=at("18:05")))


def test_racing_and_sports_rows_do_not_count_as_the_pc(db):
    meeting(db, TOMORROW)
    db.execute("INSERT INTO connections_quote (quote_id, race_date, race_no, role, quote,"
               " source, extracted_by, url, fetched_at) VALUES ('q1', ?, 1, 'analyst', 'x',"
               " 'racing_sports', 'rule:x', 'u', '2026-12-09T09:30:00Z')", (TOMORROW,))
    assert "tips_missing" in kinds(alerts.current(db, now=at("18:05")))


def test_race_day_check_is_silent_when_clear_and_buzzes_when_not(db):
    meeting(db)
    assert "raceday_check" not in kinds(alerts.current(db, now=at("15:00")))
    (ok,) = [a for a in alerts.current(db, now=at("15:31")) if a["kind"] == "raceday_check"]
    assert ok["ping"] is False and ok["facts"]["problems"] == []
    run_row(db, "raceday_card", at("15:20"), 0, "R3: timeout")
    (bad,) = [a for a in alerts.current(db, now=at("15:31")) if a["kind"] == "raceday_check"]
    assert bad["ping"] is True and bad["facts"]["problems"] == ["job_failed"]


# ── the job and its outbox ───────────────────────────────────────────────────
@pytest.fixture()
def bot(monkeypatch):
    sent: list[dict] = []
    monkeypatch.setattr(telegram, "configured", lambda: True)

    def send(text, *, ping=True, buttons=None):
        if bot_state["down"]:
            raise telegram.TelegramError("sendMessage: ConnectionError")
        sent.append({"text": text, "ping": ping})
        return len(sent)

    bot_state = {"down": False, "sent": sent}
    monkeypatch.setattr(telegram, "send", send)
    return bot_state


def test_each_message_is_sent_once_across_ticks(db, bot):
    run_row(db, "nightly", at("13:00"), 0, "boom")
    first = job.run(now=at("13:05"))
    again = job.run(now=at("13:06"))
    assert len(first.sent) == 1 and again.sent == [] and len(bot["sent"]) == 1
    assert bot["sent"][0]["ping"] is True


def test_recovery_is_sent_only_after_the_failure_was(db, bot):
    run_row(db, "nightly", at("13:00"), 0)
    run_row(db, "nightly", at("19:00"), 1)
    job.run(now=at("19:05"))                 # the failure was never told
    assert bot["sent"] == []
    run_row(db, "nightly", at("20:00"), 0)
    job.run(now=at("20:05"))
    run_row(db, "nightly", at("21:00"), 1)
    job.run(now=at("21:05"))
    assert [m["ping"] for m in bot["sent"]] == [True, False]
    assert "working again" in bot["sent"][1]["text"]


def test_a_failed_send_is_kept_and_retried(db, bot):
    run_row(db, "nightly", at("13:00"), 0)
    bot["down"] = True
    r = job.run(now=at("13:05"))
    assert r.failed and outbox.recent(db)[0]["status"] == "failed"
    bot["down"] = False
    r = job.run(now=at("13:06"))
    # The retried message goes; so may a note that the messenger itself failed
    # a minute ago, which is the failure check doing its job.
    key = f"job_failed:nightly:{utc(at('13:00'))}"
    assert key in r.sent
    assert {m["key"]: m["status"] for m in outbox.recent(db)}[key] == "sent"


def test_a_message_past_its_time_is_never_sent_late(db, bot):
    meeting(db)
    bot["down"] = True
    job.run(now=at("18:00"))                 # odds silent for R1, cannot send
    bot["down"] = False
    r = job.run(now=at("18:45"))             # R1 went at 18:30; its alert is stale
    assert any(m["kind"] == "odds_silent" and m["status"] == "expired"
               for m in outbox.recent(db))
    assert not any("R1 off" in m["text"] for m in bot["sent"])
    assert r.expired >= 1


def test_overnight_messages_arrive_silently(db, bot):
    run_row(db, "fit_shape", at("04:10"), 0, "LightGBM error")
    job.run(now=at("04:12"))
    assert bot["sent"][0]["ping"] is False


def test_without_a_channel_nothing_is_queued(db):
    run_row(db, "nightly", at("13:00"), 0)
    r = job.run(now=at("13:05"))
    assert r.sent == [] and "no channel configured" in r.skipped
    assert outbox.recent(db) == []


def test_telegram_is_preferred_and_ntfy_stands_in(db, monkeypatch):
    assert transport.active() is None
    monkeypatch.setenv("NTFY_TOPIC", "hkrd-test")
    assert transport.active() is ntfy
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    assert transport.active() is telegram


def test_the_job_sends_through_ntfy_when_that_is_what_is_set_up(db, monkeypatch):
    monkeypatch.setenv("NTFY_TOPIC", "hkrd-test")
    sent = []
    monkeypatch.setattr(ntfy, "send", lambda text, *, ping=True: sent.append(ping) or "abc")
    run_row(db, "nightly", at("13:00"), 0)
    r = job.run(now=at("13:05"))
    assert len(r.sent) == 1 and sent == [True]
    assert outbox.recent(db)[0]["channel"] == "ntfy"


class _Resp:
    def __init__(self, status: int, body: dict):
        self.status_code, self._body = status, body

    def json(self) -> dict:
        return self._body


def test_ntfy_gets_plain_text_a_title_and_a_priority(db, monkeypatch):
    monkeypatch.setenv("NTFY_TOPIC", "hkrd-secret-topic")
    monkeypatch.setenv("NTFY_TOKEN", "tk")
    calls = []

    def post(url, *, json, headers, timeout):
        calls.append({"url": url, "json": json, "headers": headers})
        return _Resp(200, {"id": "m1"})

    monkeypatch.setattr(ntfy.requests, "post", post)
    text = compose.text({"kind": "job_failed", "facts": FACTS["job_failed"]})
    assert ntfy.send(text, ping=True) == "m1"
    ntfy.send(text, ping=False)
    loud, quiet = calls
    assert loud["url"] == "https://ntfy.sh/"
    assert loud["json"]["title"] == "⚠ nightly failed"
    assert "bad <tag> & more" in loud["json"]["message"] and "<code>" not in loud["json"]["message"]
    assert loud["json"]["priority"] == ntfy.PRIORITY_PING
    assert quiet["json"]["priority"] == ntfy.PRIORITY_QUIET
    assert loud["headers"] == {"Authorization": "Bearer tk"}


def test_an_ntfy_refusal_names_the_status_and_never_the_topic(db, monkeypatch):
    monkeypatch.setenv("NTFY_TOPIC", "hkrd-secret-topic")
    monkeypatch.setattr(ntfy.requests, "post",
                        lambda *a, **k: _Resp(429, {"error": "limit reached"}))
    with pytest.raises(ntfy.NtfyError) as caught:
        ntfy.send("x")
    assert "429" in str(caught.value) and "secret" not in str(caught.value)


def test_a_one_line_message_has_no_title():
    assert ntfy.plain("✓ Odds capture is back: R5 captured 20:46.") == (
        "", "✓ Odds capture is back: R5 captured 20:46.")
    assert ntfy.new_topic().startswith("hkrd-") and len(ntfy.new_topic()) > 20


# ── words ────────────────────────────────────────────────────────────────────
FACTS = {
    "job_failed": {"job": "nightly", "failures": 2, "first": "2026-12-09T05:00:00+00:00",
                   "last": "2026-12-09T11:00:00+00:00", "detail": "bad <tag> & more"},
    "job_recovered": {"job": "nightly", "failures": 1, "first": "2026-12-09T05:00:00+00:00",
                      "last": "2026-12-09T05:00:00+00:00", "detail": "",
                      "recovered_at": "2026-12-09T11:00:00+00:00"},
    "job_killed": {"job": "sim_card", "started": "2026-12-09T04:00:00+00:00"},
    "odds_silent": {"race_date": TODAY, "race_no": 5, "off": "20:45", "to_off": 14,
                    "last_capture": "2026-12-09T20:31:00", "age_min": 14,
                    "expected_min": 5},
    "odds_back": {"race_date": TODAY, "race_no": 5, "off": "20:45", "to_off": 9,
                  "last_capture": "2026-12-09T20:36:00", "age_min": 0, "expected_min": 1},
    "results_owed": {"owed": "2026-12-06", "age": "5h", "detail": "0 races"},
    "card_stale": {"age": "13h", "detail": ""},
    "tips_missing": {"race_date": TOMORROW, "venue": "ST", "last_pc_push": None},
    "raceday_check": {"race_date": TODAY, "venue": "HV", "races": 9, "first_off": "18:30",
                      "sources": [{"name": "Card", "mark": "✓", "age": "2h"},
                                  {"name": "Results", "mark": "—", "age": "—"}],
                      "pc_rows": 85, "last_pc_push": "2026-12-08T09:30:00Z",
                      "simulated": 9, "scored": 9, "problems": []},
}


def test_every_kind_has_wording_and_logs_are_not_markup():
    assert set(FACTS) == set(compose.KINDS)
    for kind, facts in FACTS.items():
        text = compose.text({"kind": kind, "facts": facts})
        assert text and len(text) < telegram.MAX_TEXT
    failed = compose.text({"kind": "job_failed", "facts": FACTS["job_failed"]})
    assert "&lt;tag&gt; &amp; more" in failed and "<tag>" not in failed
    check = compose.text({"kind": "raceday_check", "facts": FACTS["raceday_check"]})
    assert "Tue 8 Dec 17:30" in check and "All clear." in check


def test_a_killed_run_followed_by_a_good_one_is_not_news(db):
    run_row(db, "nightly", at("07:00"), None)          # cut off by a restart
    assert "job_killed" in kinds(alerts.current(db, now=at("10:30")))
    run_row(db, "nightly", at("13:00"), 1)
    assert "job_killed" not in kinds(alerts.current(db, now=at("13:30")))


def test_the_messenger_needs_two_failing_minutes(db):
    run_row(db, "notify", at("18:29"), 0, "1 failed")
    assert "job_failed" not in kinds(alerts.current(db, now=at("18:30")))
    run_row(db, "notify", at("18:30"), 0, "1 failed")
    assert "job_failed" in kinds(alerts.current(db, now=at("18:31")))
