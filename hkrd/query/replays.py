"""HKJC replay addresses for a race and a barrier trial, and their short codes.

The long addresses are the ones the pages build (web/assets/vocab.js
`replayUrl` and `trialReplayUrl`), so a replay opened from the phone plays what
the Form Guide's ▶ plays. Nothing is fetched or stored: the race, or the trial's
date, batch and course, identifies the video.

The short code exists for Telegram. A link whose text hides its address (a ▶)
makes Telegram ask "Open link?" every time, as a guard against phishing, and a
bot cannot turn that off; a link that shows its address opens at once. HKJC's
address is 250 characters, so the phone shows the dashboard's own
`hkrd.fly.dev/v/20261014-5` instead, and `api/routes/replay` forwards it here.

    20261014-5      race 5 on 14 Oct 2026
    20261123-ch8    barrier trial batch 8 at Conghua on 23 Nov 2026

A trial is not a race and its video is not a race replay (vocab.js says why):
it needs the course, because trials run at Sha Tin, Happy Valley and Conghua,
and a link to the wrong course's trial plays a different set of horses -- so
without a course there is no link.
"""
from __future__ import annotations

import datetime as dt
import re

__all__ = ["race_replay", "trial_replay", "race_code", "trial_code", "resolve"]

_PLAYER = "https://racing.hkjc.com/contentAsset/videoplayer_v4/video-player-iframe_v4.html"
_COURSE = {"ST": "st", "HV": "hv", "CH": "ch"}
_CODE = re.compile(r"^(\d{8})-(?:(st|hv|ch)(\d{1,2})|(\d{1,2}))$")


def race_replay(race_date: str | None, race_no: int | None) -> str | None:
    if not race_date or not race_no:
        return None
    return (f"{_PLAYER}?type=replay-full&date={race_date.replace('-', '')}"
            f"&no={int(race_no):02d}&lang=eng&noPTbar=false&noLeading=false&videoParam=P")


def trial_replay(trial_date: str | None, trial_no: int | None,
                 venue: str | None) -> str | None:
    rc = _COURSE.get(str(venue or "").upper())
    if not trial_date or not trial_no or not rc:
        return None
    # The page the player returns to: the archive page, which carries the date.
    # It is only the back link; the video plays either way.
    rf = ("http://racing.hkjc.com/en-us/local/information/archive/btresult"
          f"?Date={trial_date.replace('-', '/')}")
    return (f"{_PLAYER}?type=brts&date={trial_date.replace('-', '')}&rc={rc}"
            f"&no={int(trial_no):02d}&lang=eng&rf={rf}&pageid=racing/local")


def race_code(race_date: str | None, race_no: int | None) -> str | None:
    if not race_date or not race_no:
        return None
    return f"{race_date.replace('-', '')}-{int(race_no)}"


def trial_code(trial_date: str | None, trial_no: int | None, venue: str | None) -> str | None:
    rc = _COURSE.get(str(venue or "").upper())
    if not trial_date or not trial_no or not rc:
        return None
    return f"{trial_date.replace('-', '')}-{rc}{int(trial_no)}"


def resolve(code: str) -> str | None:
    """HKJC's address for a short code, or None for one that is not a real
    date and number."""
    m = _CODE.match(code.strip().lower())
    if not m:
        return None
    ymd, rc, batch, race = m.groups()
    try:
        day = dt.datetime.strptime(ymd, "%Y%m%d").date().isoformat()
    except ValueError:
        return None
    if race:
        return race_replay(day, int(race))
    return trial_replay(day, int(batch), rc.upper())
