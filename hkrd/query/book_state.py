"""What a book horse has done since it was booked: its STATE, and its class
ladder read off the ET figure.

Asked for on 7 Dec 2026, after the blackbook review (`Claude outputs/
2026-12-07-blackbook-review.md`). The book had 248 live entries of the owner's
and 94 of the system's; November's races carried about four book horses each,
all one teal, and nothing on the page told a horse that had placed twice since
it was booked from one that had done nothing in five starts. Two rules were
doing that job badly:

  STALE ("three starts without a win") muted horses that went on to win 25
  where the price expected 20.2, and
  WON OUT closed a horse for good when it won, so RISING PHOENIX ran 2nd at
  66/1 back in its class while the book read it as closed.

So the state is read off the runs, not typed, and it is one of:

    NEW       fewer than three starts since booked (or renewed), not placed
    RAN_WELL  placed since booked, no win yet
    WON       won since booked, racing in the class it won in or lower
    WON_UP    won since booked, racing above the class it last won in
    ASLEEP    three starts since booked and never placed, and nothing has
              changed since its last run that is worth a second look
    WOKEN     asleep by the count, but something has changed: a drop in
              class, gear on for the first time, gear taken off, or the
              owner's trial note since its last run

Measured on production's 7 Dec copy (yours and adopted entries live at the
race, April to 6 Dec, win A/E / place A/E against the closing tote):

    NEW 579 starts 1.00 / 1.03     RAN_WELL 237 1.24 / 1.07
    WON 97 1.00 / 0.82             WON_UP 58 0.81 / 0.80
    ASLEEP 70 0.23 / 0.64          WOKEN 40 1.34 / 1.11

The states were drawn on the runs they are scored on, so this is a reading
order, not an edge, and the price has every one of them. A state is a colour
on the name (`web/assets/book-origin.stateClass`), never a filter: nothing here
takes a horse off a card or closes an entry. Closing stays the owner's button.

Trip and surface changes were tried as wake signals and left out: a trip change
came up in 31 of 80 asleep starts from September to November and the horses it
woke did no better than the rest. Gear coming off was the owner's addition
(7 Dec): across every runner since Sep 2024, all gear off won 30 where the
price expected 25.7 and some gear off 123 against 112.6 -- a shade over the
price, inside the noise, and a fair reason to look again.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from hkrd.derive.features import class_num
from hkrd.derive.gear import parse_pieces
from hkrd.store.connect import Connection

__all__ = ["STATES", "LABEL", "ASLEEP_AFTER", "LADDER_DAYS", "rank", "class_label",
           "reading", "window", "wake_reasons", "classify", "for_rows", "current",
           "ladder", "for_entry"]

STATES = ("NEW", "RAN_WELL", "WON", "WON_UP", "ASLEEP", "WOKEN")
LABEL = {"NEW": "New", "RAN_WELL": "Ran well", "WON": "Won",
         "WON_UP": "Won, up in class", "ASLEEP": "Asleep", "WOKEN": "Woken"}

# Starts since booking with no place before a horse goes to sleep. The same
# three the system's own entries are tested over (`query/auto_book`), and the
# count the old STALE mark used -- but counting places, not wins: from the
# fourth start, "never placed" won 5 where 6.4 were expected while "never won"
# won 25 where 20.2 were.
ASLEEP_AFTER = 3

# The class ladder looks back two years: long enough for a horse to have been
# up and down a class, short enough to be the same horse.
LADDER_DAYS = 730

_SYSTEM_NOTE = "System:"


# ── classes ─────────────────────────────────────────────────────────────────

def rank(race_class: object) -> float | None:
    """A class as a number, higher meaning an easier race: Class 1 is 1, Class
    5 is 5, Griffin 6, Group and the 4YO series 0 (`derive/features.class_num`,
    the coding the model was fitted on). None for a race with no class, which
    must never read as a Group race."""
    if race_class is None or not str(race_class).strip():
        return None
    return class_num(race_class)


def class_label(race_class: object) -> str:
    """'Class 4' for a numbered class, the race's own words otherwise."""
    s = str(race_class or "").strip()
    return f"Class {s}" if s in {"1", "2", "3", "4", "5"} else (s or "no class")


def reading(figure: float | None) -> str | None:
    """The Form Guide's words for an average figure in one class: 102 and over
    runs like a placed horse (a third-placed horse's median is 102.3), under 98
    is two lengths or more behind the middle (docs/decisions.md, et-v6.0)."""
    if figure is None:
        return None
    if figure >= 102:
        return "runs like a placed horse"
    if figure >= 98:
        return "mid-field"
    return "behind"


# ── the rule ────────────────────────────────────────────────────────────────

