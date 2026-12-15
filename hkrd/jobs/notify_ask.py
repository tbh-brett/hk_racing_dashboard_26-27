"""Questions about horses from the phone: /vs, /stats, /runs, or the same typed
as words (asked for on 11 Dec 2026; query/ask reads them).

A command is always a question. Typed words are taken as one only when they
read as one -- they start like a question ("show", "replay", "stats", "last",
"how" ...), end with "?", or set two horses against each other -- and name a
horse on record; anything else is left for the bot's own open question, so a
note is never answered as a query. Read-only: nothing here writes.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from hkrd.jobs.notify_common import e
from hkrd.notify import compose_ask, compose_horse, telegram
from hkrd.query import ask, horses
from hkrd.store.connect import Connection

__all__ = ["WORDS", "command", "answer"]

WORDS = {"/vs": "vs", "/stats": "stats", "/runs": "runs"}


def command(conn: Connection, word: str, rest: str, now: dt.datetime) -> str:
    if not rest.strip():
        telegram.send(compose_ask.HOW, ping=False)
        return "ask: how"
    return answer(conn, ask.parse(conn, rest, kind=WORDS[word]), now, text=rest)


def _missing(conn: Connection, text: str, kind: str) -> str:
    near = horses.close(conn, text)
    telegram.send(f"I couldn't find {'two horses' if kind == 'vs' else 'a horse'} in "
                  f"“{e(text.strip())}”." + (" Did you mean:" if near else "\n\n" + compose_ask.HOW),
                  ping=False, buttons=compose_horse.choices("hp", near) if near else None)
    return f"ask {kind}: no horse"


def answer(conn: Connection, q: dict[str, Any], now: dt.datetime, *, text: str = "") -> str:
    kind, names = q["kind"], q["names"]
    if kind == "vs":
        if len(names) < 2:
            return _missing(conn, text, "vs")
        telegram.send(compose_ask.head_to_head(ask.head_to_head(conn, *names)), ping=False)
        return f"ask vs: {names[0]} v {names[1]}"
    if not names:
        return _missing(conn, text, kind or "runs")
    if kind == "stats":
        telegram.send(compose_ask.record(ask.record(conn, names[0])), ping=False)
        return f"ask stats: {names[0]}"
    found = ask.runs(conn, names[0], q["filters"])
    telegram.send(compose_ask.runs(found), ping=False)
    return f"ask runs: {names[0]} ({found['matched']} matched)"
