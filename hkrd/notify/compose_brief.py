"""The words of the messages around a meeting (phase 3). Pure: facts from
`query/meeting_facts` in, Telegram HTML out, read on a phone."""
from __future__ import annotations

import datetime as dt
import html
from typing import Any

from hkrd.notify.compose_race import call as race_call, page_link

__all__ = ["card_out", "note_buttons", "eve", "eve_race", "morning", "trials_book",
           "trial_buttons", "comments_in"]

BAND = {"STANDOUT": "standout", "POSITIVE": "positive", "NEUTRAL": "neutral",
        "NEGATIVE": "negative", "UNTESTED": "untested"}


def _e(v: Any) -> str:
    return html.escape(str(v), quote=False)


def _day(date: str) -> str:
    d = dt.date.fromisoformat(date)
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b')}"


def _cls(c: Any) -> str:
    return f"C{c}" if c and str(c).isdigit() else str(c or "")


def _cut(text: str | None, limit: int = 120) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " …"


def card_out(f: dict[str, Any]) -> str:
    lines = [f"📋 <b>Card out: {_e(f['venue'])} {_day(f['race_date'])}</b>, "
             f"{len(f['races'])} races"]
    for r in f["races"]:
        book = f" · {_e(r['book'])}" if r.get("booked") else ""
        lines.append(f"R{r['race_no']} {r.get('off_time') or ''} {r.get('distance') or ''}m "
                     f"{_e(_cls(r.get('race_class')))}{book}")
    if f["watch"]:
        lines.append("\n<b>Trials to watch</b> (no note from you yet)")
        for w in f["watch"]:
            lines.append(f"R{w['race_no']} #{w['horse_no']} {_e(w['horse_name'])}"
                         f"{' 📓' if w['booked'] else ''} · {BAND.get(w['band'], 'trial')} "
                         f"{_day(w['trial_date'])}: {_e(_cut(w.get('comment'), 80))}")
        lines.append("<i>Tap ✎ to write the note; it is dated now, before the race.</i>")
    lines.append(page_link("trials", f["race_date"], None))
    return "\n".join(lines)


def note_buttons(rows: list[dict[str, Any]]) -> list[list[dict[str, str]]] | None:
    """✎ buttons for trial notes: n|trial date|batch|horse name (inside 64 bytes)."""
    taps = []
    for w in rows:
        data = f"n|{w['trial_date'].replace('-', '')}|{w['trial_no']}|{w['horse_name']}"
        if len(data.encode("utf-8")) <= 64:
            label = (f"✎ #{w['horse_no']} {w['horse_name']}" if w.get("horse_no")
                     else f"✎ {w['horse_name']}")
            taps.append({"text": label[:40], "callback_data": data})
    return [taps[i:i + 2] for i in range(0, len(taps), 2)] or None


trial_buttons = note_buttons


def eve(f: dict[str, Any]) -> str:
    lines = [f"🌙 <b>Tomorrow: {_e(f['venue'])} {_day(f['race_date'])}</b>, "
             f"{len(f['races'])} races. Each race follows, silently."]
    for r in f["races"]:
        bits = [f"{r['reasons']} reason{'s' if r['reasons'] != 1 else ''} to read"]
        if r["booked"]:
            bits.append(f"{r['booked']} book")
        if r.get("lone_leader"):
            bits.append(f"lone leader #{r['lone_leader']}")
        lines.append(f"R{r['race_no']} {r.get('off_time') or ''} {r.get('distance') or ''}m "
                     f"{_e(_cls(r.get('race_class')))} · " + " · ".join(bits))
    lines.append("<i>No prices yet: the tote's first real money is after midnight.</i>")
    return "\n".join(lines)


def eve_race(f: dict[str, Any]) -> str:
    text = race_call(f).replace("🏇 ", "🌙 Eve · ", 1)
    if f.get("reasons"):
        extra = "\n".join(f"• {_e(_cut(x, 140))}" for x in f["reasons"][:5])
        text = text.replace("\n<a href=", f"\n<b>Why read it</b>\n{extra}\n<a href=", 1)
    return text


def morning(f: dict[str, Any], *, venue: str = "", first_off: str = "") -> str:
    if not f["changes"]:
        return (f"☀️ <b>Race day{(': ' + _e(venue)) if venue else ''}</b>"
                f"{(', R1 ' + first_off) if first_off else ''}. No changes overnight to the "
                "fields the eve briefing showed.")
    lines = [f"☀️ <b>Race day{(': ' + _e(venue)) if venue else ''}: changed overnight</b>"]
    for n in sorted(f["changes"]):
        lines.append(f"R{n}: " + "; ".join(_e(c) for c in f["changes"][n]))
    return "\n".join(lines)


def trials_book(f: dict[str, Any]) -> str:
    lines = [f"🏁 <b>Book horses trialled {_day(f['trial_date'])}</b>"]
    for r in f["rows"]:
        where = f"{r['place']}/{r['field_size']}" if r.get("place") else "?"
        # How far: what a winner won by, or how far behind it the horse was.
        if r.get("place") == 1 and r.get("won_by_display"):
            where += (" dead heat" if r["won_by_display"] == "DH"
                      else f" won by {r['won_by_display']}")
        elif r.get("margin_display"):
            where += f" {r['margin_display']}"
        lines.append(f"{_e(r['horse_name'])} · batch {r['trial_no']} {_e(r.get('venue') or '')} · "
                     f"{where} · {BAND.get(r.get('band'), 'trial')}"
                     + (f"\n   {_e(_cut(r.get('comment'), 100))}" if r.get("comment") else ""))
    lines.append("<i>Tap ✎ to write the note on a trial.</i>")
    lines.append(page_link("trials", f["trial_date"], None))
    return "\n".join(lines)


def comments_in(f: dict[str, Any]) -> str:
    lines = [f"📝 <b>Comments on running are in: {_day(f['race_date'])}</b>"]
    for r in f["rows"]:
        tag = " · your banker" if r["banker"] else ""
        place = f"{r['place']}th" if r.get("place") and r["place"] > 3 else (
            {1: "won", 2: "2nd", 3: "3rd"}.get(r.get("place"), "–"))
        lines.append(f"R{r['race_no']} #{r['horse_no']} {_e(r['horse_name'])} ({place}){tag}: "
                     f"{_e(_cut(r['comment'], 110))}")
    if f.get("more"):
        lines.append(f"<i>and {f['more']} more book horses: the Results page has them all.</i>")
    if f["added"]:
        lines.append(f"\n<b>Auto-book added {len(f['added'])}</b>: "
                     + ", ".join(_e(a["horse_name"]) for a in f["added"]))
    lines.append(page_link("results", f["race_date"], None))
    return "\n".join(lines)
