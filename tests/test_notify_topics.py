"""The messenger, 10 Dec 2026: replays on the phone, messages that read in
sections, and the owner's group with one topic a stream.

Under test, each because the easy version is wrong:

  * a replay link is the address the pages play, and a trial without its
    course gets no link rather than another course's horses;
  * Telegram holds a message to its VISIBLE length, so eight ▶ addresses do
    not get a card-out cut, while a really long one is cut with every tag
    closed;
  * the declared book is one line a horse, however many entries it has;
  * a message goes to the conversation it answers, a scheduled one to its
    topic, and a reference names its chat once it is not the private one;
  * the owner is known by who SENT a message, so his group works and anyone
    else in it is ignored; a group he never set up is ignored but for /setup;
  * /setup makes the topics once, finds them again on a second run, and
    /setup private sends everything back.
"""
from __future__ import annotations

import datetime as dt

import pytest

from hkrd.jobs import notify as job, notify_inbound as inbound, notify_topics
from hkrd.notify import compose_brief, fit, links, telegram, visible
from hkrd.notify.topics import TOPICS, topic_for
from hkrd.query import replays
from hkrd.store import notify as outbox
from hkrd.store.connect import get_conn, init_db

OWNER = "876"
GROUP = "-1001234"
HK = dt.timezone(dt.timedelta(hours=8))
NOW = dt.datetime(2026, 12, 10, 12, 0, tzinfo=HK)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    monkeypatch.setenv("HKRD_DB", str(path))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", OWNER)
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "s")
    monkeypatch.chdir(tmp_path)
    conn = get_conn(path)
    init_db(conn)
    yield conn
    conn.close()


@pytest.fixture()
def api(monkeypatch):
    """Telegram's API itself faked, so the transport's own routing is tested."""
    calls: list[tuple[str, dict]] = []

    def call(method, payload):
        calls.append((method, payload))
        if method == "sendMessage":
            return {"message_id": 10 + len(calls), "chat": {"id": int(payload["chat_id"])}}
        if method == "createForumTopic":
            return {"message_thread_id": 100 + len(calls)}
        return True

    monkeypatch.setattr(telegram, "_call", call)
    return calls


# ── replays ──────────────────────────────────────────────────────────────────
def test_replay_links_are_the_ones_the_pages_play():
    assert replays.race_replay("2026-12-09", 8) == (
        "https://racing.hkjc.com/contentAsset/videoplayer_v4/video-player-iframe_v4.html"
        "?type=replay-full&date=20261209&no=08&lang=eng&noPTbar=false&noLeading=false"
        "&videoParam=P")
    url = replays.trial_replay("2026-12-08", 3, "ST")
    assert "type=brts&date=20261208&rc=st&no=03" in url and "Date=2026/12/08" in url
    assert replays.trial_replay("2026-12-08", 3, None) is None    # no course, no guess


def test_the_phone_shows_a_short_address_the_dashboard_forwards():
    """11 Dec: a ▶ hiding its address made Telegram ask "Open link?" every time.
    The address is shown now, short, and the dashboard forwards it to HKJC."""
    assert links.race_replay("2026-12-09", 8) == "hkrd.fly.dev/v/20261209-8"
    assert links.trial_replay("2026-12-08", 3, "ST") == "hkrd.fly.dev/v/20261208-st3"
    assert links.trial_replay("2026-12-08", 3, None) is None
    assert links.play(links.race_replay("2026-12-09", 8)) == " ▶ hkrd.fly.dev/v/20261209-8"
    assert links.play(None) == "" and links.below(None) == ""
    assert replays.resolve("20261209-8") == replays.race_replay("2026-12-09", 8)
    assert replays.resolve("20261208-st3") == replays.trial_replay("2026-12-08", 3, "ST")
    for bad in ("20261340-1", "20261209", "2026-12-09-8", "20261208-xx3", "../etc"):
        assert replays.resolve(bad) is None, bad


