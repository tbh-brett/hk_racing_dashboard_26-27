"""Telegram transport: send a message, edit one, find the owner's chat.

One of the messenger's two routes out of the machine (docs/notify.md). It knows
Telegram's Bot API and nothing about racing; what to say, and when, belongs to
`jobs/notify`. Plain HTTPS through `requests`, already a dependency.

Two settings, from the environment (Fly secrets in production, `.env`
locally), never from the repository:

    TELEGRAM_BOT_TOKEN   from @BotFather
    TELEGRAM_CHAT_ID     the owner's private chat with the bot (`find_chats`),
                         which is also his user id: in his group, a message
                         is his when it is FROM this id

and, for the buttons (phase 2), TELEGRAM_WEBHOOK_SECRET: the shared secret
Telegram sends with every update, which `api/routes/telegram` checks.

A failure raises `TelegramError` naming what Telegram said. The caller records
it in the outbox as `failed`; nothing here swallows it.
"""
from __future__ import annotations

import contextlib
import contextvars
from collections.abc import Iterator
from typing import Any

import requests

from hkrd.notify import SendError, setting as _setting, visible

__all__ = ["TelegramError", "configured", "send", "edit", "edit_buttons", "answer",
           "set_webhook", "delete_webhook", "find_chats", "MAX_TEXT", "conversation",
           "ref_of", "create_topic", "delete",
           "clear_reply_box"]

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


# ── where a message goes, and how a sent one is named ───────────────────────
# Since 10 Dec 2026 a message may live in the owner's group as well as the
# private chat, and Telegram numbers messages per chat. A sent message is named
# by a REFERENCE: its bare number in the private chat -- the form every row
# written before the group stored -- and "chat/number" anywhere else.
#
# The conversation is the chat (and topic) an incoming tap or message came
# from. `jobs/notify_inbound` sets it for the length of one update, so every
# answer goes back where he typed or tapped; a bare number inside it is a
# message of that chat. Per request, not a global: the webhook can be handling
# two updates at once.
_here: contextvars.ContextVar[tuple[str, int | None] | None] = contextvars.ContextVar(
    "telegram_conversation", default=None)


@contextlib.contextmanager
def conversation(chat: str | int, thread: int | None = None) -> Iterator[None]:
    token = _here.set((str(chat), thread))
    try:
        yield
    finally:
        _here.reset(token)


def ref_of(message: dict[str, Any]) -> str:
    """The reference for a message Telegram handed back or sent in."""
    here = _here.get()
    chat = str((message.get("chat") or {}).get("id") or (here[0] if here else _chat()))
    mid = str(message["message_id"])
    return mid if chat == _chat() else f"{chat}/{mid}"


def _split(ref: int | str) -> tuple[str, int]:
    """(chat, message number) for a reference; a bare number is in the
    conversation's chat, or the private chat outside one."""
    text = str(ref)
    if "/" in text:
        chat, mid = text.rsplit("/", 1)
        return chat, int(mid)
    here = _here.get()
    return (here[0] if here else _chat()), int(text)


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
         reply_to: int | str | None = None,
         to: tuple[str, int | None] | None = None) -> str:
    """Send `text` (Telegram HTML) to the owner; returns the message's reference.

    `ping=False` delivers silently. `buttons` is an inline keyboard, rows of
    {"text", "callback_data"}; a tap reaches `jobs/notify_inbound` through the
    webhook. `reply_to` threads it under another message.

    No force reply, ever (15 Dec 2026). It was how the bot asked for a line of
    text, and Telegram keeps a force reply attached to whatever is typed next,
    in every chat and on every device, until that question is answered: one
    unanswered ✎ on CASA ROCHESTER rode along on every message the owner sent.
    His next message is the answer anyway (jobs/notify_inbound).
    `to` is (chat, topic) -- a topic of the owner's group; without it the
    message goes to the conversation, or else the private chat.
    """
    if visible(text) > MAX_TEXT:
        raise TelegramError(f"message is {visible(text)} characters; "
                            f"Telegram takes {MAX_TEXT}")
    chat, thread = to or _here.get() or (_chat(), None)
    payload: dict[str, Any] = {
        "chat_id": chat, "text": text, "parse_mode": "HTML",
        "disable_notification": not ping,
        "link_preview_options": {"is_disabled": True},
    }
    if thread:
        payload["message_thread_id"] = thread
    if buttons:
        payload["reply_markup"] = _markup(buttons)
    if reply_to is not None:
        rchat, rmid = _split(reply_to)
        payload["reply_parameters"] = {"message_id": rmid, "allow_sending_without_reply": True,
                                       **({"chat_id": rchat} if rchat != str(chat) else {})}
    return ref_of(_call("sendMessage", payload))


def edit(message_id: int | str, text: str,
         buttons: list[list[dict[str, str]]] | None = None) -> None:
    """Replace a sent message's text. An edit never makes the phone buzz.
    Telegram drops a message's buttons on any edit that does not send them
    again, so the caller passes the buttons it means to keep -- none to
    remove them, which is what the stamp at the off wants."""
    if visible(text) > MAX_TEXT:
        raise TelegramError(f"edit is {visible(text)} characters; "
                            f"Telegram takes {MAX_TEXT}")
    chat, mid = _split(message_id)
    _call("editMessageText", {"chat_id": chat, "message_id": mid,
                              "text": text, "parse_mode": "HTML",
                              "link_preview_options": {"is_disabled": True},
                              "reply_markup": _markup(buttons)})


def edit_buttons(message_id: int | str, buttons: list[list[dict[str, str]]] | None) -> None:
    """Change only the buttons under a message (a verdict tapped removes its row)."""
    chat, mid = _split(message_id)
    _call("editMessageReplyMarkup", {"chat_id": chat, "message_id": mid,
                                     "reply_markup": _markup(buttons)})


def clear_reply_box(text: str, *, to: tuple[str, int | None] | None = None) -> str:
    """A silent message that tells Telegram to drop any reply box or keyboard a
    bot message left open in this chat (ReplyKeyboardRemove)."""
    chat, thread = to or _here.get() or (_chat(), None)
    payload: dict[str, Any] = {"chat_id": chat, "text": text, "parse_mode": "HTML",
                               "disable_notification": True,
                               "reply_markup": {"remove_keyboard": True}}
    if thread:
        payload["message_thread_id"] = thread
    return ref_of(_call("sendMessage", payload))


def delete(message_id: int | str) -> None:
    """Delete one of the bot's own messages (Telegram allows it for 48 hours)."""
    chat, mid = _split(message_id)
    _call("deleteMessage", {"chat_id": chat, "message_id": mid})


def create_topic(chat: str, name: str, color: int) -> int:
    """A new topic in a forum group; needs the bot to be an admin allowed to
    manage topics. Returns its thread id."""
    return int(_call("createForumTopic", {"chat_id": chat, "name": name,
                                          "icon_color": color})["message_thread_id"])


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
