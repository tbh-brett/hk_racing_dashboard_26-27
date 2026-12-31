"""The words of the messages around a meeting (phase 3). Pure: facts from
`query/meeting_facts` in, Telegram HTML out, read on a phone."""
from __future__ import annotations

import datetime as dt
import html
from typing import Any

from hkrd.notify.compose_race import call as race_call, page_link
from hkrd.notify.links import below, race_replay, trial_replay

__all__ = ["card_out", "note_buttons", "eve", "eve_race", "morning", "trials_book",
           "trial_buttons", "comments_in", "declared", "auto_added", "sweep", "entry_buttons"]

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


# The order a declared book is read in: the horses with something to show
# first, then the untested, then the ones gone quiet.
STATE_ORDER = (("WON", "Won"), ("WON_UP", "Won, up in class"), ("RAN_WELL", "Ran well"),
               ("WOKEN", "Woken"), ("NEW", "New"), ("ASLEEP", "Asleep"))


def _book_groups(book: list[dict[str, Any]]) -> list[str]:
    """The declared book by state, each state a heading. New is split into
    the ones you booked and the automatic book's, which you have not judged."""
    groups: list[tuple[str, list[dict[str, Any]]]] = []
    for key, label in STATE_ORDER:
        rows = [b for b in book if b.get("state_key") == key]
        if key == "NEW":
            auto = [b for b in rows if b.get("origin") == "system" and not b.get("both")]
            groups += [("🟦 New, yours", [b for b in rows if b not in auto]),
                       ("🤖 New, auto-book", auto)]
        elif rows:
            groups.append((f"{rows[0]['mark']} {label}", rows))
    groups.append(("📓 Other", [b for b in book
                               if b.get("state_key") not in {k for k, _ in STATE_ORDER}]))
    lines: list[str] = []
    for head, rows in groups:
        if rows:
            lines.append(f"<b>{head}</b> ({len(rows)})")
            lines += [f"R{b['race_no']} #{b['horse_no']} {_e(b['horse_name'])}" for b in rows]
    return lines


def _summary(book: list[dict[str, Any]]) -> str:
    counts = {k: sum(b.get("state_key") == k for b in book) for k, _ in STATE_ORDER}
    bits = [f"{n} {label.lower()}" for (k, label), n in
            zip(STATE_ORDER, counts.values()) if n]
    return " · ".join(bits)


