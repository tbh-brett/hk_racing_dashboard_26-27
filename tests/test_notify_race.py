"""The race messenger, phase 1 (docs/proposal-messenger.md): every race called
at T-20 and settled when its placings land, on the phone.

Under test, each because the easy version is wrong:

  * a race call is due at T-20, not before, and never once its pool has shut;
    a call queued but unsent when the pool shuts is expired, not sent late;
  * the call is edited -- never re-sent -- with the late money from T-10, and
    stamped OFF and closed when the pool shuts;
  * a field that changes after the call is ONE change message, and the call
    is rebuilt so its edits show the new field;
  * the late money is shown in the call and never buzzes;
  * a result goes when the placings are stored, and is edited when HKJC's
    incident lines arrive after it;
  * the night summary waits for every race;
  * a channel that cannot edit (ntfy) gets the calls and results, no edits;
  * the results job from cron leaves a race alone three hours after its pool
    shut, so a void race is not asked about until midnight;
  * the words: a table a phone can show, markup escaped, records beside tiers.
"""
from __future__ import annotations

import datetime as dt
import types

import pytest

from hkrd.jobs import fetch_run_races, notify as job
from hkrd.notify import compose_race, transport
from hkrd.query import race_calls, race_facts
from hkrd.store import notify as outbox
from hkrd.store.connect import get_conn, init_db

HK = race_calls.HK
DAY = "2026-12-09"


@pytest.fixture(autouse=True)
def _no_alerts(monkeypatch):
    """Phase 0's failure checks have their own tests (test_notify.py); here a
    race day with no odds captured would otherwise add its own messages."""
    monkeypatch.setattr(job.alerts_q, "current", lambda conn, *, now: [])
    # And phase 3's messages around the meeting (test_notify_meeting.py): a
    # race day at 18:10 is also inside the race morning's window.
    from hkrd.jobs.notify_race import RaceTick
    monkeypatch.setattr(job.notify_meeting, "plan", lambda conn, *, now, quiet: RaceTick())


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "race.db"
    monkeypatch.setenv("HKRD_DB", str(path))
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "NTFY_TOPIC",
                 "TELEGRAM_WEBHOOK_SECRET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    conn = get_conn(path)
    init_db(conn)
    for no, off in ((1, "18:30"), (2, "19:00")):
        conn.execute("INSERT INTO races (race_date, race_no, venue, distance, off_time)"
                     " VALUES (?, ?, 'HV', 1200, ?)", (DAY, no, off))
        for h, rider in ((1, "Z Purton"), (2, "H Bowman"), (3, "K Teetan")):
            conn.execute("INSERT INTO runners (race_date, race_no, horse_no, horse_name, jockey)"
                         " VALUES (?, ?, ?, ?, ?)", (DAY, no, h, f"HORSE {no}{h}", rider))
    yield conn
    conn.close()


def at(hhmm: str) -> dt.datetime:
    hh, mm = (int(x) for x in hhmm.split(":"))
    return dt.datetime.combine(dt.date.fromisoformat(DAY), dt.time(hh, mm), tzinfo=HK)


def close(conn, race_no: int, hhmm: str) -> None:
    conn.execute("INSERT INTO market_close VALUES (?, ?, ?, 'STOP_SELL')",
                 (DAY, race_no, f"{DAY}T{hhmm}:00"))


def placings(conn, race_no: int) -> None:
    for h, place in ((1, 2), (2, 1), (3, 3)):
        conn.execute("UPDATE runners SET place = ? WHERE race_date = ? AND race_no = ?"
                     " AND horse_no = ?", (place, DAY, race_no, h))


