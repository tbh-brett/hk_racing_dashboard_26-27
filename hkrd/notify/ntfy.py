"""ntfy transport: a push notification, with no account and no phone number.

Telegram needs a phone number that can receive its SMS, and on 7 Dec 2026 the
owner's could not. ntfy (ntfy.sh, an app for iPhone and Android) needs
nothing: the phone subscribes to a TOPIC, and anything published to that topic
arrives. The topic name is therefore the password. It is long and random, kept
in the environment like a token, and never committed.

    NTFY_TOPIC    from `python -m hkrd.notify.ntfy --new-topic`; required
    NTFY_SERVER   https://ntfy.sh unless one is run privately; optional
    NTFY_TOKEN    an access token, for a server that requires one; optional

What it gives up against Telegram: no edits in place and no replies, both of
which the later race-day phases want. Phase 0 needs neither. Messages arrive
as plain text: the first line is the title, the rest the body. A buzz is
priority 4, which pops up on the screen; silent is priority 2, which arrives
without sound or vibration.

A failure raises `NtfyError` naming what the server said; nothing here
swallows it.
"""
from __future__ import annotations

import argparse
import html
import re
import secrets
from typing import Any

import requests

from hkrd.notify import SendError, setting

__all__ = ["NtfyError", "configured", "send", "plain", "new_topic", "MAX_BYTES"]

DEFAULT_SERVER = "https://ntfy.sh"
TIMEOUT_S = 5.0
MAX_BYTES = 4096        # past this ntfy.sh turns the message into an attachment
PRIORITY_PING = 4       # high: sound, vibration and a pop-up
PRIORITY_QUIET = 2      # low: in the list, no sound, no vibration
_TAG = re.compile(r"<[^>]+>")


class NtfyError(SendError):
    """ntfy refused or could not be reached; the message says which."""


def configured() -> bool:
    """A topic set. Without one nothing is sent, and the job says so."""
    return bool(setting("NTFY_TOPIC"))


def plain(text: str) -> tuple[str, str]:
    """The composer's HTML as (title, body) in plain text: tags dropped,
    entities restored, the first line as the title when there is more."""
    flat = html.unescape(_TAG.sub("", text)).strip()
    head, sep, rest = flat.partition("\n")
    return (head, rest.strip()) if sep and rest.strip() else ("", head)


def send(text: str, *, ping: bool = True) -> str:
    """Publish `text` to the owner's topic; returns ntfy's message id."""
    topic = setting("NTFY_TOPIC")
    if not topic:
        raise NtfyError("NTFY_TOPIC is not set")
    title, body = plain(text)
    if len(body.encode("utf-8")) > MAX_BYTES:
        raise NtfyError(f"message is {len(body.encode('utf-8'))} bytes; "
                        f"ntfy takes {MAX_BYTES}")
    payload: dict[str, Any] = {"topic": topic, "message": body,
                               "priority": PRIORITY_PING if ping else PRIORITY_QUIET}
    if title:
        payload["title"] = title
    headers = {}
    token = setting("NTFY_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    server = (setting("NTFY_SERVER") or DEFAULT_SERVER).rstrip("/")
    try:
        # JSON rather than headers: a title in headers must be Latin-1, and
        # every title here opens with ⚠ or ✓.
        resp = requests.post(server + "/", json=payload, headers=headers,
                             timeout=TIMEOUT_S)
    except requests.RequestException as exc:
        raise NtfyError(f"publish: {type(exc).__name__}") from None
    try:
        answer = resp.json()
    except ValueError:
        raise NtfyError(f"publish: HTTP {resp.status_code}, not JSON") from None
    if resp.status_code != 200 or "id" not in answer:
        # The topic is the password, so it never goes into an error message.
        raise NtfyError(f"publish: HTTP {resp.status_code} "
                        f"{answer.get('error', '')}".strip())
    return str(answer["id"])


def new_topic() -> str:
    """A topic nobody will guess: 22 random characters after a readable prefix."""
    return "hkrd-" + secrets.token_urlsafe(16)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="ntfy transport for the race messenger")
    ap.add_argument("--new-topic", action="store_true",
                    help="print a fresh random topic name to subscribe to")
    a = ap.parse_args(argv)
    if a.new_topic:
        print(new_topic())
        return 0
    print("configured" if configured() else "NTFY_TOPIC is not set")
    return 0 if configured() else 1


if __name__ == "__main__":
    raise SystemExit(main())
