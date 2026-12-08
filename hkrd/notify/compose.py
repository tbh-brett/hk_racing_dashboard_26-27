"""The words of each message: an alert's facts in, Telegram HTML out.

Pure functions, no database and no network, so a test can feed them fixture
facts the way page tests feed a page. Short lines, because a phone is narrow;
times in Hong Kong, because that is where they are read.
"""
from __future__ import annotations

import datetime as dt
import html
from typing import Any, Callable

__all__ = ["text", "KINDS"]

HK = dt.timezone(dt.timedelta(hours=8))


def _e(value: Any) -> str:
    return html.escape(str(value), quote=False)


def _when(stamp: str | None, *, day: bool = False) -> str:
    """A stored time as Hong Kong wall clock. Job rows are UTC; captures are
    already Hong Kong and carry no offset."""
    if not stamp:
        return "never"
    when = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    when = when.astimezone(HK) if when.tzinfo else when
    clock = when.strftime("%H:%M")
    # %-d is not portable (Windows), so the day is built by hand.
    return f"{when.strftime('%a')} {when.day} {when.strftime('%b')} {clock}" if day else clock


def _day(date: str) -> str:
    d = dt.date.fromisoformat(date)
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b')}"


def _detail(detail: str, limit: int = 600) -> str:
    detail = detail.strip()
    if not detail:
        return ""
    if len(detail) > limit:
        detail = detail[:limit] + " …"
    return f"\n<code>{_e(detail)}</code>"


def _job_failed(f: dict[str, Any]) -> str:
    runs = "1 run" if f["failures"] == 1 else f"{f['failures']} runs in a row"
    since = (f" since {_when(f['first'], day=True)}" if f["failures"] > 1 else
             f" at {_when(f['last'], day=True)}")
    return f"⚠ <b>{_e(f['job'])} failed</b>\n{runs}{since}{_detail(f['detail'])}"


def _job_recovered(f: dict[str, Any]) -> str:
    return (f"✓ <b>{_e(f['job'])}</b> is working again "
            f"({_when(f['recovered_at'])}), after failing since "
            f"{_when(f['first'], day=True)}.")


def _job_killed(f: dict[str, Any]) -> str:
    return (f"⚠ <b>{_e(f['job'])} never finished</b>\n"
            f"started {_when(f['started'], day=True)} and still open: the "
            "process was killed or is stuck.")


def _odds_silent(f: dict[str, Any]) -> str:
    when = (f"in {f['to_off']} min" if f["to_off"] >= 0 else
            f"{-f['to_off']} min past its time, pool still open")
    last = ("no capture of this race yet today" if f["last_capture"] is None else
            f"last capture {_when(f['last_capture'])}, {f['age_min']} min ago")
    return (f"⚠ <b>Odds capture is late</b>\nR{f['race_no']} off {f['off']} ({when})\n"
            f"{last}; it should be every {f['expected_min']:g} min now.")


def _odds_back(f: dict[str, Any]) -> str:
    return (f"✓ Odds capture is back: R{f['race_no']} captured "
            f"{_when(f['last_capture'])}.")


def _results_owed(f: dict[str, Any]) -> str:
    return (f"⚠ <b>Results owed</b> for {_e(f['owed'])}\n"
            f"last successful results scrape {_e(f['age'])} ago.{_detail(f['detail'])}")


def _card_stale(f: dict[str, Any]) -> str:
    return (f"⚠ <b>No card check for {_e(f['age'])}</b>\n"
            "the scheduled run has not looked for new cards; "
            f"is the schedule running?{_detail(f['detail'])}")


def _tips_missing(f: dict[str, Any]) -> str:
    return (f"⚠ <b>No tips from the PC</b> for {_day(f['race_date'])} "
            f"({_e(f['venue'])})\nlast push from the PC: "
            f"{_when(f['last_pc_push'], day=True)}.\n"
            "Is the PC on? <i>Update tips.bat</i> sends them now.")


def _raceday_check(f: dict[str, Any]) -> str:
    strip = " · ".join(f"{_e(s['name'])} {s['mark']}{_e(s['age']) if s['age'] != '—' else ''}"
                       for s in f["sources"])
    pc = (f"{f['pc_rows']} rows, last {_when(f['last_pc_push'], day=True)}" if f["pc_rows"]
          else "none for today")
    head = "⚠" if f["problems"] else "✓"
    tail = ("Open: " + ", ".join(_e(p) for p in f["problems"])) if f["problems"] else "All clear."
    return (f"{head} <b>Race day</b> · {_e(f['venue'])} · {f['races']} races · "
            f"R1 {f['first_off']}\n{strip}\n"
            f"Model scored {f['scored']}/{f['races']} · simulated {f['simulated']}/{f['races']}\n"
            f"Tips from the PC: {pc}\n{tail}")


KINDS: dict[str, Callable[[dict[str, Any]], str]] = {
    "job_failed": _job_failed, "job_recovered": _job_recovered,
    "job_killed": _job_killed, "odds_silent": _odds_silent, "odds_back": _odds_back,
    "results_owed": _results_owed, "card_stale": _card_stale,
    "tips_missing": _tips_missing, "raceday_check": _raceday_check,
}


def text(alert: dict[str, Any]) -> str:
    """The message for one alert. An alert of a kind with no wording is a bug
    in this package, so it raises rather than sending something vague."""
    return KINDS[alert["kind"]](alert["facts"])