def window(entry: dict[str, Any], past: Sequence[tuple], before: str) -> list[tuple]:
    """The finished runs that count for an entry, oldest first: after it was
    booked (or renewed, once that has happened), before `before`, the run it
    was booked off left out. `past` is (race_date, race_no, place, race_class,
    ...) oldest first. The same window the tier's start count always used."""
    renewed = entry.get("renewed_date")
    renewed = renewed if renewed and renewed < before else None
    out = []
    for run in past:
        d, no = run[0], run[1]
        if d >= before:
            break
        if (d <= renewed) if renewed else (d < entry["added_date"]):
            continue
        if d == entry.get("source_date") and no == entry.get("source_race_no"):
            continue
        out.append(run)
    return out


def wake_reasons(*, last_class: object, today_class: object, gear: str | None,
                 note: bool) -> list[str]:
    """What has changed since the horse's last run that is worth a second look,
    in words, or [] when nothing has. The gear is today's string as HKJC
    publishes it: `B1` first time, `B-` taken off (`derive/gear`)."""
    out = []
    last, today = rank(last_class), rank(today_class)
    if last is not None and today is not None and today > last:
        out.append(f"down to {class_label(today_class)}")
    pieces = parse_pieces(gear)
    off = [p for p in pieces if p.state == "off"]
    first = [p for p in pieces if p.state == "first"]
    if off and len(off) == len(pieces):
        out.append("all gear off")
    elif off:
        out.append(", ".join(p.name for p in off) + " off")
    if first:
        out.append(", ".join(p.name for p in first) + " first time")
    if note:
        out.append("your trial note")
    return out


def _short(d: str) -> str:
    """'12 Jul' -- the page's own compact date, without a platform strftime flag."""
    return f"{int(d[8:10])} {dt.date.fromisoformat(d).strftime('%b')}"


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def classify(entry: dict[str, Any], past: Sequence[tuple], before: str, *,
             today_class: object = None, last_class: object = None,
             gear: str | None = None, note: bool = False) -> dict[str, Any]:
    """One entry's state as at a race on `before` (or as it stands, with
    `before` tomorrow). `today_class` is the class of the race it is in;
    `last_class` the class of the horse's last run, whether or not it counts
    for the entry; `gear` today's gear; `note` the owner's trial note since the
    last run."""
    runs = window(entry, past, before)
    wins = [r for r in runs if r[2] == 1]
    placed = [r for r in runs if r[2] is not None and r[2] <= 3]
    n = len(runs)
    wake: list[str] = []
    won = None
    if wins:
        w = wins[-1]
        won = {"race_date": w[0], "race_no": w[1], "race_class": w[3]}
        up = rank(today_class) is not None and rank(w[3]) is not None \
            and rank(today_class) < rank(w[3])
        state = "WON_UP" if up else "WON"
        text = (f"won {class_label(w[3])} {_short(w[0])} since booked"
                + (f"; up in class today ({class_label(today_class)})" if up else ""))
    elif placed:
        best = min(r[2] for r in placed)
        p = [r for r in placed if r[2] == best][-1]     # the latest at its best
        state = "RAN_WELL"
        text = f"placed since booked: {_ordinal(p[2])} {_short(p[0])}"
    elif n >= ASLEEP_AFTER:
        wake = wake_reasons(last_class=last_class, today_class=today_class,
                            gear=gear, note=note)
        state = "WOKEN" if wake else "ASLEEP"
        text = (f"{n} starts since booked, never placed"
                + (f"; woken: {', '.join(wake)}" if wake else ""))
    else:
        state = "NEW"
        text = (f"{n} start{'' if n == 1 else 's'} since booked, not placed yet"
                if n else "not run since booked")
    return {"state": state, "label": LABEL[state], "starts": n,
            "placed": len(placed), "wins": len(wins), "won": won,
            "wake": wake, "text": text}


# ── reading the database ────────────────────────────────────────────────────

def _marks(n: int) -> str:
    return ",".join("?" * n)


def _history(conn: Connection, names: list[str]) -> dict[str, list[tuple]]:
    """Every run per horse, oldest first, as (race_date, race_no, place,
    race_class, gear) -- a race not yet run carries no place."""
    out: dict[str, list[tuple]] = defaultdict(list)
    for r in conn.execute(
            f"SELECT r.horse_name, r.race_date, r.race_no, r.place, a.race_class, r.gear "
            f"FROM runners r LEFT JOIN races a USING (race_date, race_no) "
            f"WHERE r.horse_name IN ({_marks(len(names))}) "
            f"ORDER BY r.race_date, r.race_no", names):
        out[r[0]].append((r[1], r[2], r[3], r[4], r[5]))
    return out


