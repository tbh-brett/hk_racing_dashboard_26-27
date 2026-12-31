"""The facts a race-day message is built from (docs/proposal-messenger.md, phase 1).

The expensive half of the messenger, and only ever asked for a message that is
due and has never been sent. Every number comes from the function the page
reads it from -- the Race Day card (`raceday.build_card`), the Screen, the
pools, the tips summary, the trials card -- so a message and the page can never
disagree. Nothing here is computed twice and nothing is new arithmetic beyond
counting.

The owner reads on his phone and nowhere else on a race day, so a call carries
the numbers rather than pointing at them, and a horse is named with its record
beside it: the book's tier says how that tier has done since 7 Oct.
"""
from __future__ import annotations

from typing import Any

from hkrd.query import (banker_review, book_tier, day_picks, horses, pools, raceday,
                        screen as screen_q, tips_summary, trial_card)
from hkrd.query.race_calls import field
from hkrd.store import no_result
from hkrd.store.connect import Connection

__all__ = ["call", "result", "night"]

STATE_MARK = {"NEW": "🟦", "RAN_WELL": "🟩", "WON": "🟨", "WON_UP": "🟫",
              "ASLEEP": "💤", "WOKEN": "⏰"}
PC_SAID = {"rtw_interview", "rtw_preview", "factcheck", "threads"}


def _screen_ranks(conn: Connection, date: str, race_no: int) -> dict[int, int]:
    """{horse number: Screen rank} for the four the Screen would look at first."""
    meeting = screen_q.meeting(date, conn=conn)
    race = next((r for r in meeting.get("races", []) if r["race_no"] == race_no), None)
    if race is None:
        return {}
    return {r["horse_no"]: r["rank"] for r in race["runners"]
            if r.get("rank") is not None and r["rank"] <= 4}


def _book(r: dict[str, Any]) -> dict[str, Any] | None:
    """A runner's book line: who booked it, its state, its tier and that tier's
    record since the trial-note test began (7 Oct)."""
    bb, tier = r.get("blackbook"), r.get("book_tier")
    if not bb and not tier:
        return None
    state = ((bb or {}).get("state") or (tier or {}).get("state") or {})
    record = None
    for w in ((tier or {}).get("record") or {}).get("windows") or []:
        if w.get("key") == "test":
            record = {"label": w["label"], "won": w["won"], "runs": w["runs"],
                      "expected": w["expected"]}
    return {"entry_id": (bb or {}).get("id"),
            "origin": "both" if (bb or {}).get("both") else (bb or {}).get("origin") or "note",
            "state": state.get("state"), "state_label": state.get("label"),
            "mark": STATE_MARK.get(state.get("state") or "", "📓"),
            "tier": (tier or {}).get("label"), "action": (tier or {}).get("action"),
            "note": bool((tier or {}).get("note")), "record": record}


def _said(conn: Connection, date: str, race_no: int) -> dict[int, list[str]]:
    """Per horse, who backed or talked about it, one short phrase each."""
    meeting = tips_summary.summary(date, conn=conn)
    race = next((r for r in meeting.get("races", []) if r["race_no"] == race_no), None)
    out: dict[int, list[str]] = {}
    if race is None:
        return out
    stance = {(r["horse_no"], r["speaker"]): r["stance"] for r in conn.execute(
        "SELECT horse_no, speaker, stance FROM connections_quote WHERE race_date = ?"
        " AND race_no = ? AND source = 'rtw_interview' AND stance IS NOT NULL",
        (date, race_no))}
    for iv in race.get("interviews") or []:
        tone = stance.get((iv["horse_no"], iv["speaker"]))
        out.setdefault(iv["horse_no"], []).append(
            f"{iv['role']} interview" + (f" ({tone})" if tone else ""))
    for p in race.get("picks") or []:
        for b in p.get("backed_by") or []:
            if b.get("kind") == "connections":
                continue                      # already said, with its tone
            label = b.get("source_label") or b.get("source") or "?"
            if b.get("kind") == "featured":
                out.setdefault(p["horse_no"], []).append(f"{label} featured")
            elif b.get("rank"):
                out.setdefault(p["horse_no"], []).append(f"{label} #{b['rank']} pick")
            else:
                out.setdefault(p["horse_no"], []).append(f"{label} pick")
    return out


def _to_watch(conn: Connection, date: str, race_no: int) -> list[dict[str, Any]]:
    """Declared runners with a trial since their last run that has no note."""
    card = trial_card.meeting(date, conn=conn)
    race = next((r for r in card.get("races", []) if r["race_no"] == race_no), None)
    out = []
    for r in (race or {}).get("runners", []):
        fresh = [t for t in r.get("trials") or [] if t.get("since_last") and not t.get("owner_note")]
        if fresh:
            out.append({"horse_no": r["horse_no"], "horse_name": r["horse_name"],
                        "trial_date": fresh[0]["trial_date"],
                        "trial_no": fresh[0].get("trial_no"), "venue": fresh[0].get("venue"),
                        "band": fresh[0].get("quality_band")})
    return out