@pytest.fixture()
def facts(monkeypatch):
    """Fixture facts in place of the Race Day card, which needs a whole archive."""
    def call(conn, date, race_no):
        return {"race_date": date, "race_no": race_no, "venue": "HV", "distance": 1200,
                "race_class": "4", "surface": "Turf", "off_time": "18:30" if race_no == 1 else "19:00",
                "field_size": 3, "runners": [], "pairs": [], "money": {}, "band": None,
                "watch": [],
                "context": {"field": race_calls.field(conn, date, race_no), "interest": [1, 2],
                            "names": {"1": "ONE", "2": "TWO", "3": "THREE"},
                            "why": {"1": "Screen 1", "2": "book New"}, "prices": {}}}

    def result(conn, date, race_no):
        n = conn.execute("SELECT count(*) FROM runner_comments WHERE race_date = ? AND"
                         " race_no = ? AND source = 'incident'", (date, race_no)).fetchone()[0]
        return {"race_date": date, "race_no": race_no, "venue": "HV", "second": None,
                "runners": [], "context": {"interest": [1], "incidents": n},
                "_incidents": n}

    monkeypatch.setattr(race_facts, "call", call)
    monkeypatch.setattr(race_facts, "result", result)
    monkeypatch.setattr(race_facts, "night", lambda conn, date: {
        "race_date": date, "venue": "HV", "races": 2, "winners": [],
        "groups": {k: {"runs": 0, "won": 0, "placed": 0, "exp_won": 0, "exp_placed": 0}
                   for k in ("book", "screen", "top")}})
    monkeypatch.setattr(compose_race, "result",
                        lambda f, link=True: f"R{f['race_no']} result · {f['_incidents']} incidents")
    monkeypatch.setattr(race_calls, "late_moves", lambda *a, **k: moves["now"])
    moves = {"now": []}
    return moves


@pytest.fixture()
def phone(monkeypatch):
    log = {"send": [], "edit": []}
    tg = types.ModuleType("hkrd.notify.telegram")

    def send(text, *, ping=True, buttons=None):
        log["send"].append({"text": text, "ping": ping, "buttons": buttons})
        return str(len(log["send"]))

    tg.send = send
    tg.edit = lambda mid, text, buttons=None: log["edit"].append({"id": mid, "text": text, "buttons": buttons})
    monkeypatch.setattr(transport, "active", lambda: tg)
    return log


def kinds(log) -> list[str]:
    return [m["text"].split("\n")[0] for m in log["send"]]


def test_a_call_goes_at_t_minus_20_and_not_before(db, facts, phone):
    job.run(now=at("18:09"))
    assert phone["send"] == []
    job.run(now=at("18:10"))
    job.run(now=at("18:11"))
    assert len(phone["send"]) == 1 and "R1" in phone["send"][0]["text"]
    assert phone["send"][0]["ping"] is True


def test_no_call_once_the_pool_has_shut_and_an_unsent_one_expires(db, facts, monkeypatch):
    sent = []
    tg = types.ModuleType("hkrd.notify.telegram")
    tg.edit = lambda *a: None

    def down(text, *, ping=True, buttons=None):
        from hkrd.notify import SendError
        raise SendError("sendMessage: ConnectionError")

    tg.send = down
    monkeypatch.setattr(transport, "active", lambda: tg)
    job.run(now=at("18:12"))                          # queued, cannot send
    close(db, 1, "18:31")
    tg.send = lambda text, *, ping=True, buttons=None: sent.append(text) or "1"
    job.run(now=at("18:32"))
    assert not any("R1" in t for t in sent)
    assert outbox.recent(db, 50)[-1]["status"] == "expired" or any(
        m["key"] == f"race_call:{DAY}:R1" and m["status"] == "expired" for m in outbox.recent(db, 50))


def test_late_money_edits_the_call_and_the_off_closes_it(db, facts, phone):
    job.run(now=at("18:10"))
    job.run(now=at("18:15"))
    assert phone["edit"] == []                        # nothing to add before T-10
    facts["now"] = [{"horse_no": 2, "from": 5.0, "now": 4.6, "pct": -8.0, "direction": "shortened"}]
    job.run(now=at("18:21"))
    assert len(phone["edit"]) == 1 and "Last 10 min" in phone["edit"][0]["text"]
    job.run(now=at("18:22"))                          # same text: no second edit
    assert len(phone["edit"]) == 1
    close(db, 1, "18:31")
    job.run(now=at("18:31"))
    assert "Off 18:31" in phone["edit"][-1]["text"]
    n = len(phone["edit"])
    job.run(now=at("18:32"))
    assert len(phone["edit"]) == n                    # closed: never edited again
    assert len([m for m in phone["send"] if "R1" in m["text"]]) == 1


