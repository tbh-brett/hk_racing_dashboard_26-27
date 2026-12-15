"""The words of the race-day messages (docs/proposal-messenger.md, phase 1).

Pure: facts from `query/race_facts` in, Telegram HTML out. Read on a phone and
nowhere else, so a call carries its own numbers, tables stay within about 30
characters inside <pre> (the width a phone shows without wrapping), and every
horse a call names carries what it is (book state, the Screen's rank) and the
record of the tier it was named for.

No money of the owner's appears anywhere: prices, chances and pool sizes only.
"""
from __future__ import annotations

import html
from typing import Any

from hkrd.notify import setting
from hkrd.notify.links import below, play, race_replay, trial_replay

__all__ = ["call", "call_buttons", "late_block", "off_stamp", "change", "result",
           "result_buttons", "night", "nudge", "page_link", "VERDICT_BUTTONS"]

# The banker review's verdicts as buttons, by whether the banker placed; the
# keys are query/banker_review.VERDICTS', which also refuses one the result
# contradicts.
VERDICT_BUTTONS = {
    True: (("right_paid", "✓ Read it right"), ("lucky", "🍀 Wrong, placed anyway"),
           ("unsure", "? Can't tell")),
    False: (("right_beaten", "✓ Right, beaten fairly"), ("circumstances", "⚠ Circumstances"),
            ("mistake", "✗ Misread it"), ("unsure", "? Can't tell")),
}

BASE_URL = "https://hkrd.fly.dev"
WATCH_BANDS = ("STANDOUT", "POSITIVE")    # a trial worth a line in a call
GAP_POINTS = 5.0                          # a model-v-place-pool gap worth a line
# HKJC's incident lines that say nothing about the run (query/raceday's _ROUTINE
# keeps the same ones off the page's flags).
ROUTINE = ("no report", "sent for sampling", "passed a veterinary", "jumped fairly")


def _e(value: Any) -> str:
    return html.escape(str(value), quote=False)


def _pct(v: float | None) -> str:
    return "  –" if v is None else f"{v:3.0f}%"


def _odds(v: float | None) -> str:
    return "  –" if v is None else (f"{v:4.1f}" if v < 100 else f"{v:4.0f}")


def _money(v: float) -> str:
    return f"${v / 1e6:.1f}m" if v >= 1e6 else f"${v / 1e3:.0f}k"


def page_link(page: str, date: str, race_no: int | None) -> str:
    base = (setting("HKRD_PUBLIC_URL") or BASE_URL).rstrip("/")
    race = f"&race={race_no}" if race_no else ""
    return f'<a href="{base}/pages/{page}.html?date={date}{race}">open on the dashboard</a>'


def _head(f: dict[str, Any]) -> str:
    cls = f.get("race_class")
    cls = f"C{cls}" if cls and str(cls).isdigit() else (cls or "")
    track = "AWT " if f.get("surface") == "AWT" else ""
    return (f"<b>R{f['race_no']} · {_e(f.get('venue') or '')} {track}{f.get('distance') or ''}m "
            f"{_e(cls)}</b>\n<i>{f.get('field_size')} runners · off {_e(f.get('off_time') or '?')}</i>")


ORIGIN = {"system": " 🤖", "both": " 🔷", "note": ""}


def _book_line(r: dict[str, Any]) -> str:
    """A book horse in two lines: who it is and how it stands, then its price
    against the model and the place pool, with its tier's record in italics."""
    b = r["book"]
    state = f" · {_e(b['state_label'])}" if b.get("state_label") else ""
    note = " ✎" if b.get("note") else ""
    last = r.get("last_run") or {}
    replay = below(race_replay(last.get("race_date"), last.get("race_no")), "▶ last run")
    nums = ((f"{_odds(r.get('win_odds')).strip()} · " if r.get("win_odds") else "")
            + f"model {_pct(r.get('model_pct')).strip()}"
            + (f" · place pool {_pct(r.get('pool_place_pct')).strip()}"
               if r.get("pool_place_pct") is not None else ""))
    out = (f"{b['mark']} <b>#{r['horse_no']} {_e(r['horse_name'])}</b>{state}"
           f"{ORIGIN.get(b['origin'], '')}{note}\n   {nums}")
    rec = b.get("record")
    if b.get("tier"):
        out += (f"\n   <i>{_e(b['tier'])} · {_e(b.get('action') or '')}"
                + (f" · {rec['won']}/{rec['runs']} won v {rec['expected']} {_e(rec['label'])}"
                   if rec else "") + "</i>")
    return out + replay


