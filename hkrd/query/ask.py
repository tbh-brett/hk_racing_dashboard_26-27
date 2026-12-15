"""Questions typed on the phone about horses (asked for on 11 Dec 2026).

    "show me the replay of Storming Dragon vs Meowth"         -> head_to_head
    "stats of Luck Is Back in different class and distance"   -> record
    "the last run Run Run Smart had on ST turf"               -> runs

Deterministic, not a language model: `parse` finds the horse names in the text
(every name on record, matched by its letters as whole words, longest first),
the question's kind from a few words, and the conditions -- course, surface,
trip, class, going, how many -- from the rest. What it cannot read it says, so
a question is never quietly answered as a different one.

A run is a start the horse took: a placing, or pulled up, unseated, did not
finish, fell, disqualified. Withdrawn and took-no-part are not runs.
"""
from __future__ import annotations

import re
from typing import Any

from hkrd.query import horses, race as race_q
from hkrd.store.connect import Connection

__all__ = ["parse", "head_to_head", "record", "runs", "names_in", "GOING", "RAN_SQL"]

RAN_SQL = ("(u.place IS NOT NULL OR u.place_code IN ('PU', 'UR', 'DNF', 'FE', 'DISQ'))")

# HKJC's going codes, by what a person would type for them.
GOING = {"GOOD TO FIRM": ("GF",), "GOOD TO YIELDING": ("GY",), "YIELDING TO SOFT": ("YS",),
         "GOOD": ("G",), "FIRM": ("F", "GF"), "YIELDING": ("Y", "YS"), "SOFT": ("S", "YS"),
         "HEAVY": ("H",), "WET FAST": ("WF",), "WET SLOW": ("WS",), "WET": ("WF", "WS"),
         "SEALED": ("SE", "SEALED")}
_GOING_GROUP = {"G": "good", "GF": "good/firm", "F": "good/firm", "GY": "good to yielding",
                "Y": "yielding/soft", "YS": "yielding/soft", "S": "yielding/soft",
                "H": "yielding/soft", "WF": "wet (AWT)", "WS": "wet (AWT)",
                "SE": "sealed (AWT)", "SEALED": "sealed (AWT)"}

_VS = re.compile(r"\s+(?:VS\.?|V\.?|VERSUS|AGAINST|&)\s+")
_STATS = re.compile(r"\b(STATS?|STATISTICS|RECORDS?|SPLITS?|BREAKDOWN|STRIKE RATE|"
                    r"HOW DOES|HOW HAS|HOW IS)\b")
_RUNS = re.compile(r"\b(RUNS?|RACES?|REPLAYS?|VIDEOS?|LAST|FORM|WATCH|STARTS?)\b")
# A typed line is taken as a question only when it reads as one; anything else
# is still a note or an answer to the bot's own question (jobs/notify_inbound).
_ASKS = re.compile(r"^(SHOW|REPLAY|REPLAYS|VIDEO|WATCH|STATS?|RECORD|LAST|HOW|WHAT|WHEN|"
                   r"WHERE|WHICH|FIND|COMPARE|GIVE|LIST|GET|CAN|COULD|PLEASE|H2H|"
                   r"HEAD TO HEAD)\b")


def _norm(text: str) -> str:
    text = text.upper().replace("’", "").replace("'", "").replace("‘", "")
    return " ".join(re.sub(r"[^A-Z0-9&.]", " ", text).replace(".", " ").split())


def names_in(conn: Connection, text: str) -> list[str]:
    """Horse names inside `text`, as whole words, longest first and never two
    that overlap: "RUN RUN SMART" rather than "RUN SMART" inside it."""
    body = f" {_norm(text)} "
    found = []
    for name in horses.names(conn):
        n = _norm(name)
        at = body.find(f" {n} ") if n else -1
        if at >= 0:
            found.append((len(n), at, name, n))
    taken: list[tuple[int, int]] = []
    out = []
    for size, at, name, _n in sorted(found, key=lambda x: -x[0]):
        span = (at, at + size)
        if any(span[0] < t[1] and t[0] < span[1] for t in taken):
            continue
        taken.append(span)
        out.append(name)
    return out


