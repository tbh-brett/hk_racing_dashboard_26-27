"""The words of an answer to a typed question (query/ask): who met whom, a
record split, and runs that meet a condition. Pure: facts in, Telegram HTML out."""
from __future__ import annotations

import html
from typing import Any

from hkrd.notify.compose_horse import _day, run_lines, tag_lines
from hkrd.notify.links import below, race_replay, trial_replay

__all__ = ["head_to_head", "record", "runs", "conditions", "HOW"]

HOW = ("Ask like:\n"
       "• <i>replay storming dragon vs meowth</i> (or /vs storming dragon, meowth)\n"
       "• <i>stats luck is back</i> (or /stats luck is back)\n"
       "• <i>last run run run smart st turf</i> (or /runs run run smart st turf)\n"
       "Conditions: ST / HV, turf / AWT, a trip (1200), a class (C3, G1), going "
       "(good, yielding, wet), last 3.")


def _e(v: Any) -> str:
    return html.escape(str(v), quote=False)


def _name(n: str) -> str:
    return _e(" ".join(w.capitalize() for w in n.split()))


def _finish(place: Any, code: Any) -> str:
    if place:
        n = int(place)
        return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"
    return _e(code or "–")


def _race(r: dict[str, Any]) -> str:
    cls = r.get("race_class")
    cls = f" C{cls}" if cls and str(cls).isdigit() else (f" {cls}" if cls else "")
    track = " AWT" if r.get("surface") == "AWT" else ""
    return f"<b>{_day(r['race_date'])}</b> {_e(r.get('venue') or '')}{track} {r.get('distance') or ''}m{cls}"


def head_to_head(f: dict[str, Any]) -> str:
    a, b = f["a"], f["b"]
    if not f["met"] and not f["trialled"]:
        return f"⚔ <b>{_e(a)} v {_e(b)}</b>\nThey have never met, in a race or a trial."
    lines = [f"⚔ <b>{_e(a)} v {_e(b)}</b>"]
    if f["met"]:
        lines.append(f"<i>Met in {f['met']} race{'s' if f['met'] != 1 else ''}: "
                     f"{_name(a)} in front {f['ahead'][a]}, {_name(b)} {f['ahead'][b]}"
                     + (f" · {f['trialled']} trial{'s' if f['trialled'] != 1 else ''} too"
                        if f["trialled"] else "") + "</i>")
    for r in f["races"]:
        lines += ["", _race(r)]
        for who, place, code, tags in ((a, r["place_a"], r["code_a"], r.get("tags_a")),
                                       (b, r["place_b"], r["code_b"], r.get("tags_b"))):
            lines.append(f"   {_name(who)} <b>{_finish(place, code)}</b>")
            lines += tag_lines(tags, indent="     ")
        lines.append(below(race_replay(r["race_date"], r["race_no"]), indent="  ").lstrip("\n"))
    if f["more"]:
        lines.append(f"<i>and {f['more']} older races.</i>")
    if f["trials"]:
        lines += ["", "🎬 <b>Trials together</b>"]
        for t in f["trials"]:
            lines.append(f"<b>{_day(t['trial_date'])}</b> batch {t['trial_no']} {_e(t.get('venue') or '')}"
                         f" · {_name(a)} {_finish(t['place_a'], None)} · "
                         f"{_name(b)} {_finish(t['place_b'], None)}"
                         + below(trial_replay(t["trial_date"], t["trial_no"], t.get("venue")),
                                 indent="  "))
    return "\n".join(lines)


def record(f: dict[str, Any]) -> str:
    t = f["total"]
    if not t["runs"]:
        return f"📊 <b>{_e(f['horse_name'])}</b>\nNo race run yet."
    lines = [f"📊 <b>{_e(f['horse_name'])}</b>",
             f"<i>{t['runs']} runs since {_day(f['since'])} {f['since'][:4]}: won {t['won']} "
             f"where the tote expected {t['exp']:.1f} · placed {t['placed']}</i>"]
    for title, rows in f["splits"].items():
        if not rows:
            continue
        table = [f"{title:<16}runs  W  3  expW"]
        table += [f"{str(g['label'])[:16]:<16}{g['runs']:>4}{g['won']:>3}{g['placed']:>3}"
                  f"{g['exp']:>6.1f}" for g in rows]
        lines.append("<pre>" + "\n".join(table) + "</pre>")
    lines.append("<i>W wins · 3 first three · expW the wins the final win pool expected.</i>")
    return "\n".join(lines)


def conditions(filters: dict[str, Any]) -> str:
    """The conditions read from a question, in words: 'ST turf 1200m C3 on good'."""
    bits = [filters.get("venue"), {"AWT": "AWT", "Turf": "turf"}.get(filters.get("surface") or ""),
            f"{filters['distance']}m" if filters.get("distance") else None,
            (f"C{filters['race_class']}" if str(filters.get("race_class") or "").isdigit()
             else filters.get("race_class")),
            f"on {filters['going'][0]}" if filters.get("going") else None]
    return " ".join(b for b in bits if b)


def runs(f: dict[str, Any]) -> str:
    cond = conditions(f["filters"])
    head = f"🏇 <b>{_e(f['horse_name'])}</b>" + (f" · {_e(cond)}" if cond else "")
    if not f["runs"]:
        return head + f"\nNo run{' ' + _e(cond) if cond else ''} in its {f['of']} on record."
    shown = len(f["runs"])
    lines = [head, f"<i>The last {str(shown) + ' ' if shown > 1 else ''}of its {f['matched']} "
                   f"run{'s' if f['matched'] != 1 else ''}{' ' + _e(cond) if cond else ''}"
                   f" ({f['of']} in all)</i>"]
    for r in f["runs"]:
        lines += [""] + run_lines(r, f["horse_name"], top4=shown <= 3)
    return "\n".join(lines)
