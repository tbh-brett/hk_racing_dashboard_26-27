"""Telegram transport: send a message, edit one, find the owner's chat.

One of the messenger's two routes out of the machine (docs/notify.md). It knows
Telegram's Bot API and nothing about racing; what to say, and when, belongs to
`jobs/notify`. Plain HTTPS through `requests`, already a dependency.

Two settings, from the environment (Fly secrets in production, `.env`
locally), never from the repository:

    TELEGRAM_BOT_TOKEN   from @BotFather
    TELEGRAM_CHAT_ID     the owner's private chat with the bot (`find_chats`)

(Two, not three: the webhook secret arrives with the buttons, in a later phase.)

A failure raises `TelegramError` naming what Telegram said. The caller records
it in the outbox as `failed`; nothing here swallows it.
"""
from __future__ import annotations

from typing import Any

import requests

from hkrd.notify import SendError, setting as _setting

__all__ = ["TelegramError", "configured", "send", "edit", "find_chats",
           "MAX_TEXT"]

API = "https://api.telegram.org/bot{token}/{method}"
TIMEOUT_S = 5.0
MAX_TEXT = 4096          # Telegram's own limit on one message


class TelegramError(SendError):
    """Telegram refused or could not be reached; the message says which."""


def _token() -> str:
    token = _setting("TELEGRAM_BOT_TOKEN")
    if not token:
        raise TelegramError("TELEGRAM_BOT_TOKEN is not set")
    return token


def _chat() -> str:
    chat = _setting("TELEGRAM_CHAT_ID")
    if not chat:
        raise TelegramError("TELEGRAM_CHAT_ID is not set "
                            "(run `python -m hkrd.notify.telegram` after /start)")
    return chat


def configured() -> bool:
    """Both settings present. A machine without them sends nothing, and says so."""
    return bool(_setting("TELEGRAM_BOT_TOKEN") and _setting("TELEGRAM_CHAT_ID"))


def _call(method: str, payload: dict[str, Any]) -> Any:
    url = API.format(token=_token(), method=method)
    try:
        resp = requests.post(url, json=payload, timeout=TIMEOUT_S)
    except requests.RequestException as exc:
        # The URL carries the token, so it is never put in the message.
        raise TelegramError(f"{method}: {type(exc).__name__}") from None
    try:
        body = resp.json()
    except ValueError:
        raise TelegramError(f"{method}: HTTP {resp.status_code}, not JSON") from None
    if not body.get("ok"):
        raise TelegramError(f"{method}: {body.get('error_code')} "
                            f"{body.get('description', '')}".strip())
    return body["result"]


def send(text: str, *, ping: bool = True,
         buttons: list[list[dict[str, str]]] | None = None) -> str:
    """Send `text` (Telegram HTML) to the owner; returns Telegram's message id.

    `ping=False` delivers silently. `buttons` is an inline keyboard, rows of
    {"text", "callback_data"}; nothing reads the taps until the webhook exists.
    """
    if len(text) > MAX_TEXT:
        raise TelegramError(f"message is {len(text)} characters; "
                            f"Telegram takes {MAX_TEXT}")
    payload: dict[str, Any] = {
        "chat_id": _chat(), "text": text, "parse_mode": "HTML",
        "disable_notification": not ping,
        "link_preview_options": {"is_disabled": True},
    }
    if buttons:
        payload["reply_markup"] = {"inline_keyboard": buttons}
    return str(_call("sendMessage", payload)["message_id"])


def edit(message_id: int, text: str) -> None:
    """Replace a sent message's text. An edit never makes the phone buzz."""
    if len(text) > MAX_TEXT:
        raise TelegramError(f"edit is {len(text)} characters; "
                            f"Telegram takes {MAX_TEXT}")
    _call("editMessageText", {"chat_id": _chat(), "message_id": message_id,
                              "text": text, "parse_mode": "HTML",
                              "link_preview_options": {"is_disabled": True}})


def find_chats() -> list[dict[str, Any]]:
    """Chats that have messaged the bot recently: send it /start, then run this."""
    seen: dict[int, dict[str, Any]] = {}
    for update in _call("getUpdates", {"timeout": 0}):
        msg = update.get("message") or update.get("my_chat_member") or {}
        chat = msg.get("chat")
        if chat:
            seen[chat["id"]] = {"chat_id": chat["id"], "type": chat.get("type"),
                                "name": chat.get("username") or chat.get("title")
                                or chat.get("first_name")}
    return list(seen.values())


def main() -> int:
    """`python -m hkrd.notify.telegram` prints the chat ids that sent /start."""
    chats = find_chats()
    if not chats:
        print("no chats yet: open the bot in Telegram, press Start, run this again")
        return 1
    for c in chats:
        print(f"chat_id {c['chat_id']}  ({c['type']}, {c['name']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
