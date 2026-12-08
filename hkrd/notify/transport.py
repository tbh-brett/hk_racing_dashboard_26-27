"""Which channel the messenger sends through: whichever is set up.

Telegram when its token and chat id are set, otherwise ntfy when a topic is,
otherwise none (and nothing is queued). One at a time, never both: the same
alert arriving twice on one phone teaches its owner to ignore one copy.
"""
from __future__ import annotations

from types import ModuleType

from hkrd.notify import ntfy, telegram

__all__ = ["active", "name"]


def active() -> ModuleType | None:
    """The transport module to send with, or None. Each has `send(text, ping=)`."""
    if telegram.configured():
        return telegram
    if ntfy.configured():
        return ntfy
    return None


def name(module: ModuleType | None) -> str:
    return "none" if module is None else module.__name__.rsplit(".", 1)[-1]