def _filters(text: str) -> dict[str, Any]:
    """Course, surface, trip, class, going and how many, from a question with
    its horse names already taken out."""
    t = f" {_norm(text)} "
    f: dict[str, Any] = {}
    if re.search(r" (ST|SHA TIN) ", t):
        f["venue"] = "ST"
    elif re.search(r" (HV|HAPPY VALLEY) ", t):
        f["venue"] = "HV"
    if re.search(r" (AWT|ALL WEATHER|DIRT) ", t):
        f["surface"] = "AWT"
    elif re.search(r" (TURF|GRASS) ", t):
        f["surface"] = "Turf"
    if (m := re.search(r" (1000|1200|1400|1600|1650|1800|2000|2200|2400) ?M? ", t)):
        f["distance"] = int(m.group(1))
    if (m := re.search(r" (?:C|CLASS )([1-5]) ", t)):
        f["race_class"] = m.group(1)
    elif (m := re.search(r" (?:G|GROUP )([1-3]) ", t)):
        f["race_class"] = f"G{m.group(1)}"
    elif " GRIFFIN " in t:
        f["race_class"] = "Griffin Race"
    for word, codes in GOING.items():          # longest phrases first, by dict order
        if f" {word} " in t:
            f["going"] = (word.lower(), codes)
            break
    if (m := re.search(r" LAST (\d{1,2}) ", t)):
        f["limit"] = int(m.group(1))
    elif re.search(r" LAST (RUN|RACE|START|TIME) ", t):
        f["limit"] = 1
    return f


def parse(conn: Connection, text: str, *, kind: str | None = None) -> dict[str, Any]:
    """What a typed question asks. `kind` is set by a command (/vs, /stats,
    /runs); free text finds its own, and is a question only if it reads as one."""
    norm = _norm(text)
    out: dict[str, Any] = {"kind": kind, "names": [], "filters": {}, "question": kind is not None}
    sides = _VS.split(f" {norm} ")
    if kind in (None, "vs") and len(sides) == 2 or (kind == "vs" and "," in text):
        parts = sides if len(sides) == 2 else text.split(",", 1)
        pair = [(names_in(conn, p) or [None])[0] for p in parts]
        if all(pair) and pair[0] != pair[1]:
            out.update(kind="vs", names=pair, question=True)
            return out
        if kind == "vs":
            out["names"] = [p for p in pair if p]
            return out
    found = names_in(conn, text)
    out["names"] = found[:1]
    rest = norm
    for name in found[:1]:
        rest = rest.replace(_norm(name), " ")
    out["filters"] = _filters(rest)
    if kind is None:
        out["kind"] = "stats" if _STATS.search(norm) else "runs" if _RUNS.search(norm) else None
        out["question"] = bool(found and out["kind"]
                               and (_ASKS.search(norm) or text.strip().endswith("?")))
    return out


def head_to_head(conn: Connection, a: str, b: str, *, limit: int = 8) -> dict[str, Any]:
    """Every race and barrier trial the two ran in together, newest first, and
    who finished in front."""
    races = [dict(r) for r in conn.execute(
        "SELECT u.race_date, u.race_no, r.venue, r.surface, r.distance, r.race_class,"
        " u.place AS place_a, u.place_code AS code_a, u.horse_no AS no_a,"
        " v.place AS place_b, v.place_code AS code_b, v.horse_no AS no_b"
        " FROM runners u JOIN runners v ON v.race_date = u.race_date AND v.race_no = u.race_no"
        " AND v.horse_name = ? JOIN races r ON r.race_date = u.race_date AND r.race_no = u.race_no"
        f" WHERE u.horse_name = ? AND {RAN_SQL}"
        " AND (v.place IS NOT NULL OR v.place_code IN ('PU', 'UR', 'DNF', 'FE', 'DISQ'))"
        " ORDER BY u.race_date DESC, u.race_no DESC", (b, a))]
    trials = [dict(r) for r in conn.execute(
        "SELECT x.trial_date, x.trial_no, x.venue, x.place AS place_a, y.place AS place_b"
        " FROM trials x JOIN trials y ON y.trial_date = x.trial_date AND y.trial_no = x.trial_no"
        " AND y.venue IS x.venue AND y.horse_name = ? WHERE x.horse_name = ?"
        " ORDER BY x.trial_date DESC, x.trial_no DESC", (b, a))]
    for r in races[:limit]:
        tags = horses.tags_for(conn, r["race_date"], r["race_no"], [r["no_a"], r["no_b"]])
        r["tags_a"], r["tags_b"] = tags[r["no_a"]], tags[r["no_b"]]
    ahead = {a: 0, b: 0}
    for r in races:
        if r["place_a"] and r["place_b"]:
            ahead[a if r["place_a"] < r["place_b"] else b] += 1
        elif r["place_a"] or r["place_b"]:            # one finished, one did not
            ahead[a if r["place_a"] else b] += 1
    return {"a": a, "b": b, "races": races[:limit], "trials": trials[:limit],
            "met": len(races), "trialled": len(trials), "ahead": ahead,
            "more": max(0, len(races) - limit)}


