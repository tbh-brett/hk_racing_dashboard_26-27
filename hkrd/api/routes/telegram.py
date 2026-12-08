"""Telegram's webhook: the owner's taps and replies (docs/proposal-messenger.md, phase 2).

Open past the site's password (api/auth), because Telegram carries no session.
What guards it instead is the shared secret Telegram sends in every request's
X-Telegram-Bot-Api-Secret-Token header (set with `python -m hkrd.notify.telegram
--set-webhook`), and `jobs/notify_inbound`, which answers the owner's chat only.
No secret configured: the route does not exist as far as anyone can tell.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Header, HTTPException

from hkrd.jobs import notify_inbound

router = APIRouter()


@router.post("/api/telegram/hook")
def hook(update: dict[str, Any] = Body(...),
         x_telegram_bot_api_secret_token: str | None = Header(default=None)) -> dict[str, Any]:
    if not notify_inbound.configured():
        raise HTTPException(status_code=404, detail="not found")
    if not notify_inbound.secret_ok(x_telegram_bot_api_secret_token):
        raise HTTPException(status_code=403, detail="the webhook secret does not match")
    return notify_inbound.handle(update)
