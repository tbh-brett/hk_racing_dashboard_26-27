"""The words and buttons of the owner's horses on the phone (jobs/notify_picks).

One message, the evening before: every horse of his the model has in its top
three, likeliest winner first, in his own words, with YES and NO for each. The
same list, order and answers as the top of the Briefing (`query/day_picks`), so
a horse can be decided on either. Pure: facts in, Telegram HTML and buttons out.

The buttons carry the horse's NAME, not its number: twelve horses are two
screens of text, and a row that says "YES STORM MIRROR" needs no scrolling back.
There is one row a horse whatever he has answered, so a tap never moves the next
one under his thumb. That is why how sure he is stays on the page: asked here, it
was a row that came and went under each YES.

No money appears, as in every message: which horses are the day's bets, never
what is on them.
"""
from __future__ import annotations

import datetime as dt
import html
from typing import Any

from hkrd.notify import LIMIT, visible
from hkrd.notify.compose_race import page_link

__all__ = ["text", "buttons", "MOVED"]

# The newer copy can be in another topic of the group, so this does not say where.
MOVED = "🗳 <i>There is a newer copy of this list. /picks brings it here.</i>"
# How much of his words fit, tried longest first: a card with twenty horses on it
# loses the ends of the notes, never a horse.
CUTS = (240, 130, 90, 60, 30)
_BETS = {1: "The likeliest winner among them is the day's bet.",
         2: "The two likeliest winners among them, one a race, are the day's bets.",
         3: "The three likeliest winners among them, one a race, are the day's bets."}


def _e(v: Any) -> str:
    return html.escape(str(v), quote=False)


def _day(date: str) -> str:
    d = dt.date.fromisoformat(date)
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b')}"


def _short(date: str) -> str:
    d = dt.date.fromisoformat(date)
    return f"{d.day} {d.strftime('%b')}"


def _cut(words: str, limit: int) -> str:
    words = " ".join(str(words or "").split())
    return words if len(words) <= limit else words[:limit].rsplit(" ", 1)[0] + " …"


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _from(n: dict[str, Any]) -> str:
    """Where a note came from, as the page says it (web/assets/picks-row.js)."""
    day = _short(n["date"]) if n.get("date") else ""
    if n["kind"] == "run":
        return f"your run note, {day}"
    if n["kind"] == "trial":
        return f"your trial note, {day}"
    at = (f"race {n['race_no']}, {day}" if n.get("of") == "race" else
          f"trial, {day}" if n.get("of") == "trial" else day)
    return at if n.get("mine") else f"the system's words, {at}"


def _notes(h: dict[str, Any], limit: int) -> list[str]:
    """The words the bet rests on, and the newest since if there is one: an entry
    from May reads differently beside a trial seen last week."""
    notes = h.get("notes") or []
    if not notes:
        return []
    first, rest = notes[0], [n for n in notes[1:] if n.get("mine")]
    later = max(rest, key=lambda n: n.get("date") or "", default=None)
    if later and (later.get("date") or "") <= (first.get("date") or ""):
        later = None
    return [f"<i>“{_e(_cut(n['text'], limit))}”</i> {_e(_from(n))}"
            for n in (first, later) if n]


def _name(h: dict[str, Any]) -> str:
    return f"R{h['race_no']} #{h['horse_no']} {_e(h['horse_name'])}"


def _pct(v: float | None) -> str:
    return "–" if v is None else f"{v:.0f}%"


def _horse(h: dict[str, Any], limit: int) -> str:
    if h["answer"] == "no":
        return f"✖ {_name(h)}"                     # decided against: one line is enough
    who = " · ".join(x for x in (f"dr {h['draw']}" if h.get("draw") else "",
                                 _e(h.get("jockey") or "")) if x)
    tick = "✅ " if h["answer"] == "yes" else ""
    sure = f" · {h['confidence']}" if h["answer"] == "yes" and h.get("confidence") else ""
    lines = [f"{tick}<b>{_name(h)}</b>{sure}" + (f" · {who}" if who else ""),
             f"{_pct(h.get('win_pct'))} win · {_pct(h.get('place_pct'))} place"]
    if h.get("since"):
        lines.append(f"{h.get('mark') or '📓'} {_e(h['since'])}")
    return "\n".join(lines + _notes(h, limit))


def _names(rows: list[dict[str, Any]]) -> str:
    return "\n".join(_name(r) for r in rows)


