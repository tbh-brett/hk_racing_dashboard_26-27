"""tools/extract_threads — Horse Detective's picks, and never its winners.

`threads_posts_20260916.jsonl` is the four posts the Threads feed held on
25 Sep 2026, as `harvest_threads.py` stored them: one pre-race analysis
(13 Sep, R10 #10 金勝名駒, trimmed to its opening sentence) and three
result claims from the 16th.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import extract_threads as threads                            # noqa: E402
from hkrd.ingest.tips_payload import parse                  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture()
def posts(tmp_path) -> list[dict]:
    shutil.copy(FIXTURES / "threads_posts_20260916.jsonl",
                tmp_path / "posts.jsonl")
    return threads.read(tmp_path)


def test_a_post_about_a_winner_is_never_a_pick(posts):
    """The account posts the bets that landed and not the ones that lost."""
    claims = [p for p in posts if p["kind"] == "result_claim"]
    assert len(claims) == 3
    assert not any(threads.is_for(p, "2026-09-16") for p in claims)


def test_a_winner_quoted_under_its_result_is_never_a_pick(posts):
    """2 Dec 2026, 18:52, twelve minutes after race 1: the result with the
    winner's pre-race analysis quoted under it. Its selection line parses,
    but the account quotes only the ones that won."""
    quoted = dict(next(p for p in posts if p["kind"] == "analysis"))
    quoted["text"] = ("黎應揚首次出戰第3🫡 3.8半冷P✅ horsedetective 6h "
                      + quoted["text"])
    assert not threads.is_for(quoted, "2026-09-13")
    from harvest_threads import parse_feed
    item = ("<item><link>https://www.threads.com/@horsedetective/post/X</link>"
            "<description>" + quoted["text"] + "</description>"
            "<pubDate>Wed, 02 Dec 2026 10:52:08 GMT</pubDate></item>")
    assert parse_feed(item)[0]["kind"] == "result_claim"


def test_a_post_for_the_meeting_before_is_left_off_this_card(posts):
    """19 Oct and 21 Oct 2026 were two days apart. A post inside both
    windows goes to the meeting whose runner at that number it names."""
    class _Card:
        def __init__(self, name):
            self.runners = [{"race_no": 10, "horse_no": 10, "name_zh": name}]
    analysis = next(p for p in posts if p["kind"] == "analysis")
    said = analysis["selections"][0]["name_zh"]
    assert threads.selections(posts, "2026-09-13", "x", _Card(said))
    assert threads.selections(posts, "2026-09-13", "x", _Card("另一匹馬")) == []


@pytest.mark.parametrize("meeting, counted", [
    ("2026-09-13", True),     # published 11:49 on race day
    ("2026-09-15", True),     # two days on: still inside the window
    ("2026-09-16", False),    # three days on: the next meeting's, not this
    ("2026-09-12", False),    # the day before it went up
])
def test_a_post_belongs_to_the_meeting_it_went_up_for(posts, meeting, counted):
    analysis = next(p for p in posts if p["kind"] == "analysis")
    assert threads.is_for(analysis, meeting) is counted


def test_the_pick_is_the_number_and_the_name_is_the_checksum(posts):
    got = threads.selections(posts, "2026-09-13", "2026-09-25T04:00:00Z")
    assert len(got) == 1
    pick = got[0]
    assert (pick["race_no"], pick["horse_no"], pick["name_seen"]) == \
        (10, 10, "金勝名駒")
    assert pick["pick_rank"] is None
    assert pick["note"].startswith("[王子] R10 10 金勝名駒")
    assert "#" not in pick["note"]


def test_two_posts_on_one_horse_are_one_pick(posts):
    analysis = next(p for p in posts if p["kind"] == "analysis")
    later = dict(analysis, published="2026-09-13T05:00:00+00:00",
                 text="[王子] R10 10 金勝名駒 later words")
    got = threads.selections([analysis, later], "2026-09-13", "x")
    assert len(got) == 1 and got[0]["note"] == "[王子] R10 10 金勝名駒 later words"


def test_the_picks_pass_the_payload_contract(posts):
    body = {"payload_version": 1, "race_date": "2026-09-13",
            "generated_at": "2026-09-25T04:00:00Z", "extractor": "rule:tips-v1",
            "sources": [threads.SOURCE],
            "selections": threads.selections(posts, "2026-09-13",
                                             "2026-09-25T04:00:00Z")}
    assert parse(json.loads(json.dumps(body))).selections[0]["horse_no"] == 10


# ── the feed's own age ──────────────────────────────────────────────────────

_FEED_HEAD = ("<?xml version='1.0' encoding='utf-8'?><rss version='2.0'>"
              "<channel><title>horsedetective</title>"
              "<lastBuildDate>Mon, 21 Sep 2026 10:09:18 GMT</lastBuildDate>")


def test_the_feed_says_when_it_was_last_built():
    import harvest_threads as harvest
    built = harvest.feed_built(_FEED_HEAD + "<item><pubDate>Wed, 16 Sep 2026 "
                               "13:58:04 GMT</pubDate></item></channel></rss>")
    # The channel's build date, never an item's publish date.
    assert built.isoformat() == "2026-09-21T10:09:18+00:00"
    assert harvest.feed_built("<rss><channel></channel></rss>") is None
