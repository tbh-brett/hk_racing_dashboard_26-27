"""The race messenger: messages to the owner's phone (docs/notify.md).

A second presentation layer beside `web/`: it reads what `query/` returns and
never touches `store/` itself. Two transports, one used at a time
(`transport.active`): `telegram`, and `ntfy` for a phone that cannot get
onto Telegram. Both raise `SendError`, so the job handles either the same way.
"""
from __future__ import annotations

import os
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


def fit(text: str) -> str:
    """A message cut at a line to fit Telegram, a <pre> left open closed, and
    the cut said: a message refused for its length would never be sent at all."""
    if len(text) <= LIMIT:
        return text
    kept: list[str] = []
    size = 0
    for line in text.split("\n"):
        if size + len(line) + 1 > LIMIT - 80:
            break
        kept.append(line)
        size += len(line) + 1
    out = "\n".join(kept)
    if out.count("<pre>") > out.count("</pre>"):
        out += "</pre>"
    return out + "\n<i>… cut to fit; the rest is on the dashboard.</i>"