def record(conn: Connection, name: str) -> dict[str, Any]:
    """The horse's record split by class, trip, track and going: runs, wins,
    places and the wins the final win pool expected (its de-vigged share of
    each race's book), so a split is read against the price and its size."""
    rows = [dict(r) for r in conn.execute(
        "WITH mine AS (SELECT race_date, race_no FROM runners WHERE horse_name = ?),"
        " book AS (SELECT u.race_date, u.race_no, sum(1.0 / u.win_odds) AS book"
        "  FROM runners u JOIN mine m ON m.race_date = u.race_date AND m.race_no = u.race_no"
        f"  WHERE u.win_odds > 0 AND {RAN_SQL} GROUP BY u.race_date, u.race_no)"
        " SELECT u.race_date, u.place, u.win_odds, r.venue, r.surface, r.distance,"
        " r.race_class, r.going, b.book"
        " FROM runners u JOIN races r ON r.race_date = u.race_date AND r.race_no = u.race_no"
        " LEFT JOIN book b ON b.race_date = u.race_date AND b.race_no = u.race_no"
        f" WHERE u.horse_name = ? AND {RAN_SQL} ORDER BY u.race_date", (name, name))]
    for r in rows:
        r["exp"] = (1.0 / r["win_odds"] / r["book"]) if r.get("win_odds") and r.get("book") else 0.0

    def split(key) -> list[dict[str, Any]]:
        groups: dict[str, dict[str, Any]] = {}
        for r in rows:
            label = key(r)
            if label is None:
                continue
            g = groups.setdefault(label, {"label": label, "runs": 0, "won": 0, "placed": 0,
                                          "exp": 0.0})
            g["runs"] += 1
            g["won"] += r["place"] == 1
            g["placed"] += bool(r["place"] and r["place"] <= 3)
            g["exp"] += r["exp"]
        return sorted(groups.values(), key=lambda g: -g["runs"])

    def cls(r):
        c = r.get("race_class")
        return f"C{c}" if c and str(c).isdigit() else c

    def track(r):
        return f"{r['venue']} {'AWT' if r.get('surface') == 'AWT' else 'turf'}" if r.get("venue") else None

    total = split(lambda r: "all")
    return {"horse_name": name, "since": rows[0]["race_date"] if rows else None,
            "total": total[0] if total else {"runs": 0, "won": 0, "placed": 0, "exp": 0.0},
            "splits": {"Class": split(cls),
                       "Trip": split(lambda r: f"{r['distance']}m" if r.get("distance") else None),
                       "Track": split(track),
                       "Going": split(lambda r: _GOING_GROUP.get(r.get("going") or ""))}}


def runs(conn: Connection, name: str, filters: dict[str, Any], *,
         limit: int = 3) -> dict[str, Any]:
    """The horse's runs that meet the conditions, newest first, each as /horse
    shows a run (query/horses.run_detail)."""
    lines = [r for r in race_q.get_horse_form(name, limit=400, conn=conn)
             if r.place is not None or (r.place_code or "") in ("PU", "UR", "DNF", "FE", "DISQ")]
    going = (filters.get("going") or (None, ()))[1]
    keep = [r for r in lines
            if (not filters.get("venue") or r.venue == filters["venue"])
            and (not filters.get("surface") or (r.surface or "Turf") == filters["surface"])
            and (not filters.get("distance") or r.distance == filters["distance"])
            and (not filters.get("race_class") or str(r.race_class) == filters["race_class"])
            and (not going or (r.going or "") in going)]
    n = filters.get("limit") or limit
    return {"horse_name": name, "filters": filters, "matched": len(keep), "of": len(lines),
            "runs": [horses.run_detail(conn, r, name) for r in keep[:n]]}
