"""A short replay address for the phone: /v/20261014-5 forwards to HKJC's player.

Telegram asks "Open link?" before any link whose text hides its address, and a
bot cannot switch that off; a link that shows its address opens at once. HKJC's
own address is 250 characters, so the messenger shows this one instead
(query/replays says why, and what a code looks like).

Open past the site's password (api/auth): it reads nothing from the database
and can only ever send a browser to an HKJC replay built from a date and a
number. Not HTML and not JSON but a redirect, which is the whole of its job; a
code that is not a real date and number is a 404 that says so.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse

from hkrd.query import replays

router = APIRouter()


@router.get("/v/{code}")
def replay(code: str) -> RedirectResponse:
    url = replays.resolve(code)
    if url is None:
        raise HTTPException(status_code=404,
                            detail=f"{code!r} is not a replay: like 20261014-5 for race 5 "
                                   "on 14 Oct, or 20261123-ch8 for a Conghua trial batch 8")
    return RedirectResponse(url, status_code=302)
