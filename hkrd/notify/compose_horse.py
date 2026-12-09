"""The words of /horse: one horse on one phone screen (query/horses.profile)."""
from __future__ import annotations

import datetime as dt
import html
from typing import Any

__all__ = ["profile", "profile_buttons", "choices"]


def _e(v: Any) -> str:
    return html.escape(str(v), quote=False)


def _day(date: str) -> str:
    d = dt.date.fromisoformat(date)
    return f"{d.day} {d.strftime('%b')}"


def _place(p: Any, field: Any) -> str:
    return f"{p}/{field}" if p else "–"


def _top(x: dict[str, Any], own: str) -> str:
    """One of a race's first four: place, name (the horse itself in bold), price."""
    # Word by word: str.title() would write KING'S ARROW as "King'S Arrow".
    name = _e(" ".join(w.capitalize() for w in x["horse_name"].split()))
    name = f"<b>{name}</b>" if x["horse_name"] == own else name
    price = f" {x['win_odds']:g}" if x.get("win_odds") else ""
    return f"{x['place']} {name}{price}"


def profile(p: dict[str, Any]) -> str:
    lines = [f"🐎 <b>{_e(p['horse_name'])}</b>" + (f" · {_e(p['trainer'])}" if p.get("trainer") else "")]
    b = p.get("book")
    if b:
        who = " (auto-book)" if b["origin"] == "system" and not b.get("adopted_date") else ""
        lines.append(f"📓 In your book since {_day(b['added_date'])}{who}"
                     + (f" · {_e(b['state'])}" if b.get("state") else ""))
        if b.get("reasoning"):
            text = " ".join(b["reasoning"].split())
            lines.append(f"   “{_e(text[:160] + (' …' if len(text) > 160 else ''))}”")
    if p.get("next"):
        n = p["next"]
        lines.append(f"Next: {_day(n['race_date'])} {_e(n['venue'])} R{n['race_no']} "
                     f"{n.get('distance') or ''}m, #{n['horse_no']}")
    if p["runs"]:
        lines.append("<b>Last runs</b>")
        for r in p["runs"]:
            beaten = (f", {r['lengths_behind']:g}L" if r.get("lengths_behind") and r["place"] != 1
                      else "")
            lines.append(f"{_day(r['race_date'])} {_e(r['venue'])} {r['distance']}m "
                         f"C{_e(r['race_class'])} · {_place(r['place'], r['field_size'])}{beaten}"
                         f" at {r['win_odds']:g} · {_e(r['jockey'] or '')}" if r.get("win_odds")
                         else f"{_day(r['race_date'])} {_e(r['venue'])} {r['distance']}m · "
                              f"{_place(r['place'], r['field_size'])}{beaten}")
            if r.get("top4"):
                lines.append("   " + " · ".join(_top(x, p["horse_name"]) for x in r["top4"]))
    else:
        lines.append("No race run yet.")
    t = p.get("trial")
    if t:
        lines.append(f"Trial {_day(t['trial_date'])} batch {t['trial_no']} · "
                     f"{_place(t.get('place'), t.get('field_size'))} · "
                     f"{_e((t.get('quality_band') or 'trial').lower())}"
                     + (f"\n   {_e(t['comment'])}" if t.get("comment") else ""))
    lines.append(f"Your notes: {p['notes']} run, {p['trial_notes']} trial")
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