def test_late_money_never_buzzes_however_big(db, facts, phone):
    # 88% of races since 1 Oct had a top-four horse move 25% in the last ten
    # minutes: a buzz for it would fire in most races and say nothing.
    job.run(now=at("18:10"))
    facts["now"] = [{"horse_no": 2, "from": 8.0, "now": 3.0, "pct": -62.5, "direction": "shortened"}]
    job.run(now=at("18:22"))
    job.run(now=at("18:24"))
    assert len(phone["send"]) == 1
    assert "-62% ▲ backed" in phone["edit"][-1]["text"]


def test_a_changed_field_is_one_message_and_rebuilds_the_call(db, facts, phone):
    job.run(now=at("18:10"))
    db.execute("UPDATE runners SET place_code = 'WV' WHERE race_date = ? AND race_no = 1"
               " AND horse_no = 3", (DAY,))
    db.execute("UPDATE runners SET jockey = 'A Badel' WHERE race_date = ? AND race_no = 1"
               " AND horse_no = 1", (DAY,))
    job.run(now=at("18:12"))
    job.run(now=at("18:13"))
    changes = [m for m in phone["send"] if "changed" in m["text"]]
    assert len(changes) == 1
    assert "#3 HORSE 13 withdrawn" in changes[0]["text"]
    assert "rider Z Purton → A Badel" in changes[0]["text"]
    live = [r for r in outbox.live_open(db, DAY) if r["kind"] == "race_call"][0]
    assert [3, "HORSE 13", "K Teetan"] not in live["context"]["field"]


def test_a_result_goes_on_placings_and_is_edited_when_incidents_arrive(db, facts, phone):
    close(db, 1, "18:31")
    job.run(now=at("18:33"))
    assert not any("result" in m["text"] for m in phone["send"])
    placings(db, 1)
    job.run(now=at("18:36"))
    (res,) = [m for m in phone["send"] if "result" in m["text"]]
    assert res["ping"] and "0 incidents" in res["text"]
    db.execute("INSERT INTO runner_comments (race_date, race_no, horse_no, comment_text, source)"
               " VALUES (?, 1, 1, 'Slow to begin.', 'incident')", (DAY,))
    job.run(now=at("18:40"))
    assert phone["edit"][-1]["text"] == "R1 result · 1 incidents"


def test_the_night_summary_waits_for_every_race(db, facts, phone):
    close(db, 1, "18:31")
    placings(db, 1)
    job.run(now=at("18:40"))
    assert not any("races run" in m["text"] for m in phone["send"])
    close(db, 2, "19:01")
    placings(db, 2)
    job.run(now=at("19:06"))
    job.run(now=at("19:07"))
    assert len([m for m in phone["send"] if "races run" in m["text"]]) == 1


def test_ntfy_gets_calls_and_results_but_no_edits(db, facts, monkeypatch):
    sent = []
    nt = types.ModuleType("hkrd.notify.ntfy")
    nt.send = lambda text, *, ping=True: sent.append(text) or "x"
    monkeypatch.setattr(transport, "active", lambda: nt)
    job.run(now=at("18:10"))
    facts["now"] = [{"horse_no": 2, "from": 5.0, "now": 4.6, "pct": -8.0, "direction": "shortened"}]
    r = job.run(now=at("18:21"))
    assert len(sent) == 1 and r.edited == []
    assert all(row["closed"] for row in db.execute("SELECT closed FROM notify_live"))


def test_a_message_that_cannot_be_built_fails_the_run_not_the_others(db, facts, phone, monkeypatch):
    def broken(conn, date, race_no):
        raise KeyError("model")
    monkeypatch.setattr(race_facts, "call", broken)
    r = job.run(now=at("18:10"))
    assert r.errors and "race_call" in r.errors[0]
    row = db.execute("SELECT ok FROM job_runs WHERE job = 'notify'").fetchone()
    assert row["ok"] == 0


def test_the_results_job_leaves_a_long_shut_race_alone(db, monkeypatch):
    asked = []
    monkeypatch.setattr(fetch_run_races.results_ingest, "fetch_race",
                        lambda date, venue, no, session=None: asked.append(no) or {"runners": []})
    close(db, 1, "15:00")
    close(db, 2, "18:58")
    fetch_run_races.fetch(DAY, closed_since=f"{DAY}T16:00:00")
    assert asked == [2]
    asked.clear()
    fetch_run_races.fetch(DAY)
    assert asked == [1, 2]