def _note_days(conn: Connection, names: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for r in conn.execute(
            f"SELECT horse_name, trial_date FROM trial_notes "
            f"WHERE horse_name IN ({_marks(len(names))}) "
            f"AND note NOT LIKE '{_SYSTEM_NOTE}%'", names):
        out[r[0]].append(r[1])
    return out


def for_rows(conn: Connection, rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The state of each row's entry as at the row's race, in row order.

    A row is an entry (id, horse_name, added_date, renewed_date, source_date,
    source_race_no) and the race it is read at (race_date, race_no). A row may
    carry `note_since_last` when its caller already knows (the tier counts a
    note only when written before the off); otherwise any trial note on a
    trial between the horse's last run and the race counts.
    """
    if not rows:
        return []
    names = sorted({r["horse_name"] for r in rows})
    history = _history(conn, names)
    notes = _note_days(conn, names) if any("note_since_last" not in r for r in rows) else {}
    out = []
    for r in rows:
        runs = history.get(r["horse_name"], [])
        key = (r["race_date"], r["race_no"] if r.get("race_no") is not None else 99)
        past = [x for x in runs if (x[0], x[1]) < key and x[2] is not None]
        today = next((x for x in runs if x[0] == r["race_date"]
                      and x[1] == r.get("race_no")), None)
        last = past[-1] if past else None
        note = r.get("note_since_last")
        if note is None:
            note = any((last is None or d > last[0]) and d < r["race_date"]
                       for d in notes.get(r["horse_name"], []))
        out.append(classify(r, past, r["race_date"],
                            today_class=today[3] if today else None,
                            last_class=last[3] if last else None,
                            gear=today[4] if today else None, note=bool(note)))
    return out


def current(conn: Connection, entries: Sequence[dict[str, Any]], *,
            today: str | None = None) -> dict[str, dict[str, Any]]:
    """{entry id: state} as each entry stands today, for the Blackbook page.

    Read at the horse's next declared race when it has one (that race's class
    and gear decide WON_UP and a wake), otherwise at tomorrow with its last
    run's class standing in for today's."""
    today = today or dt.date.today().isoformat()
    if not entries:
        return {}
    names = sorted({e["horse_name"] for e in entries})
    history = _history(conn, names)
    notes = _note_days(conn, names)
    tomorrow = (dt.date.fromisoformat(today) + dt.timedelta(days=1)).isoformat()
    out = {}
    for e in entries:
        runs = history.get(e["horse_name"], [])
        nxt = next((x for x in runs if x[0] >= today and x[2] is None), None)
        before = nxt[0] if nxt else tomorrow
        past = [x for x in runs if x[0] < before and x[2] is not None]
        last = past[-1] if past else None
        note = any((last is None or d > last[0]) and d < before
                   for d in notes.get(e["horse_name"], []))
        out[e["id"]] = classify(e, past, before,
                                today_class=nxt[3] if nxt else (last[3] if last else None),
                                last_class=last[3] if last else None,
                                gear=nxt[4] if nxt else None, note=note)
    return out


def ladder(conn: Connection, names: Sequence[str], *, before: str
           ) -> dict[str, list[dict[str, Any]]]:
    """Each horse's record by class over the two years before `before`: runs,
    wins, places and its average ET figure (100 = the middle of the field, a
    point a length), hardest class first. The reading the owner asked for on
    7 Dec -- RISING PHOENIX "not really competitive in Class 3, stronger in
    Class 4" is Class 4 at 101.8 with three wins and Class 3 at 100.0 with none.
    Like every reading of the figure it is in the price; it never filters."""
    names = sorted(set(names))
    if not names:
        return {}
    since = (dt.date.fromisoformat(before) - dt.timedelta(days=LADDER_DAYS)).isoformat()
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in conn.execute(f"""
            SELECT r.horse_name, a.race_class, count(*) n,
                   sum(r.place = 1) won, sum(r.place <= 3) placed,
                   avg(e.figure) figure, count(e.figure) figures
            FROM runners r JOIN races a USING (race_date, race_no)
            LEFT JOIN runner_et e USING (race_date, race_no, horse_no)
            WHERE r.horse_name IN ({_marks(len(names))})
              AND r.race_date >= ? AND r.race_date < ? AND r.place IS NOT NULL
            GROUP BY r.horse_name, a.race_class""", (*names, since, before)):
        fig = round(r["figure"], 1) if r["figure"] is not None else None
        out[r["horse_name"]].append({
            "race_class": r["race_class"], "label": class_label(r["race_class"]),
            "runs": r["n"], "won": r["won"] or 0, "placed": r["placed"] or 0,
            "figure": fig, "figures": r["figures"], "reading": reading(fig)})
    for rungs in out.values():
        rungs.sort(key=lambda x: (rank(x["race_class"]) is None,
                                  rank(x["race_class"]) or 0))
    return dict(out)


def for_entry(entry: dict[str, Any], *, today: str | None = None,
              conn: Connection | None = None) -> dict[str, Any]:
    """One entry's state as it stands and the horse's class ladder to today:
    what the Blackbook page's opened entry shows beside the thesis."""
    from hkrd.store.connect import get_conn

    today = today or dt.date.today().isoformat()
    own = conn is None
    conn = conn or get_conn()
    try:
        state = (current(conn, [entry], today=today).get(entry["id"])
                 if entry.get("status") == "active" else None)
        tomorrow = (dt.date.fromisoformat(today) + dt.timedelta(days=1)).isoformat()
        return {"state": state,
                "ladder": ladder(conn, [entry["horse_name"]], before=tomorrow)
                .get(entry["horse_name"], [])}
    finally:
        if own:
            conn.close()
