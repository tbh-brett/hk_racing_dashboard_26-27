"""Telegram transport: send a message, edit one, find the owner's chat.

One of the messenger's two routes out of the machine (docs/notify.md). It knows
Telegram's Bot API and nothing about racing; what to say, and when, belongs to
`jobs/notify`. Plain HTTPS through `requests`, already a dependency.

Two settings, from the environment (Fly secrets in production, `.env`
locally), never from the repository:

    TELEGRAM_BOT_TOKEN   from @BotFather
    TELEGRAM_CHAT_ID     the owner's private chat with the bot (`find_chats`)

and, for the buttons (phase 2), TELEGRAM_WEBHOOK_SECRET: the shared secret
Telegram sends with every update, which `api/routes/telegram` checks.

A failure raises `TelegramError` naming what Telegram said. The caller records
it in the outbox as `failed`; nothing here swallows it.
"""
from __future__ import annotations

from typing import Any

import requests

from hkrd.notify import SendError, setting as _setting

__all__ = ["TelegramError", "configured", "send", "edit", "edit_buttons", "answer",
           "set_webhook", "delete_webhook", "find_chats", "MAX_TEXT"]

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


def _markup(buttons: list[list[dict[str, str]]] | None) -> dict[str, Any]:
    return {"inline_keyboard": buttons} if buttons else {"inline_keyboard": []}


def send(text: str, *, ping: bool = True,
         buttons: list[list[dict[str, str]]] | None = None,
         reply_to: int | str | None = None, force_reply: bool = False) -> str:
    """Send `text` (Telegram HTML) to the owner; returns Telegram's message id.

    `ping=False` delivers silently. `buttons` is an inline keyboard, rows of
    {"text", "callback_data"}; a tap reaches `jobs/notify_inbound` through the
    webhook. `force_reply` opens the reply box under the message, which is how
    the bot asks for a line of text; `reply_to` threads it under another.
    """
    if len(text) > MAX_TEXT:
        raise TelegramError(f"message is {len(text)} characters; "
                            f"Telegram takes {MAX_TEXT}")
    payload: dict[str, Any] = {
        "chat_id": _chat(), "text": text, "parse_mode": "HTML",
        "disable_notification": not ping,
        "link_preview_options": {"is_disabled": True},
    }
    if force_reply:
        payload["reply_markup"] = {"force_reply": True}
    elif buttons:
        payload["reply_markup"] = _markup(buttons)
    if reply_to is not None:
        payload["reply_parameters"] = {"message_id": int(reply_to),
                                       "allow_sending_without_reply": True}
    return str(_call("sendMessage", payload)["message_id"])


def edit(message_id: int | str, text: str,
         buttons: list[list[dict[str, str]]] | None = None) -> None:
    """Replace a sent message's text. An edit never makes the phone buzz.
    Telegram drops a message's buttons on any edit that does not send them
    again, so the caller passes the buttons it means to keep -- none to
    remove them, which is what the stamp at the off wants."""
    if len(text) > MAX_TEXT:
        raise TelegramError(f"edit is {len(text)} characters; "
                            f"Telegram takes {MAX_TEXT}")
    _call("editMessageText", {"chat_id": _chat(), "message_id": int(message_id),
                              "text": text, "parse_mode": "HTML",
                              "link_preview_options": {"is_disabled": True},
                              "reply_markup": _markup(buttons)})


def edit_buttons(message_id: int | str, buttons: list[list[dict[str, str]]] | None) -> None:
    """Change only the buttons under a message (a verdict tapped removes its row)."""
    _call("editMessageReplyMarkup", {"chat_id": _chat(), "message_id": int(message_id),
                                     "reply_markup": _markup(buttons)})


def answer(callback_id: str, text: str = "") -> None:
    """Acknowledge a tap: a short line shown over the chat, and the button's
    spinner stopped."""
    _call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text[:200]})


def set_webhook(url: str, secret: str) -> None:
    """Point Telegram at the dashboard. Every update then arrives at `url` with
    `secret` in the X-Telegram-Bot-Api-Secret-Token header."""
    _call("setWebhook", {"url": url, "secret_token": secret,
                         "allowed_updates": ["message", "callback_query"],
                         "drop_pending_updates": True})


def delete_webhook() -> None:
    _call("deleteWebhook", {"drop_pending_updates": False})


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


def main(argv: list[str] | None = None) -> int:
    """`python -m hkrd.notify.telegram` prints the chat ids that sent /start;
    `--set-webhook URL` points Telegram at the dashboard (TELEGRAM_WEBHOOK_SECRET
    must be set); `--delete-webhook` undoes it."""
    import argparse
    ap = argparse.ArgumentParser(description="Telegram transport for the race messenger")
    ap.add_argument("--set-webhook", metavar="URL")
    ap.add_argument("--delete-webhook", action="store_true")
    a = ap.parse_args(argv)
    if a.set_webhook:
        secret = _setting("TELEGRAM_WEBHOOK_SECRET")
        if not secret:
            print("TELEGRAM_WEBHOOK_SECRET is not set")
            return 1
        set_webhook(a.set_webhook, secret)
        print(f"webhook set: {a.set_webhook}")
        return 0
    if a.delete_webhook:
        delete_webhook()
        print("webhook removed")
        return 0
    chats = find_chats()
    if not chats:
        print("no chats yet: open the bot in Telegram, press Start, run this again")
        return 1
    for c in chats:
        print(f"chat_id {c['chat_id']}  ({c['type']}, {c['name']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
