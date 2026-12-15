"""Replays on the phone: a ▶ and the short address that plays the video.

Since 11 Dec 2026 the address is SHOWN, `▶ hkrd.fly.dev/v/20261014-5`, rather
than hidden behind the ▶. Telegram asked "Open link?" on every hidden one (the
owner's screenshot, 10 Dec); a link whose text is its address opens at once.
The dashboard forwards the short address to HKJC's player (query/replays,
api/routes/replay). It is left as plain text, not an <a>: Telegram links it
itself, as a plain link and not a hidden one.
"""
from __future__ import annotations

import html

from hkrd.notify import setting
from hkrd.query import replays

__all__ = ["race_replay", "trial_replay", "play", "below"]

BASE_URL = "https://hkrd.fly.dev"


def _short(code: str | None) -> str | None:
    if code is None:
        return None
    host = (setting("HKRD_PUBLIC_URL") or BASE_URL).rstrip("/").split("://", 1)[-1]
    return f"{host}/v/{code}"


def race_replay(race_date: str | None, race_no: int | None) -> str | None:
    return _short(replays.race_code(race_date, race_no))


def trial_replay(trial_date: str | None, trial_no: int | None,
                 venue: str | None) -> str | None:
    return _short(replays.trial_code(trial_date, trial_no, venue))


def play(address: str | None, label: str = "▶") -> str:
    """` ▶ hkrd.fly.dev/v/...` to tap, or nothing when there is no video."""
    return f" {label} {html.escape(address, quote=False)}" if address else ""


def below(address: str | None, label: str = "▶", indent: str = "   ") -> str:
    """The ▶ on a line of its own under what it plays, or nothing."""
    return f"\n{indent}{play(address, label).strip()}" if address else ""