def test_the_short_address_forwards_without_a_session(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from hkrd.api.app import app
    client = TestClient(app, follow_redirects=False)
    r = client.get("/v/20261123-ch8")
    assert r.status_code == 302 and r.headers["location"] == replays.trial_replay(
        "2026-11-23", 8, "CH")
    bad = client.get("/v/20261340-1")
    assert bad.status_code == 404 and "not a replay" in bad.json()["detail"]


def test_length_is_what_telegram_counts():
    url = replays.race_replay("2026-12-09", 1)
    text = "\n".join(f'<b>R{n}</b> a line <a href="{url}">▶</a>' for n in range(30))
    assert len(text) > 4096 and visible(text) < 400
    assert fit(text) == text                                       # link addresses are free
    assert visible("🏇 &amp;") == 4                                # an emoji is two
    long = "<b>x</b>\n<blockquote expandable>" + "\n".join(
        f"line {n} with words" for n in range(400)) + "</blockquote>"
    cut = fit(long)
    assert visible(cut) <= 4096 and cut.count("<blockquote") == cut.count("</blockquote>")


def test_the_declared_book_is_grouped_and_one_line_a_horse():
    book = [{"race_no": 1, "horse_no": 4, "horse_name": "CALL ME SPARKLE", "state": "Ran well",
             "state_key": "RAN_WELL", "mark": "🟩", "origin": "owner", "both": False},
            {"race_no": 2, "horse_no": 1, "horse_name": "FORERUNNER", "state": "New",
             "state_key": "NEW", "mark": "🟦", "origin": "system", "both": False},
            {"race_no": 3, "horse_no": 7, "horse_name": "WILLIE OPPA", "state": "New",
             "state_key": "NEW", "mark": "🟦", "origin": "owner", "both": False}]
    text = compose_brief.card_out({"race_date": "2026-12-13", "venue": "ST", "races": [],
                                   "book": book, "watch": []})
    assert text.count("CALL ME SPARKLE") == 1
    assert "1 ran well · 2 new" in text
    assert "<b>🟦 New, yours</b> (1)\nR3 #7 WILLIE OPPA" in text
    assert "<b>🤖 New, auto-book</b> (1)\nR2 #1 FORERUNNER" in text
    assert text.index("Ran well</b>") < text.index("New, yours")


# ── the transport: where a message goes ──────────────────────────────────────
def test_a_message_goes_to_its_conversation_and_is_named_by_chat(env, api):
    assert telegram.send("private") == "11"                        # the old form, unchanged
    assert api[-1][1]["chat_id"] == OWNER and "message_thread_id" not in api[-1][1]
    with telegram.conversation(GROUP, 5):
        ref = telegram.send("in the topic", reply_to=40)
        telegram.edit(40, "edited")
    sent = api[1][1]
    assert ref == f"{GROUP}/12"
    assert sent["chat_id"] == GROUP and sent["message_thread_id"] == 5
    assert sent["reply_parameters"] == {"message_id": 40, "allow_sending_without_reply": True}
    assert api[2][1]["chat_id"] == GROUP and api[2][1]["message_id"] == 40
    # Outside any conversation a reference says its own chat; a bare one is private.
    telegram.edit(f"{GROUP}/12", "again")
    telegram.edit("9", "old row")
    assert (api[3][1]["chat_id"], api[3][1]["message_id"]) == (GROUP, 12)
    assert (api[4][1]["chat_id"], api[4][1]["message_id"]) == (OWNER, 9)
    telegram.send("routed", to=(GROUP, 7))
    assert api[5][1]["chat_id"] == GROUP and api[5][1]["message_thread_id"] == 7


def test_each_kind_has_its_topic():
    assert {topic_for(k) for k in ("race_call", "answer_nudge", "result", "night")} == {"race"}
    assert topic_for("card_out") == topic_for("eve_race") == "brief"
    assert topic_for("trials_book") == topic_for("book_declared") == "book"
    assert topic_for("job_failed") == topic_for("raceday_check") == "system"
    assert all(len(t.name) <= 128 for t in TOPICS.values())


# ── the owner's group ────────────────────────────────────────────────────────
def _say(text: str, *, chat: str = GROUP, sender: str = OWNER, forum: bool = True,
         thread: int | None = None) -> dict:
    msg = {"message_id": 70, "text": text, "from": {"id": int(sender)},
           "chat": {"id": int(chat), "type": "private" if chat == OWNER else "supergroup",
                    "is_forum": forum}}
    if thread:
        msg.update(message_thread_id=thread, is_topic_message=True)
    return {"message": msg}


def test_setup_makes_the_topics_once_and_private_undoes_it(env, api):
    out = inbound.handle(_say("/setup@hkrd_brief_bot"), now=NOW)
    assert out["handled"] and out["did"] == f"setup: {len(TOPICS)} topics in {GROUP}"
    made = [p for m, p in api if m == "createForumTopic"]
    assert [p["name"] for p in made] == [t.name for t in TOPICS.values()]
    assert notify_topics.group(env) == GROUP
    to = notify_topics.where(env, "result")
    assert to[0] == GROUP and to[1] is not None
    # Each topic was told what it is for, in it.
    threads = {p.get("message_thread_id") for m, p in api if m == "sendMessage"}
    assert len(threads - {None}) == len(TOPICS)
    # Again: the same threads, nothing made twice.
    api.clear()
    inbound.handle(_say("/setup"), now=NOW)
    assert not [m for m, _ in api if m == "createForumTopic"]
    assert notify_topics.where(env, "result") == to
    inbound.handle(_say("/setup private", thread=to[1]), now=NOW)
    assert notify_topics.group(env) is None and notify_topics.where(env, "result") is None


def test_setup_says_what_is_missing(env, api, monkeypatch):
    out = inbound.handle(_say("/setup", forum=False), now=NOW)
    assert out["did"] == "setup: topics off" and notify_topics.group(env) is None

    def no_rights(chat, name, color):
        raise telegram.TelegramError("createForumTopic: 400 not enough rights")

    monkeypatch.setattr(telegram, "create_topic", no_rights)
    out = inbound.handle(_say("/setup"), now=NOW)
    assert out["did"].startswith("setup: createForumTopic") and notify_topics.group(env) is None
    assert "admin" in api[-1][1]["text"]
    out = inbound.handle(_say("/setup", chat=OWNER), now=NOW)
    assert out["did"] == "setup: asked in private" and "Topics" in api[-1][1]["text"]


def test_only_the_owner_and_only_his_chats(env, api):
    assert inbound.handle(_say("/help", sender="555"), now=NOW)["why"] == "not the owner"
    # His, but a group never set up: ignored, unless it is /setup.
    assert inbound.handle(_say("/help"), now=NOW)["why"] == "not the owner's chat"
    inbound.handle(_say("/setup"), now=NOW)
    api.clear()
    out = inbound.handle(_say("/help", thread=103), now=NOW)
    assert out["handled"] and out["did"] == "help"
    assert api[-1][1]["chat_id"] == GROUP and api[-1][1]["message_thread_id"] == 103
    assert inbound.handle(_say("/help", chat=OWNER), now=NOW)["handled"]
    assert api[-1][1]["chat_id"] == OWNER


def test_a_reply_in_the_group_finds_its_question(env, api, monkeypatch):
    inbound.handle(_say("/setup"), now=NOW)
    with telegram.conversation(GROUP, 103):
        asked = telegram.send("✎ reply with your note", force_reply=True)
    outbox.prompt_put(env, asked, "trial_note", "2026-12-08", 3, None,
                      {"horse_name": "CLASS"}, at="2026-12-10T04:00:00+00:00")
    env.commit()
    got = []
    monkeypatch.setattr(inbound, "_reply", lambda conn, msg, prompt, db, now:
                        got.append(prompt["message_id"]) or "trial note saved")
    upd = _say("Drew away, never asked", thread=103)
    upd["message"]["reply_to_message"] = {"message_id": int(asked.split("/")[1]),
                                          "chat": {"id": int(GROUP)}}
    assert inbound.handle(upd, now=NOW)["did"] == "trial note saved"
    assert got == [asked] and asked.startswith(f"{GROUP}/")


def test_the_minute_job_sends_each_message_to_its_topic(env, monkeypatch):
    inbound_api: list = []
    monkeypatch.setattr(telegram, "_call", lambda m, p: inbound_api.append((m, p)) or (
        {"message_thread_id": 100 + len(inbound_api)} if m == "createForumTopic"
        else {"message_id": 1, "chat": {"id": int(p["chat_id"])}}))
    inbound.handle(_say("/setup"), now=NOW)
    sent = []
    monkeypatch.setattr(telegram, "configured", lambda: True)
    monkeypatch.setattr(telegram, "send", lambda text, **kw: sent.append(kw) or "1")
    monkeypatch.setattr(job.alerts_q, "current", lambda conn, now: [{
        "key": "job_failed:nightly:x", "kind": "job_failed", "ping": True,
        "expires_at": "2026-12-11T00:00:00+00:00", "race_date": None, "race_no": None,
        "job": "nightly",
        "detail": "boom", "streak": 1}])
    monkeypatch.setattr(job.compose, "text", lambda a: "nightly failed")
    monkeypatch.setattr(job.notify_meeting, "plan", lambda conn, now, quiet:
                        job.notify_race.RaceTick())
    monkeypatch.setattr(job.notify_race, "plan", lambda conn, now, quiet:
                        job.notify_race.RaceTick())
    report = job.run(now=NOW)
    assert report.sent == ["job_failed:nightly:x"]
    assert sent[0]["to"] == notify_topics.where(env, "job_failed")
    assert sent[0]["to"][1] == int(outbox.pref_get(env, f"tg_topic:{GROUP}:system"))