def card_out(f: dict[str, Any]) -> str:
    """Three sections: the races, the book declared (grouped by how each horse
    stands, collapsed -- one tap opens it), the trials worth watching (▶)."""
    lines = [f"📋 <b>Card out: {_e(f['venue'])} {_day(f['race_date'])}</b>",
             f"<i>{len(f['races'])} races</i>", ""]
    for r in f["races"]:
        book = f" · 📓 {r['booked']}" if r.get("booked") else ""
        lines.append(f"<b>R{r['race_no']}</b> {r.get('off_time') or ''} {r.get('distance') or ''}m "
                     f"{_e(_cls(r.get('race_class')))}{book}")
    if f.get("book"):
        lines += ["", f"📓 <b>Your book declared: {len(f['book'])}</b>",
                  f"<i>{_summary(f['book'])}</i>",
                  "<blockquote expandable>" + "\n".join(_book_groups(f["book"])) + "</blockquote>"]
    if f["watch"]:
        lines += ["", "🎬 <b>Trials to watch</b> <i>(no note from you yet)</i>"]
        for w in f["watch"]:
            lines.append(f"<b>R{w['race_no']} #{w['horse_no']} {_e(w['horse_name'])}</b>"
                         f"{' 📓' if w['booked'] else ''} · {BAND.get(w['band'], 'trial')} "
                         f"{_day(w['trial_date'])}"
                         + (f"\n   <i>{_e(_cut(w.get('comment'), 90))}</i>" if w.get("comment") else "")
                         + below(trial_replay(w["trial_date"], w.get("trial_no"), w.get("venue"))))
        lines.append("<i>▶ plays the trial; tap ✎ to write the note (dated now, before the race).</i>")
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
        if r.get("clear_leader"):
            bits.append(f"#{r['clear_leader']['horse_no']} to lead {r['clear_leader']['pct']}%")
        lines.append(f"<b>R{r['race_no']}</b> {r.get('off_time') or ''} {r.get('distance') or ''}m "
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
        lines.append(f"<b>R{n}</b>: " + "; ".join(_e(c) for c in f["changes"][n]))
    return "\n".join(lines)


def _trial_line(r: dict[str, Any]) -> str:
    where = f"{r['place']}/{r['field_size']}" if r.get("place") else "?"
    # How far: what a winner won by, or how far behind it the horse was.
    if r.get("place") == 1 and r.get("won_by_display"):
        where += (" dead heat" if r["won_by_display"] == "DH"
                  else f" won by {r['won_by_display']}")
    elif r.get("margin_display"):
        where += f" {r['margin_display']}"
    return (f"<b>{_e(r['horse_name'])}</b> · batch {r['trial_no']} {_e(r.get('venue') or '')} · "
            f"{where} · {BAND.get(r.get('band'), 'trial')}"
            + (f"\n   <i>{_e(_cut(r.get('comment'), 100))}</i>" if r.get("comment") else "")
            + below(trial_replay(r.get("trial_date"), r.get("trial_no"), r.get("venue"))))


def trials_book(f: dict[str, Any]) -> str:
    standout = f.get("standout") or []
    lines = [f"🏁 <b>Book horses trialled {_day(f['trial_date'])}</b>" if f["rows"]
             else f"🏁 <b>Standout trials {_day(f['trial_date'])}</b>"]
    day = f["trial_date"]
    lines += [_trial_line({**r, "trial_date": day}) for r in f["rows"]]
    if standout:
        # Not booked since 10 Dec 2026: a STANDOUT ran at the price over every
        # trial since 2019. Named, so a horse worth a note is not missed.
        if f["rows"]:
            lines.append("\n⭐ <b>Standout, not in the book</b>")
        lines += [_trial_line({**r, "trial_date": day}) for r in standout]
    lines.append("<i>▶ plays the trial; tap ✎ to write the note on it.</i>")
    lines.append(page_link("trials", f["trial_date"], None))
    return "\n".join(lines)


def comments_in(f: dict[str, Any]) -> str:
    lines = [f"📝 <b>Comments on running are in: {_day(f['race_date'])}</b>"]
    for r in f["rows"]:
        tag = " · your banker" if r["banker"] else ""
        place = f"{r['place']}th" if r.get("place") and r["place"] > 3 else (
            {1: "won", 2: "2nd", 3: "3rd"}.get(r.get("place"), "–"))
        lines.append(f"<b>R{r['race_no']} #{r['horse_no']} {_e(r['horse_name'])}</b> ({place}){tag}"
                     + f"\n   <i>{_e(_cut(r['comment'], 110))}</i>"
                     + below(race_replay(f["race_date"], r["race_no"])))
    if f.get("more"):
        lines.append(f"<i>and {f['more']} more book horses: the Results page has them all.</i>")
    if f["added"]:
        lines.append(f"\n<b>Auto-book added {len(f['added'])}</b>: "
                     + ", ".join(_e(a["horse_name"]) for a in f["added"]))
    lines.append(page_link("results", f["race_date"], None))
    return "\n".join(lines)


def declared(f: dict[str, Any]) -> str:
    """A book horse in a card announced before it was booked or entered."""
    run, entry = f.get("run") or {}, f.get("entry") or {}
    lines = [f"📓 <b>{_e(f['horse_name'])} is declared</b>: {_day(f['race_date'])} "
             f"{_e(run.get('venue') or '')} R{run.get('race_no', '?')} "
             f"{run.get('off_time') or ''}, #{run.get('horse_no', '?')}, "
             f"{run.get('distance') or ''}m {_e(_cls(run.get('race_class')))}"]
    if entry:
        lines.append(f"In your book since {_day(entry['added_date'])}"
                     + (f": “{_e(_cut(entry.get('reasoning'), 120))}”" if entry.get("reasoning") else ""))
    lines.append(page_link("raceday", f["race_date"], run.get("race_no")))
    return "\n".join(lines)


def entry_buttons(entries: list[dict[str, Any]], yes: tuple[str, str],
                  no: tuple[str, str]) -> list[list[dict[str, str]]] | None:
    """Two buttons an entry: (label, kind) for each, data kind|entry id."""
    rows = [[{"text": f"{yes[0]} {e['horse_name']}"[:32], "callback_data": f"{yes[1]}|{e['id']}"},
             {"text": no[0], "callback_data": f"{no[1]}|{e['id']}"}] for e in entries]
    return rows or None


def auto_added(f: dict[str, Any]) -> str:
    lines = [f"🤖 <b>The automatic book added {len(f['entries']) + f['more']}</b> "
             f"from {_day(f['source_date'])}: adopt the ones you want to follow."]
    for x in f["entries"]:
        # source_race reads '2026-12-04 R3' for a run and '2026-12-04 T5' for a trial.
        tail = str(x.get("source_race") or "").split(" ")[-1]
        where = (f"trial batch {tail[1:]}" if tail.startswith("T")
                 else tail if tail.startswith("R") else "")
        lines.append(f"<b>{_e(x['horse_name'])}</b>" + (f" ({where})" if where else "")
                     + f"\n   <i>{_e(_cut(x.get('reasoning'), 90))}</i>")
    if f["more"]:
        lines.append(f"<i>and {f['more']} more on the Blackbook page.</i>")
    lines.append("<i>Adopt makes it yours (it no longer closes after its test); "
                 "Drop retires it.</i>")
    return "\n".join(lines)


def sweep(f: dict[str, Any]) -> str:
    lines = [f"💤 <b>Asleep in your book: {len(f['entries']) + f['more']}</b> "
             "(three starts since booked, never placed)"]
    for x in f["entries"]:
        since = x.get("renewed_date") or x["added_date"]
        lines.append(f"<b>{_e(x['horse_name'])}</b> · since {_day(since)}\n"
                     f"   <i>{_e(_cut(x.get('reasoning'), 80))}</i>")
    if f["more"]:
        lines.append(f"<i>and {f['more']} more on the Blackbook page.</i>")
    lines.append("<i>Keep starts its count again; Retire closes it. Untouched, it stays "
                 "asleep and muted.</i>")
    return "\n".join(lines)