def _why(r: dict[str, Any]) -> str:
    """Why a call named this horse, in a few words."""
    bits = []
    if r.get("screen_rank"):
        bits.append(f"Screen {r['screen_rank']}")
    if r.get("book"):
        b = r["book"]
        bits.append(f"book {b.get('state_label') or b.get('tier') or ''}".strip())
    return " · ".join(bits)


def call(conn: Connection, date: str, race_no: int) -> dict[str, Any]:
    """Everything a race call says, and what it was built from."""
    card = raceday.build_card(date, race_no, conn=conn)
    ranks = _screen_ranks(conn, date, race_no)
    place = {p["horse_no"]: p for p in
             pools.place_probabilities(date, race_no, conn=conn).get("runners", [])}
    said = _said(conn, date, race_no)
    runners = []
    for r in card.get("runners", []):
        if str(r.get("place_code") or "").startswith("W"):
            continue
        no, m, pp = r["horse_no"], r.get("model") or {}, place.get(r["horse_no"], {})
        runners.append({
            "horse_no": no, "horse_name": r["horse_name"], "jockey": r.get("jockey"),
            "win_odds": r.get("win_odds"), "place_odds": r.get("place_odds"),
            "win_pct": r.get("win_pct"), "market_rank": r.get("market_rank"),
            # The pools' module carries the model's place chance beside the pool;
            # with no pool yet (the night before) it is the card's own.
            "model_pct": m.get("model_pct"),
            "model_place_pct": (pp.get("model_pct") if pp.get("model_pct") is not None
                                else m.get("place_pct")),
            "pool_place_pct": pp.get("place_pct") if pp.get("place_source") == "place pool" else None,
            "place_gap": pp.get("gap_points") if pp.get("place_source") == "place pool" else None,
            "screen_rank": ranks.get(no), "book": _book(r), "said": said.get(no, [])})
    for x in runners:
        # The run a book horse was most likely booked from, for its ▶ replay.
        if x["book"]:
            x["last_run"] = horses.last_run(conn, x["horse_name"], before=date)
    pairs = pools.ranked_pairs(date, race_no, top=2, conn=conn)
    money = (card.get("pool_money") or {}).get("pools") or {}
    interest = sorted({x["horse_no"] for x in runners if x["book"] or x["screen_rank"]})
    return {
        "race_date": date, "race_no": race_no, "venue": card.get("venue"),
        "distance": card.get("distance"), "race_class": card.get("race_class"),
        "course": card.get("course"), "surface": card.get("surface"),
        "off_time": card.get("off_time"), "field_size": len(runners),
        "runners": runners, "pairs": [{"horse_nos": p["horse_nos"], "prob": p["prob"]}
                                      for p in pairs if p.get("prob") is not None],
        "money": {k: money[k] for k in ("WIN", "PLA", "QIN", "QPL") if money.get(k)},
        "band": (card.get("concentration") or {}).get("band"),
        "yes": [y for y in day_picks.said_yes(date, conn=conn) if y["race_no"] == race_no],
        "watch": _to_watch(conn, date, race_no),
        # What the call was built from, kept with it (notify_live): the field it
        # showed, to notice a change, and the prices it showed, for the ledger.
        "context": {"field": field(conn, date, race_no), "interest": interest,
                    "names": {str(x["horse_no"]): x["horse_name"] for x in runners},
                    "why": {str(x["horse_no"]): _why(x) for x in runners
                            if x["horse_no"] in interest},
                    "prices": {str(x["horse_no"]): [x["win_odds"], x["place_odds"]]
                               for x in runners if x["horse_no"] in interest}},
    }


