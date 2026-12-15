"""/horse, /book and /note: any horse, any time, by name (asked for on 8 Dec 2026).

    /horse jin sheng   its pocket profile (query/horses), with 📓 Book and ✎ Note
    /book jin sheng    book it from its last run -- or its latest trial, for a
                       horse that has not raced -- by the same steps as 📓 under
                       a result (jobs/notify_book)
    /note jin sheng    a note on its last run, or, if it has trialled since, a
                       choice between the run and the trial

A name that matches several horses comes back as buttons; one that matches
none says so.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from hkrd.jobs import notify_book
from hkrd.jobs.notify_common import HK, compact, e
from hkrd.notify import compose_horse, telegram
from hkrd.query import horses
from hkrd.store.connect import Connection

__all__ = ["command", "tap", "TAPS", "WORDS"]

TAPS = ("hp", "hb", "hn")
WORDS = {"/horse": "hp", "/book": "hb", "/note": "hn"}


def _show(conn: Connection, name: str, now: dt.datetime) -> str:
    p = horses.profile(conn, name, today=now.astimezone(HK).date().isoformat())
    telegram.send(compose_horse.profile(p), ping=False, buttons=compose_horse.profile_buttons(p))
    return "profile"


def _book(conn: Connection, name: str, now: dt.datetime) -> str:
    run = horses.last_run(conn, name)
    if run:
        return notify_book.ask_book(conn, run["race_date"], run["race_no"], run["horse_no"],
                                    name, None, now)
    trial = horses.last_trial(conn, name)
    if trial:
        return notify_book.ask_book(conn, trial["trial_date"], trial["trial_no"], 0, name,
                                    None, now, trial=True)
    telegram.send(f"{e(name)} has no run or trial on record to book it from.", ping=False)
    return "nothing to book from"


def _note(conn: Connection, name: str, now: dt.datetime) -> str:
    run, trial = horses.last_run(conn, name), horses.last_trial(conn, name)
    if trial and (run is None or trial["trial_date"] > run["race_date"]):
        rows = [[{"text": f"Trial {trial['trial_date'][5:]} batch {trial['trial_no']}",
                  "callback_data": f"n|{compact(trial['trial_date'])}|{trial['trial_no']}|{name}"}]]
        if run:
            rows[0].append({"text": f"Run {run['race_date'][5:]} R{run['race_no']}",
                            "callback_data": f"nr|{compact(run['race_date'])}|{run['race_no']}"
                                             f"|{run['horse_no']}"})
        telegram.send(f"✎ {e(name)}: a note on which?", ping=False, buttons=rows)
        return "note choice"
    if run:
        notify_book.ask_run_note(conn, run["race_date"], run["race_no"], run["horse_no"], name,
                                 None, now)
        return "run note asked"
    telegram.send(f"{e(name)} has no run or trial on record to note.", ping=False)
    return "nothing to note"


ACT = {"hp": _show, "hb": _book, "hn": _note}


def command(conn: Connection, word: str, rest: str, now: dt.datetime) -> str:
    """/horse NAME, /book NAME or /note NAME."""
    kind = WORDS[word]
    if not rest.strip():
        telegram.send(f"Which horse? Like {word} jin sheng.", ping=False)
        return "no name"
    found = horses.find(conn, rest)
    if not found:
        near = horses.close(conn, rest)
        telegram.send(f"No horse called “{e(rest.strip())}” on record."
                      + (" Did you mean:" if near else ""), ping=False,
                      buttons=compose_horse.choices(kind, near) if near else None)
        return "no such horse" + (f": offered {len(near)}" if near else "")
    if len(found) == 1:
        return ACT[kind](conn, found[0], now)
    more = len(found) > horses.MAX_MATCHES
    telegram.send("Which one?" + (" (type more of the name to see others)" if more else ""),
                  ping=False, buttons=compose_horse.choices(kind, found[:horses.MAX_MATCHES]))
    return "choices"


def tap(conn: Connection, data: list[str], cq: dict[str, Any], now: dt.datetime) -> str:
    name = "|".join(data[1:])
    telegram.answer(cq["id"])
    return ACT[data[0]](conn, name, now)
