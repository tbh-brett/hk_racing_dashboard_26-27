"""HKJC replay links for the phone: a race, and a barrier trial.

The same addresses the pages build (web/assets/vocab.js `replayUrl` and
`trialReplayUrl`), so a ▶ in a message plays what the ▶ on the Form Guide plays.
Nothing is fetched or stored: the race, or the trial's date, batch and course,
identifies the video. Asked for on 10 Dec 2026: "I can't really remember much
just from looking at words".

A trial is not a race and its video is not a race replay (vocab.js says why):
it needs the course, because trials run at Sha Tin, Happy Valley and Conghua,
and a link to the wrong course's trial plays a different set of horses -- so
without a course there is no link.
"""
from __future__ import annotations

import html

__all__ = ["race_replay", "trial_replay", "play"]

_PLAYER = "https://racing.hkjc.com/contentAsset/videoplayer_v4/video-player-iframe_v4.html"
_COURSE = {"ST": "st", "HV": "hv", "CH": "ch"}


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


def play(url: str | None, label: str = "▶") -> str:
    """A tappable ▶ for Telegram HTML, or nothing when there is no video."""
    return f' <a href="{html.escape(url, quote=True)}">{label}</a>' if url else ""