def call(f: dict[str, Any], *, link: bool = True) -> str:
    """The race call, in sections: the book, the Screen's four against the
    pools, then -- collapsed, one tap to open -- what was said, trials worth a
    look and the money in the pools. Asleep book horses share one line."""
    runners = f["runners"]
    lines = [f"🏇 {_head(f)}"]
    book = [r for r in runners if r["book"]]
    awake = [r for r in book if r["book"].get("state") != "ASLEEP"]
    asleep = [r for r in book if r["book"].get("state") == "ASLEEP"]
    if book:
        lines += ["", "📓 <b>Your book</b>"] + [_book_line(r) for r in awake]
        if asleep:
            lines.append("💤 <i>asleep: " + ", ".join(
                f"#{r['horse_no']} {_e(r['horse_name'])}" for r in asleep) + "</i>")
    four = sorted((r for r in runners if r["screen_rank"]), key=lambda r: r["screen_rank"])
    if four:
        table = ["SCREEN  tote  win  plc pool"]
        for r in four:
            table.append(f"#{r['horse_no']:<4} {_odds(r['win_odds'])} {_pct(r['model_pct'])}"
                         f" {_pct(r['model_place_pct'])} {_pct(r['pool_place_pct'])}")
        lines += ["", "📊 <b>Screen four</b>", "<pre>" + "\n".join(table) + "</pre>"]
    gaps = sorted((r for r in runners if r.get("place_gap") is not None
                   and abs(r["place_gap"]) >= GAP_POINTS), key=lambda r: -abs(r["place_gap"]))[:2]
    for r in gaps:
        lines.append(f"<b>Gap</b> #{r['horse_no']} place: pool {r['pool_place_pct']:.0f}% "
                     f"v model {r['model_place_pct']:.0f}%")
    if f.get("pairs"):
        lines.append("<b>QPL top</b> " + " · ".join(
            f"{p['horse_nos'][0]}-{p['horse_nos'][1]} {p['prob']:.0f}%" for p in f["pairs"]))
    more = []
    said = sorted((r for r in runners if r["said"]),
                  key=lambda r: (not (r["book"] or r["screen_rank"]), -len(r["said"])))[:5]
    if said:
        more.append("💬 <b>Said</b>")
        more += [f"#{r['horse_no']} " + ", ".join(_e(s) for s in r["said"][:3]) for r in said]
    watch = [w for w in f.get("watch") or [] if w.get("band") in WATCH_BANDS][:3]
    if watch:
        more.append("🎬 <b>Trials to watch</b>")
        more += [f"#{w['horse_no']} {_e(w['horse_name'])} · {w['band'].lower()} "
                 f"{w['trial_date'][8:]}/{w['trial_date'][5:7]}, no note"
                 + below(trial_replay(w['trial_date'], w.get('trial_no'), w.get('venue')))
                 for w in watch]
    if f.get("money"):
        more.append("💰 <b>Money</b> " + " · ".join(f"{k} {_money(v)}" for k, v in f["money"].items())
                    + (f" · {_e(f['band'])} race" if f.get("band") else ""))
    if more:
        lines += ["", "<blockquote expandable>" + "\n".join(more) + "</blockquote>"]
    if link:
        lines.append(page_link("raceday", f["race_date"], f["race_no"]))
    return "\n".join(lines)


def _compact(date: str) -> str:
    return date.replace("-", "")


