"""The words of /horse: one horse on one phone screen (query/horses.profile)."""
from __future__ import annotations

import datetime as dt
import html
from typing import Any

from hkrd.notify.links import play, race_replay, trial_replay

__all__ = ["profile", "profile_buttons", "choices", "run_lines", "tag_lines"]


def _e(v: Any) -> str:
    return html.escape(str(v), quote=False)


def _day(date: str) -> str:
    d = dt.date.fromisoformat(date)
    return f"{d.day} {d.strftime('%b')}"


def _place(p: Any, field: Any) -> str:
    return f"{p}/{field}" if p else "–"


def _name(name: str) -> str:
    # Word by word: str.title() would write KING'S ARROW as "King'S Arrow".
    return _e(" ".join(w.capitalize() for w in name.split()))


def _how(x: dict[str, Any]) -> str:
    """Gate, weight carried and running positions: '· gate 3 · 133lb · ran 2-2-1'."""
    bits = []
    if x.get("draw"):
        bits.append(f"gate {x['draw']}")
    if x.get("weight"):
        bits.append(f"{x['weight']}lb")
    if x.get("positions"):
        bits.append("ran " + "-".join(str(p) for p in x["positions"]))
    return "".join(f" · {b}" for b in bits)


def _top(x: dict[str, Any], own: str) -> str:
    """One of a race's first four, on its own line: place, name (the horse itself
    in bold), price, gate, weight, where it raced."""
    name = f"<b>{_name(x['horse_name'])}</b>" if x["horse_name"] == own else _name(x["horse_name"])
    price = f" {x['win_odds']:g}" if x.get("win_odds") else ""
    return f"   {x['place']} {name}{price}{_how(x)}"


def tag_lines(tags: dict[str, list[str]] | None, indent: str = "   ") -> list[str]:
    """The run's tags from the results scrape: a vet finding on its own line
    first (🩺), then the trip (⚑) -- what the Form Guide's chips say."""
    out = []
    if tags and tags.get("vet"):
        out.append(f"{indent}🩺 <b>{_e(' · '.join(tags['vet']))}</b>")
    if tags and tags.get("trip"):
        out.append(f"{indent}⚑ {_e(' · '.join(tags['trip']))}")
    return out


def run_lines(r: dict[str, Any], own: str, *, top4: bool = True) -> list[str]:
    """One past run (query/horses.run_detail): the race and how it finished; the
    rider, gate, weight and running positions; its tags from the results scrape;
    the replay; the first four, one a line; his note. Shared by /horse and /runs."""
    beaten = (f", {r['lengths_behind']:g}L" if r.get("lengths_behind") and r["place"] != 1 else "")
    track = " AWT" if r.get("surface") == "AWT" else ""
    head = (f"<b>{_day(r['race_date'])}</b> {_e(r['venue'] or '')}{track} {r['distance']}m"
            + (f" C{_e(r['race_class'])}" if r.get("race_class") else "")
            + f" · <b>{_place(r['place'], r['field_size'])}</b>{beaten}"
            + (f" at {r['win_odds']:g}" if r.get("win_odds") else ""))
    out = [head]
    how = ((_e(r["jockey"]) if r.get("jockey") else "") + _how(r)).lstrip(" ·")
    if how:
        out.append(f"   {how}")
    out += tag_lines(r.get("tags"))
    video = race_replay(r["race_date"], r["race_no"])
    if video:
        out.append(f"  {play(video).strip()}")
    if top4 and r.get("top4"):
        out += [_top(x, own) for x in r["top4"]]
    if r.get("note"):
        out.append(f"   ✎ <i>{_e(r['note'])}</i>")
    return out


def profile(p: dict[str, Any]) -> str:
    """Sections: who and the book, next race, last three runs (▶ each), the
    latest trial (▶), with his own notes beside the runs they are about."""
    lines = [f"🐎 <b>{_e(p['horse_name'])}</b>" + (f" · {_e(p['trainer'])}" if p.get("trainer") else "")]
    b = p.get("book")
    if b:
        who = " (auto-book)" if b["origin"] == "system" and not b.get("adopted_date") else ""
        lines.append(f"📓 In your book since {_day(b['added_date'])}{who}"
                     + (f" · {_e(b['state'])}" if b.get("state") else ""))
        if b.get("reasoning"):
            text = " ".join(b["reasoning"].split())
            lines.append(f"   <i>“{_e(text[:160] + (' …' if len(text) > 160 else ''))}”</i>")
    if p.get("next"):
        n = p["next"]
        lines.append(f"⏭ Next: {_day(n['race_date'])} {_e(n['venue'])} R{n['race_no']} "
                     f"{n.get('distance') or ''}m, #{n['horse_no']}")
    lines += ["", "🏇 <b>Last runs</b>"]
    if p["runs"]:
        for i, r in enumerate(p["runs"]):
            lines += ([""] if i else []) + run_lines(r, p["horse_name"])
    else:
        lines.append("No race run yet.")
    t = p.get("trial")
    if t:
        note = (t.get("note") or {}).get("note")
        lines += ["", "🎬 <b>Latest trial</b>",
                  f"<b>{_day(t['trial_date'])}</b> batch {t['trial_no']} {_e(t.get('venue') or '')} · "
                  f"<b>{_place(t.get('place'), t.get('field_size'))}</b> · "
                  f"{_e((t.get('quality_band') or 'trial').lower())}"]
        if t.get("comment"):
            lines.append(f"   {_e(t['comment'])}")
        video = trial_replay(t["trial_date"], t["trial_no"], t.get("venue"))
        if video:
            lines.append(f"  {play(video).strip()}")
        if note:
            lines.append(f"   ✎ <i>{_e(note)}</i>")
    lines += ["", f"<i>Your notes: {p['notes']} run, {p['trial_notes']} trial · ▶ plays HKJC's replay</i>"]
    return "\n".join(lines)


def profile_buttons(p: dict[str, Any]) -> list[list[dict[str, str]]]:
    name = p["horse_name"]
    row = [{"text": "✎ Note", "callback_data": f"hn|{name}"}]
    if not p.get("book"):
        row.insert(0, {"text": "📓 Book", "callback_data": f"hb|{name}"})
    return [row]


def choices(kind: str, names: list[str]) -> list[list[dict[str, str]]]:
    """One button a name: hp (profile), hb (book), hn (note)."""
    taps = [{"text": n, "callback_data": f"{kind}|{n}"} for n in names
            if len(f"{kind}|{n}".encode("utf-8")) <= 64]
    return [taps[i:i + 2] for i in range(0, len(taps), 2)]