def _why_not(h: dict[str, Any]) -> str:
    why = h.get("why_not") or []
    out = []
    if "not_noted" in why:
        out.append("it is not in your book, and has no run note")
    if "model_lower" in why:
        out.append(f"the model has it {_ordinal(h['model_rank'])}")
    if "not_rated" in why:
        out.append("the model has not rated it")
    return " and ".join(out) or "it is not on the list"


def _ends(f: dict[str, Any]) -> list[str]:
    """What his answers make so far, under the list and next to the buttons."""
    out: list[str] = []
    if f["bets"]:
        out += [f"🎯 <b>The day's bet{'s' if len(f['bets']) != 1 else ''}</b>", _names(f["bets"])]
        if f["next"]:
            out.append("<i>Next in line: " + ", ".join(_name(r) for r in f["next"]) + "</i>")
    for h in (h for h in f["others"] if not h["listed"]):
        out.append(f"<i>You also said YES to {_name(h)}, which can't be a bet: {_e(_why_not(h))}.</i>")
    return out


def _locked(f: dict[str, Any]) -> str:
    lines = [f"🗳 <b>Your horses: {_e(f['venue'])} {_day(f['race_date'])}</b>",
             "🔒 <i>Race 1 has gone: your answers are locked.</i>", ""]
    lines += _ends({**f, "next": []}) or ["No bets today: no horse got a YES."]
    bets = {(b["race_no"], b["horse_no"]) for b in f["bets"]}
    for head, rows in (
            ("Also YES", [h for h in f["horses"] if h["answer"] == "yes"
                          and (h["race_no"], h["horse_no"]) not in bets]),
            ("NO", [h for h in f["horses"] if h["answer"] == "no"]),
            ("No answer", [h for h in f["horses"] if h["answer"] is None])):
        if rows:
            lines.append(f"<b>{head}</b>: " + ", ".join(_name(r) for r in rows))
    return "\n".join(lines + [page_link("desk", f["race_date"], None)])


def _head(f: dict[str, Any]) -> list[str]:
    n, left = len(f["horses"]), sum(h["answer"] is None for h in f["horses"])
    lock = f"They lock when race 1 goes{', ' + f['first_off'] if f.get('first_off') else ''}."
    said = ("No YES or NO yet. " if f.get("again") and left == n else "")
    if left == n:
        count = f"{said}{n} to go through, likeliest winner first."
    elif left:
        count = f"{left} of {n} still to answer."
    else:
        count = f"All {n} answered. You can still change your mind."
    lines = [f"🗳 <b>Your horses: {_e(f['venue'])} {_day(f['race_date'])}</b>",
             f"{count} {lock}"]
    if left == n:
        lines.append(f"<i>Say YES to the ones you would back. {_BETS.get(f['strikes'], _BETS[2])}</i>")
    return lines


def text(f: dict[str, Any]) -> str:
    """The list as it stands. `f` is `jobs/notify_picks.facts`."""
    if f["closed"]:
        return _locked(f)
    if not f["horses"]:
        runs = (f"{f['noted']} of your horses run, and the model has none of them in its top three"
                if f["noted"] else "None of your booked horses runs")
        return "\n".join([f"🗳 <b>Your horses: {_e(f['venue'])} {_day(f['race_date'])}</b>",
                          f"{runs}. Nothing to decide."] + _ends(f)
                         + [page_link("briefing", f["race_date"], None)])
    out = ""
    for limit in CUTS:
        parts = ["\n".join(_head(f))] + [_horse(h, limit) for h in f["horses"]]
        ends = _ends(f)
        if ends:
            parts.append("\n".join(ends))
        out = "\n\n".join(parts) + "\n" + page_link("briefing", f["race_date"], None)
        if visible(out) <= LIMIT:
            break
    return out


def buttons(f: dict[str, Any]) -> list[list[dict[str, str]]] | None:
    """YES and NO for each horse, in the list's order, then for a yes no longer on
    it, so every yes can be taken back; none once it is locked. Data is
    y|date|race|horse|a or r, well inside Telegram's 64 bytes."""
    if f["closed"]:
        return None
    d = f["race_date"].replace("-", "")
    rows = []
    for h in f["horses"] + f["others"]:
        key = f"y|{d}|{h['race_no']}|{h['horse_no']}"
        rows.append([{"text": f"{'✅' if h['answer'] == 'yes' else 'YES'} {h['horse_name']}"[:32],
                      "callback_data": f"{key}|a"},
                     {"text": "✖ NO" if h["answer"] == "no" else "NO",
                      "callback_data": f"{key}|r"}])
    return rows or None