def result(conn: Connection, date: str, race_no: int) -> dict[str, Any]:
    """A run race: the first four, where the book and the Screen's four ran and
    the book's state now, HKJC's incident lines, and the next race as the
    double pool priced it."""
    card = raceday.build_card(date, race_no, conn=conn)
    ranks = _screen_ranks(conn, date, race_no)
    runners = card.get("runners", [])
    ids = [(r.get("blackbook") or {}).get("id") for r in runners]
    states = book_tier.entry_states(today=date, conn=conn) if any(ids) else {}
    rows = []
    for r in runners:
        if str(r.get("place_code") or "").startswith("W"):
            continue
        book = _book(r)
        after = states.get((r.get("blackbook") or {}).get("id") or "")
        rows.append({
            "horse_no": r["horse_no"], "horse_name": r["horse_name"],
            "place": r.get("place"), "win_odds": r.get("win_odds"),
            "screen_rank": ranks.get(r["horse_no"]), "book": book,
            "state_after": None if not after else {
                "state": after.get("state"), "label": after.get("label"),
                "mark": STATE_MARK.get(after.get("state") or "", "📓")},
            "incident": r.get("incident_comment")})
    second = None
    nxt = pools.doubles_after_leg(date, race_no, conn=conn)
    if nxt.get("settled") and nxt.get("runners"):
        top = sorted(nxt["runners"], key=lambda x: -(x.get("implied_pct") or 0))[:3]
        second = {"race_no": nxt.get("race_second"),
                  "runners": [{"horse_no": x["horse_no"], "implied_pct": x.get("implied_pct"),
                               "win_pct": x.get("win_pct")} for x in top]}
    interest = sorted({x["horse_no"] for x in rows if x["book"] or x["screen_rank"]})
    # Every horse a ticket or a desk decision in this race could not pay
    # without: the bankers the review grades (query/banker_review).
    paid = pools.places_paid(sum(1 for x in rows if x["place"]))
    keyed = banker_review.key_horses(conn, date, date)
    claims = [{"horse_no": x["horse_no"], "horse_name": x["horse_name"],
               "placed": bool(x["place"] and x["place"] <= paid)}
              for x in rows if (date, race_no, x["horse_no"]) in keyed]
    return {"race_date": date, "race_no": race_no, "venue": card.get("venue"),
            "runners": rows, "second": second, "claims": claims,
            "context": {"interest": interest,
                        "incidents": sum(1 for x in rows if x["incident"])}}


def night(conn: Connection, date: str) -> dict[str, Any]:
    """The meeting, counted: winners, and the book, the Screen's four and the
    model's top pick against what the final prices expected of them, in the
    win and the place pools. Counts against expectation, never a hit rate a
    short favourite could inflate."""
    off = no_result.declared(conn, date)                 # called off: no part of the count
    races = [r["race_no"] for r in conn.execute(
        "SELECT race_no FROM races WHERE race_date = ? ORDER BY race_no", (date,))
        if r["race_no"] not in off]
    groups = {k: {"runs": 0, "won": 0, "placed": 0, "exp_won": 0.0, "exp_placed": 0.0}
              for k in ("book", "screen", "top")}
    winners, venue, pays = [], "", {}
    for n in races:
        card = raceday.build_card(date, n, conn=conn)
        venue = card.get("venue") or venue
        ranks = _screen_ranks(conn, date, n)
        place = {p["horse_no"]: p for p in
                 pools.place_probabilities(date, n, conn=conn).get("runners", [])}
        ran = [r for r in card.get("runners", []) if r.get("place") is not None]
        paid = pays[n] = pools.places_paid(len(ran))
        for r in ran:
            if r["place"] == 1:
                winners.append({"race_no": n, "horse_no": r["horse_no"],
                                "horse_name": r["horse_name"], "win_odds": r.get("win_odds"),
                                "screen_rank": ranks.get(r["horse_no"])})
            p_win = (r.get("win_pct") or 0) / 100.0
            p_place = (place.get(r["horse_no"], {}).get("place_pct") or 0) / 100.0
            hit = r["place"] <= paid
            for key, member in (("book", bool(r.get("blackbook") or r.get("book_tier"))),
                                ("screen", r["horse_no"] in ranks),
                                ("top", ranks.get(r["horse_no"]) == 1)):
                if member:
                    g = groups[key]
                    g["runs"] += 1
                    g["won"] += r["place"] == 1
                    g["placed"] += hit
                    g["exp_won"] += p_win
                    g["exp_placed"] += p_place
    for g in groups.values():
        g["exp_won"], g["exp_placed"] = round(g["exp_won"], 1), round(g["exp_placed"], 1)
    # The horses he said YES to and how they ran, and the bankers the review
    # still has no verdict on.
    yes = [{**y, "off": off.get(y["race_no"]),
            "placed": bool(y["place"] and y["place"] <= pays.get(y["race_no"], 0))}
           for y in day_picks.said_yes(date, conn=conn)]
    judged = {(r[0], r[1]) for r in conn.execute(
        "SELECT race_no, horse_no FROM banker_review WHERE race_date = ?"
        " AND verdict IS NOT NULL", (date,))}
    to_review = [f"R{k[1]} #{k[2]}" for k in sorted(banker_review.key_horses(conn, date, date))
                 if (k[1], k[2]) not in judged]
    return {"race_date": date, "venue": venue, "races": len(races), "off": off,
            "winners": winners, "groups": groups, "yes": yes,
            "to_review": to_review}