# ── words ────────────────────────────────────────────────────────────────────
def _runner(no, **kw):
    base = {"horse_no": no, "horse_name": f"HORSE <{no}>", "jockey": "Z Purton",
            "win_odds": 4.5, "place_odds": 1.8, "win_pct": 18.0, "market_rank": 1,
            "model_pct": 21.0, "model_place_pct": 52.0, "pool_place_pct": 45.0,
            "place_gap": 7.0, "screen_rank": None, "book": None, "said": []}
    base.update(kw)
    return base


def test_a_call_reads_on_a_phone():
    book = {"entry_id": "bb_1", "origin": "owner", "state": "RAN_WELL", "state_label": "Ran well",
            "mark": "🟩", "tier": "Trial note", "action": "consider", "note": True,
            "record": {"label": "since 7 Oct", "won": 10, "runs": 89, "expected": 10.0}}
    f = {"race_date": DAY, "race_no": 6, "venue": "HV", "distance": 1650, "race_class": "3",
         "surface": "Turf", "off_time": "20:45", "field_size": 12,
         "runners": [_runner(4, screen_rank=1, book=book, said=["trainer interview (positive)"]),
                     _runner(11, screen_rank=2, win_odds=21.0)],
         "pairs": [{"horse_nos": [4, 11], "prob": 14.2}],
         "money": {"WIN": 388000.0, "QPL": 612000.0}, "band": "open",
         "watch": [{"horse_no": 11, "horse_name": "X", "trial_date": "2026-12-05", "band": "POSITIVE",
                    "trial_no": 3, "venue": "ST"}]}
    f["runners"][0]["last_run"] = {"race_date": "2026-11-29", "race_no": 5, "horse_no": 4}
    text = compose_race.call(f)
    assert "HORSE &lt;4&gt;" in text and "<4>" not in text
    assert "10/89 won v 10.0 since 7 Oct" in text
    assert "<b>Gap</b> #4 place: pool 45% v model 52%" in text
    assert "#11 X · positive 05/12, no note" in text
    table = text.split("<pre>")[1].split("</pre>")[0].splitlines()
    assert max(len(line) for line in table) <= 30
    assert "$" not in text.split("Money")[0]          # no money but pool sizes
    # The book horse's last run and the trial each carry a replay; the detail
    # (said, trials, money) sits in one collapsed block under the numbers.
    # Shown, not hidden: Telegram opens a link that shows its address at once.
    assert "\n   ▶ last run hkrd.fly.dev/v/20261129-5" in text
    assert "▶ hkrd.fly.dev/v/20261205-st3" in text and "<a href" not in text.rsplit("\n", 1)[0]
    assert text.count("<blockquote expandable>") == 1
    assert text.index("📊") < text.index("<blockquote expandable>") < text.index("💬")


def test_a_call_names_the_horses_he_said_yes_to():
    f = {"race_date": DAY, "race_no": 6, "venue": "HV", "distance": 1650, "race_class": "3",
         "surface": "Turf", "off_time": "20:45", "field_size": 12, "pairs": [], "money": {},
         "band": None, "watch": [], "runners": [_runner(4, screen_rank=1)]}
    assert "You said YES" not in compose_race.call(f)
    text = compose_race.call({**f, "yes": [
        {"horse_no": 4, "horse_name": "FOUR & CO", "bet": True},
        {"horse_no": 9, "horse_name": "NINE", "bet": False}]})
    assert "✅ <b>You said YES</b>: #4 FOUR &amp; CO (a bet), #9 NINE\n" in text


def test_the_night_says_how_his_yeses_ran():
    group = {"runs": 0, "won": 0, "placed": 0, "exp_won": 0.0, "exp_placed": 0.0}
    night = {"race_date": DAY, "venue": "HV", "races": 9, "winners": [], "to_review": [],
             "groups": {k: group for k in ("book", "screen", "top")}}
    assert "You said YES" not in compose_race.night({**night, "yes": []})
    text = compose_race.night({**night, "yes": [
        {"race_no": 2, "horse_no": 5, "horse_name": "TWO", "place": 1, "placed": True, "bet": True},
        {"race_no": 4, "horse_no": 1, "horse_name": "FOUR", "place": 3, "placed": False, "bet": False},
        {"race_no": 7, "horse_no": 3, "horse_name": "SEVEN", "place": 11, "placed": False, "bet": True},
        {"race_no": 8, "horse_no": 3, "horse_name": "EIGHT", "place": None, "placed": False, "bet": False}]})
    assert "✅ <b>You said YES to 4</b>: 1 placed" in text
    assert "R2 #5 TWO: won ✓ · a bet" in text
    assert "R4 #1 FOUR: 3rd\n" in text                    # third of six is not a place
    assert "R7 #3 SEVEN: 11th · a bet" in text and "R8 #3 EIGHT: no placing" in text


