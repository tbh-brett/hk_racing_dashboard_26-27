"""The race messenger: messages to the owner's phone (docs/notify.md).

A second presentation layer beside `web/`: it reads what `query/` returns and
never touches `store/` itself. Two transports, one used at a time
(`transport.active`): `telegram`, and `ntfy` for a phone that cannot get
onto Telegram. Both raise `SendError`, so the job handles either the same way.
"""
from __future__ import annotations

import html
import os
import re
from pathlib import Path

__all__ = ["SendError", "setting", "fit"]

LIMIT = 3900          # Telegram takes 4,096 characters; room for the closing tags


class SendError(RuntimeError):
    """The channel refused or could not be reached; the message says which."""


def setting(name: str) -> str:
    """The environment first (Fly secrets); then `.env` in the working folder,
    for a run on the PC. Read by hand: one KEY=VALUE per line needs no library."""
    value = os.environ.get(name, "").strip()
    if value:
        return value
    env = Path(".env")
    if env.is_file():
        for line in env.read_text(encoding="utf-8").splitlines():
            key, sep, val = line.partition("=")
            if sep and key.strip() == name:
                return val.strip().strip('"').strip("'")
    return ""


_TAG = re.compile(r"<(/?)([a-z]+)[^>]*>")


def visible(text: str) -> int:
    """The length Telegram holds a message to: its text after the HTML is
    parsed, in UTF-16 units (an emoji is two). A ▶ link's address does not
    count, which is why a card-out carrying eight replays still fits."""
    flat = html.unescape(_TAG.sub("", text))
    return len(flat.encode("utf-16-le")) // 2


def fit(text: str) -> str:
    """A message cut at a line to fit Telegram, every tag left open closed, and
    the cut said: a message refused for its length would never be sent at all."""
    if visible(text) <= LIMIT:
        return text
    kept: list[str] = []
    size = 0
    for line in text.split("\n"):
        if size + visible(line) + 1 > LIMIT - 80:
            break
        kept.append(line)
        size += visible(line) + 1
    out = "\n".join(kept)
    # Close what the cut left open (a <pre> table, a collapsed <blockquote>),
    # innermost first, or Telegram refuses the whole message.
    stack: list[str] = []
    for m in _TAG.finditer(out):
        if m.group(1):
            if stack and stack[-1] == m.group(2):
                stack.pop()
        else:
            stack.append(m.group(2))
    out += "".join(f"</{t}>" for t in reversed(stack))
    return out + "\n<i>… cut to fit; the rest is on the dashboard.</i>"
