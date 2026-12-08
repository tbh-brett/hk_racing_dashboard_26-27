"""The race messenger: messages to the owner's phone (docs/notify.md).

A second presentation layer beside `web/`: it reads what `query/` returns and
never touches `store/` itself. Two transports, one used at a time
(`transport.active`): `telegram`, and `ntfy` for a phone that cannot get
onto Telegram. Both raise `SendError`, so the job handles either the same way.
"""
from __future__ import annotations

import os
from pathlib import Path

__all__ = ["SendError", "setting"]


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