def call_buttons(f: dict[str, Any]) -> list[list[dict[str, str]]]:
    """Banker taps for the horses the call named (the Screen's four first, then
    the book), Other for any number, and Pass. Callback data stays well inside
    Telegram's 64 bytes: kind|date|race|horse."""
    d, n = _compact(f["race_date"]), f["race_no"]
    named = sorted((r for r in f["runners"] if r["book"] or r["screen_rank"]),
                   key=lambda r: (r["screen_rank"] or 9, r["horse_no"]))[:6]
    taps = [{"text": f"Banker #{r['horse_no']}", "callback_data": f"b|{d}|{n}|{r['horse_no']}"}
            for r in named]
    rows = [taps[i:i + 3] for i in range(0, len(taps), 3)]
    rows.append([{"text": "Other #", "callback_data": f"o|{d}|{n}"},
                 {"text": "Pass", "callback_data": f"x|{d}|{n}"}])
    return rows


def result_buttons(f: dict[str, Any]) -> list[list[dict[str, str]]] | None:
    """The review's verdicts for each banker claimed in the race, two to a row,
    then 📓 Book a horse and ✎ Note a run (jobs/notify_book) on every result."""
    d, n = _compact(f["race_date"]), f["race_no"]
    rows: list[list[dict[str, str]]] = []
    for c in f.get("claims") or []:
        taps = [{"text": f"#{c['horse_no']} {label}",
                 "callback_data": f"v|{d}|{n}|{c['horse_no']}|{key}"}
                for key, label in VERDICT_BUTTONS[bool(c["placed"])]]
        rows += [taps[i:i + 2] for i in range(0, len(taps), 2)]
    rows.append([{"text": "📓 Book a horse", "callback_data": f"bk|{d}|{n}"},
                 {"text": "✎ Note a run", "callback_data": f"nk|{d}|{n}"}])
    return rows


def late_block(moves: list[dict[str, Any]], names: dict[int, str]) -> str:
    """The last ten minutes for the horses the call named. Attention, not a tip:
    the tote pays the final dividend whenever the bet was struck."""
    shown = sorted((m for m in moves if m.get("pct") is not None), key=lambda m: -abs(m["pct"]))[:5]
    if not shown:
        return "\n\n⏱ <b>Last 10 min</b>: no capture yet"
    rows = []
    for m in shown:
        arrow = "▲ backed" if m["pct"] < 0 else ("▼ eased" if m["pct"] > 0 else "· flat")
        rows.append(f"#{m['horse_no']:<3} {_odds(m['from'])} → {_odds(m['now'])} "
                    f"{m['pct']:+4.0f}% {arrow}")
    return ("\n\n⏱ <b>Last 10 min</b> (look, don't chase)\n<pre>" + "\n".join(rows) + "</pre>")


def off_stamp(closed_at: str) -> str:
    return f"\n\n🔒 <b>Off {closed_at[11:16]}</b>: pool shut, claims locked."


def change(race_no: int, changes: list[str]) -> str:
    return (f"⚠ <b>R{race_no} changed</b> since its call\n"
            + "\n".join(_e(c) for c in changes))