def test_a_result_names_the_book_and_drops_routine_incidents():
    f = {"race_date": DAY, "race_no": 6, "venue": "HV",
         "runners": [
             {"horse_no": 2, "horse_name": "TWO", "place": 1, "win_odds": 3.4, "screen_rank": 1,
              "book": None, "state_after": None, "incident": "Sent for sampling post-race."},
             {"horse_no": 4, "horse_name": "FOUR", "place": 2, "win_odds": 6.1, "screen_rank": None,
              "book": {"mark": "🟩", "state_label": "Ran well", "tier": "Trial note"},
              "state_after": {"label": "Ran well", "mark": "🟩"}, "incident": "Slow to begin."}],
         "second": {"race_no": 7, "runners": [{"horse_no": 3, "implied_pct": 24.0, "win_pct": 21.0}]},
         "context": {"interest": [4], "incidents": 2}}
    text = compose_race.result(f)
    assert "<b>2</b> #4 FOUR 6.1 · 🟩 Ran well" in text
    assert "#4: Slow to begin." in text and "sampling" not in text
    assert text.splitlines()[1] == "▶ replay hkrd.fly.dev/v/20261209-6"
    assert "R7 as the double pool priced it: #3 24%" in text


def test_no_buttons_until_the_webhook_is_set_up(db, facts, phone):
    job.run(now=at("18:10"))
    assert phone["send"][0]["buttons"] is None


def test_the_call_keeps_its_banker_button_until_the_off(db, facts, phone, monkeypatch):
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "s")
    job.run(now=at("18:10"))
    taps = [b["callback_data"] for row in phone["send"][0]["buttons"] for b in row]
    assert taps == [f"w|{DAY.replace('-', '')}|1"]        # one, which offers and does not ask
    facts["now"] = [{"horse_no": 2, "from": 5.0, "now": 4.6, "pct": -8.0, "direction": "shortened"}]
    job.run(now=at("18:21"))
    assert phone["edit"][-1]["buttons"] == phone["send"][0]["buttons"]
    close(db, 1, "18:31")
    job.run(now=at("18:31"))
    assert phone["edit"][-1]["buttons"] is None


def test_no_race_is_asked_about(db, facts, phone, monkeypatch):
    """68 races were asked "Banker or Pass?" at T-15 and 5 were answered. The horses he
    would back are asked for once, the evening before (test_notify_picks.py)."""
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "s")
    for hhmm in ("18:10", "18:14", "18:15", "18:16", "18:25"):
        job.run(now=at(hhmm))
    assert len(phone["send"]) == 1
    assert "Pass" not in str(phone["send"][0]["buttons"])


def test_an_edit_that_fails_does_not_fail_the_run(db, facts, monkeypatch):
    from hkrd.notify import SendError
    tg = types.ModuleType("hkrd.notify.telegram")
    tg.send = lambda text, *, ping=True, buttons=None: "1"

    def edit(mid, text, buttons=None):
        raise SendError("editMessageText: ReadTimeout")

    tg.edit = edit
    monkeypatch.setattr(transport, "active", lambda: tg)
    job.run(now=at("18:10"))
    facts["now"] = [{"horse_no": 2, "from": 5.0, "now": 4.6, "pct": -8.0, "direction": "shortened"}]
    r = job.run(now=at("18:21"))
    assert r.failed == [] and r.edit_errors and "ReadTimeout" in r.edit_errors[0]
    row = db.execute("SELECT ok, detail FROM job_runs WHERE job = 'notify'"
                     " ORDER BY started_at DESC LIMIT 1").fetchone()
    assert row["ok"] == 1 and "ReadTimeout" in row["detail"]
