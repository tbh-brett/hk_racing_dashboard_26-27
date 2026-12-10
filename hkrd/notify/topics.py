"""The owner's group: one topic a kind of message, each muted or loud on its own.

Asked for on 10 Dec 2026: "a separate bot/message ... perhaps one for updates,
another for my inputs". A second bot was the obvious reading and the wrong one:
a button answers only the bot that sent it, so an inputs bot could never take
the Banker, verdict, ✎ or 📓 taps that are most of what he sends. One bot in a
private group with Topics splits the streams instead, and every tap still works.

Pure: which topic a message kind belongs to, and what each topic is called.
Where a topic lives (the group, its thread ids) is kept by `jobs/notify_topics`.
"""
from __future__ import annotations

from dataclasses import dataclass

__all__ = ["Topic", "TOPICS", "topic_for"]


@dataclass(frozen=True)
class Topic:
    name: str
    about: str
    color: int          # one of the six colours Telegram allows a topic's icon


TOPICS: dict[str, Topic] = {
    "race": Topic("🏇 Race day",
                  "Race calls, the T-15 reminder, results and the night summary. "
                  "The Banker and review buttons are here. Keep this one loud.", 0x6FB9F0),
    "brief": Topic("🌙 Briefings",
                   "Card out, the eve briefing (one message a race) and race morning.",
                   0xFFD67E),
    "book": Topic("📓 Book & trials",
                  "Book horses trialled, standout trials, comments on running, the "
                  "automatic book's picks, a book horse declared, the Monday sweep. "
                  "▶ plays each trial or run.", 0x8EEE98),
    "system": Topic("⚠ System",
                    "Something failed, it is working again, and the race-day check. "
                    "Rare: leave it loud.", 0xFB6F5F),
    "me": Topic("✍ Ask & notes",
                "Type here: /horse, /book, /note, /next, /race 6, /status, /quiet. "
                "The answers come back here. Notes started from a ✎ in another topic "
                "are answered where you tapped.", 0xCB86DB),
}

_KIND_TOPIC = {
    "race_call": "race", "answer_nudge": "race", "result": "race", "night": "race",
    "change": "race",
    "card_out": "brief", "eve": "brief", "eve_race": "brief", "morning": "brief",
    "trials_book": "book", "comments_in": "book", "book_declared": "book",
    "auto_added": "book", "sweep": "book",
}


def topic_for(kind: str) -> str:
    """The topic a message kind goes to; the failure checks' kinds (job_failed,
    odds_silent, raceday_check ...) are everything not named, so System."""
    return _KIND_TOPIC.get(kind, "system")
