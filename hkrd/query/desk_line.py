"""One of the owner's horses as one line: what every list on the desk draws.

The Briefing's top segment, the Desk's list and the Desk's race-by-race rows all
show the same horse the same way (web/assets/picks-row.js), so what a line holds
is worked out once, here: the notes in the owner's own words and where each came
from, what the horse has done since it was booked, the model's rank and chances,
the price, what the owner decided, and what stops it from being a bet.

THE NOTE COMES FIRST because it is what the bets rest on (docs/strikes.md): the
page used to say "book: quiet" and keep the words two taps away.

`noted` is a live entry of the owner's in the blackbook, or a run note on the last
start (`banker_facts.evidence`). Whether a race or a trial prompted the entry does
not matter to it -- entries off a trial placed 17 of 28 where the price expected
10.0, entries off a race 58 of 130 against 44.0 -- but the line says which.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from hkrd.query.ticket_build import MODEL_TOP
from hkrd.store.connect import Connection

__all__ = ["line", "trial_days"]

_KEEP = ("decision", "confidence", "reason", "reasons", "partners", "late", "account",
         "decided_at")


def trial_days(conn: Connection, evs: Iterable[tuple[str, dict[str, Any] | None]]
               ) -> set[tuple[str, str]]:
    """Which (horse, day) that prompted an entry were trials: an entry keeps the
    day and, for a race, its number, and a trial has none."""
    ask = {(name, b["source_date"]) for name, ev in evs
           if ev and (b := ev.get("booking")) and b.get("source_date")
           and not b.get("source_race_no")}
    return {k for k in ask if conn.execute(
        "SELECT 1 FROM trials WHERE horse_name = ? AND trial_date = ? LIMIT 1", k).fetchone()}


def _notes(name: str, ev: dict[str, Any] | None, trials: set[tuple[str, str]]
           ) -> list[dict[str, Any]]:
    """The words on a horse, the ones a bet rests on first."""
    out: list[dict[str, Any]] = []
    if not ev:
        return out
    b, run, trial = ev.get("booking") or {}, ev.get("run_note"), ev.get("note")
    if b.get("reasoning"):
        day = b.get("source_date")
        out.append({"kind": "book", "text": b["reasoning"], "date": day or b.get("added_date"),
                    "race_no": b.get("source_race_no"),
                    "of": "race" if b.get("source_race_no") else
                          "trial" if (name, day) in trials else None,
                    "mine": b.get("origin") == "owner" or bool(b.get("adopted_date"))})
    if run:
        out.append({"kind": "run", "text": run["note"], "date": run["race_date"],
                    "race_no": run["race_no"], "of": "race", "mine": True})
    if trial:
        out.append({"kind": "trial", "text": trial["note"], "date": trial["trial_date"],
                    "race_no": None, "of": "trial", "mine": True})
    # The system's words never lead over the owner's own.
    return sorted(out, key=lambda n: not n["mine"])


def line(race: dict[str, Any], runner: dict[str, Any], ev: dict[str, Any] | None,
         reads: dict[str, dict], *, win: dict[int, float], place: dict[int, float],
         trials: set[tuple[str, str]], decision: dict[str, Any] | None = None,
         gone: bool = False) -> dict[str, Any]:
    """`race` carries race_no and off_time, `runner` the declared runner,
    `reads` what `suggest.form_reads` returns, `win` and `place` one capture."""
    n, h = race["race_no"], runner["horse_no"]
    rank = reads["rank"].get((n, h))
    noted = bool(ev and ev["noted"])
    state = (ev or {}).get("state") or {}

    def pct(kind: str) -> float | None:
        v = reads[kind].get((n, h))
        return None if v is None else round(100 * v, 1)

    why = [] if noted else ["not_noted"]
    if rank is None:
        why.append("not_rated")
    elif rank > MODEL_TOP:
        why.append("model_lower")
    return {
        "race_no": n, "off_time": race.get("off_time"), "horse_no": h,
        "horse_name": runner.get("horse_name"), "draw": runner.get("draw"),
        "jockey": runner.get("jockey"),
        "notes": _notes(runner.get("horse_name") or "", ev, trials), "noted": noted,
        "booking": (ev or {}).get("booking") and {
            k: ev["booking"].get(k) for k in ("origin", "adopted_date", "both")},
        "state": state.get("state"), "since": state.get("text"),
        "model_rank": rank, "win_pct": pct("win"), "place_pct": pct("place"),
        "win_odds": win.get(h), "place_odds": place.get(h),
        "why_not": why, "gone": gone, "finish": runner.get("place"),
        "decision": decision and {k: decision.get(k) for k in _KEEP}}