def _cut(text: str, limit: int) -> str:
    """Cut at a word, and say so: a stewards' line stopped mid-word reads as a fault."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + " …"


def _who(r: dict[str, Any]) -> str:
    bits = []
    if r.get("screen_rank"):
        bits.append(f"Screen {r['screen_rank']}")
    if r.get("book"):
        after = r.get("state_after") or {}
        b = r["book"]
        label = after.get("label") or b.get("state_label") or b.get("tier") or "book"
        bits.append(f"{after.get('mark') or b['mark']} {label}")
    return " · ".join(bits)


def result(f: dict[str, Any], *, link: bool = True) -> str:
    """The first four, then the book and the Screen's four behind them, your
    bankers, the stewards' lines (collapsed) and the next race as the double
    priced it -- with the replay one tap away."""
    ran = [r for r in f["runners"] if r.get("place")]
    ran.sort(key=lambda r: r["place"])
    lines = [f"🏁 <b>R{f['race_no']} result</b>"]
    if (video := race_replay(f["race_date"], f["race_no"])):
        lines.append(play(video, "▶ replay").strip())
    for r in ran[:4]:
        who = _who(r)
        lines.append(f"<b>{r['place']}</b> #{r['horse_no']} {_e(r['horse_name'])} "
                     f"{_odds(r['win_odds']).strip()}" + (f" · {who}" if who else ""))
    others = [r for r in ran[4:] if r.get("book") or r.get("screen_rank")]
    if others:
        lines += ["", "<b>Behind them</b>"]
        lines += [f"{r['place']}th #{r['horse_no']} {_e(r['horse_name'])} · {_who(r)}" for r in others]
    if f.get("claims"):
        lines += ["", "<b>Your banker</b>"]
    for c in f.get("claims") or []:
        lines.append(f"#{c['horse_no']} {_e(c['horse_name'])}: "
                     + ("placed ✓" if c["placed"] else "missed ✗")
                     + (" · review below" if f.get("review_open", True) else ""))
    interest = set(f["context"]["interest"]) | {r["horse_no"] for r in ran[:1]}
    incidents = [r for r in ran if r["horse_no"] in interest and r.get("incident")
                 and not r["incident"].strip().lower().startswith(ROUTINE)]
    if incidents:
        lines += ["", "<blockquote expandable>⚑ <b>Stewards</b>\n" + "\n".join(
            f"#{r['horse_no']}: {_e(_cut(r['incident'], 220))}" for r in incidents)
            + "</blockquote>"]
    s = f.get("second")
    if s and s.get("runners"):
        lines.append("")
        lines.append(f"<i>R{s['race_no']} as the double pool priced it: " + " · ".join(
            f"#{x['horse_no']} {x['implied_pct']:.0f}%" for x in s["runners"])
            + " (win pool now: " + "/".join(
            f"{x['win_pct']:.0f}" if x.get("win_pct") is not None else "–"
            for x in s["runners"]) + ")</i>")
    if link:
        lines.append(page_link("results", f["race_date"], f["race_no"]))
    return "\n".join(lines)


def nudge(race_no: int) -> str:
    return (f"⏳ <b>R{race_no}</b> is 15 minutes out and has no answer from you: "
            "Banker or Pass?")


def night(f: dict[str, Any], *, link: bool = True) -> str:
    """The meeting counted against what the final prices expected."""
    lines = [f"🌙 <b>{_e(f['venue'])} {f['race_date']}</b>", f"<i>{f['races']} races run</i>",
             "", "🏆 <b>Winners</b>", "<pre>"]
    for w in f["winners"]:
        rank = f"S{w['screen_rank']}" if w.get("screen_rank") else "  "
        lines.append(f"R{w['race_no']:<2} #{w['horse_no']:<2} {_odds(w['win_odds'])} {rank} "
                     f"{w['horse_name'][:16]}")
    lines.append("</pre>")
    g = f["groups"]
    label = {"book": "📓 Your book", "screen": "📊 Screen four", "top": "🥇 Screen's top pick"}
    lines.append("📈 <b>Against the price</b>")
    for key in ("book", "screen", "top"):
        x = g[key]
        if x["runs"]:
            lines.append(f"{label[key]} ({x['runs']} ran)\n   won <b>{x['won']}</b> v {x['exp_won']}"
                         f" · placed <b>{x['placed']}</b> v {x['exp_placed']}")
    lines.append("<i>v = what the final win and place pools expected.</i>")
    a = f.get("answers")
    if a:
        lines += ["", "🙋 <b>You</b>"]
        lines.append(f"Answered {a['answered']} of {f['races']} races: "
                     f"{a['banker']} banker{'s' if a['banker'] != 1 else ''}, "
                     f"{a['pass']} pass{'es' if a['pass'] != 1 else ''}"
                     + (f" · R{', R'.join(map(str, a['unanswered']))} unanswered"
                        if a["unanswered"] else ""))
    if f.get("to_review"):
        lines.append(f"Reviews waiting: {len(f['to_review'])} "
                     f"({', '.join(f['to_review'])}): the buttons are under each result.")
    if link:
        lines.append(page_link("results", f["race_date"], None))
    return "\n".join(lines)
