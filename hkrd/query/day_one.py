"""The day's strikes: which horses, what is on each, and how they are doing.

Asked for on 2026-12-30 as one place bet a day, made a few strikes with a roll
the same day, and that evening "three yeses, no roll" (docs/strikes.md has the
measurements). A strike needs all three:

  THE NOTE    the horse is in the owner's book, or the owner wrote a run note on its
              last start (`banker_facts.evidence`, `noted`). A trial note alone
              is not one;
  THE MODEL   has it in its top three for the race (`MODEL_TOP`);
  THE CHOICE  the owner TAKES it on the desk, before the day's first race, as a horse
              to make the main one.

The likeliest winners of those, by the model, are the day's strikes, one to a race,
as many as are played (`STRIKES`). Each is a quarter to win, half to place, and a
quarter on the quinella place with the two shortest-priced others (`SPLIT`).

THE NOTE AND THE CHOICE DO THE WORK. From 1 Apr to 29 Dec 2026 the owner's main horses
with the note placed 80 of 172 where the price expected 58.5, and the ones without 75
of 221 where it expected 80. Horses with the note that the model liked and the owner
passed over ran to their price: 136 of 288 against 132.8. The model's cut makes the strikes
steadier and not richer: the noted horses it leaves out returned as much, on a few
long-priced winners.

THE ROLL IS THERE AND STARTS OFF. Turned on, part of the PROFIT of the strike before it
that day goes on top: half on a horse called strong, a third when fair, a quarter when
weak or not said (`ROLL`). No cap. Each day starts at the stake. Every share
tried came out behind the same stake each time.

EVERYTHING HE DECIDES CLOSES WITH THE FIRST RACE: the horses, how sure he was,
the stake, how many, and whether they roll (`day_list`, `day_stake`). After that
a stake moves only by the rule, on what the strike before it paid. "Gone" is
HKJC shutting the pool or a result, never the clock (`store/tips.races_gone_off`).

THE ROLL IS THE LAST STRIKE'S PROFIT, NOT A RUNNING TOTAL. Both were asked about. On
the strikes of last autumn, before the note was asked for, a share of the running total
gave back all of the gain and more than doubled the worst slide.

THIS IS THE RULE'S ACCOUNT, NOT HIS. It takes each strike as struck, at the final
dividends; what he bet reaches the ledger from the statement. A horse withdrawn
after the list closed passes its strike to the next one down, even if that race
had been run: the choice never looks at a result.

THE RECORD STARTS AT `START`. The meetings before it are where the rule was
found, so they are quoted (`FOUND`) and never counted.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from hkrd.derive.probability import actual_over_expected
from hkrd.query import banker_review, book_tier, review_record, suggest, ticket_ledger
from hkrd.query.banker_facts import evidence
from hkrd.query.pools import PLACE_PAYING_FIELD
from hkrd.query.ticket_build import BESIDE, MODEL_TOP, shortest_others
from hkrd.store import no_result
from hkrd.store.connect import Connection, get_conn
from hkrd.store.tips import races_gone_off

__all__ = ["START", "STAKE", "STRIKES", "MOST", "SPLIT", "ROLL", "FOUND", "amounts",
           "to_list", "today", "score"]

START = "2027-01-01"
STAKE = 320.0              # each strike before any roll, until he sets one
STRIKES, MOST = 2, 3       # how many a day until he says, and the most he can ask for
SPLIT = {"WIN": 0.25, "PLACE": 0.50, "QPL": 0.25}
ROLL = {"strong": 1 / 2, "fair": 1 / 3, "weak": 1 / 4, None: 1 / 4}
# Off until it is turned on, and then as it was left (`day_stake`).
ROLLS = False
# The rule replayed over the days it was found on, April to July and September to
# December, at prices five minutes before each pool shut; `first` is April to July alone.
FOUND = {"from": "2026-04-01", "to": "2026-12-29", "strikes": 57, "placed": 37,
         "expected": 25.4, "per_dollar": 1.18, "first": {"strikes": 13, "per_dollar": 0.94}}
_END = "9999-12-31"
_POOLS = ("WIN", "PLACE", "QPL")


def _tens(x: float) -> float:
    """To the nearest $10, HKJC's unit, and never under one."""
    return max(10.0, 10.0 * int(x / 10.0 + 0.5))


def amounts(total: float, *, qpl: bool = True) -> dict[str, float]:
    """What a strike of about `total` puts in each pool: `QPL` is on each of its
    two pairs. A field too small for a quinella place gives that part to place."""
    if not qpl:
        return {"WIN": _tens(total * SPLIT["WIN"]),
                "PLACE": _tens(total * (SPLIT["PLACE"] + SPLIT["QPL"]))}
    return {"WIN": _tens(total * SPLIT["WIN"]), "PLACE": _tens(total * SPLIT["PLACE"]),
            "QPL": _tens(total * SPLIT["QPL"] / BESIDE)}


def to_list(conn: Connection, date: str) -> list[dict[str, Any]]:
    """The horses with all three yeses as they stand now: taken, carrying the
    owner's note, and in the model's top three. With how sure the owner is
    of each. Kelvin's tickets are not strikes."""
    reads = suggest.form_reads(conn, date)
    taken = [dict(r) for r in conn.execute(
        "SELECT d.race_date, d.race_no, d.banker_no AS horse_no, u.horse_name, a.off_time, "
        " b.confidence FROM ticket_decision d "
        "JOIN races a ON a.race_date = d.race_date AND a.race_no = d.race_no "
        "JOIN runners u ON u.race_date = d.race_date AND u.race_no = d.race_no "
        " AND u.horse_no = d.banker_no "
        "LEFT JOIN banker_review b ON b.race_date = d.race_date AND b.race_no = d.race_no "
        " AND b.horse_no = d.banker_no "
        "WHERE d.race_date = ? AND d.late = 0 AND d.decision IN ('accepted', 'edited') "
        " AND lower(coalesce(d.account, 'brett')) <> 'kelvin' "
        " AND coalesce(u.place_code, '') NOT LIKE 'W%' ORDER BY 2, 3", (date,))]
    tiers = book_tier.tiers_for(taken, conn=conn)
    out = []
    for r in taken:
        k = (r["race_no"], r["horse_no"])
        rank = reads["rank"].get(k)
        ev = evidence(tiers.get((r["race_date"], *k)))
        if rank is not None and rank <= MODEL_TOP and ev and ev["noted"]:
            out.append({"race_no": k[0], "horse_no": k[1], "horse_name": r["horse_name"],
                        "p_win": reads["win"][k], "p_place": reads["place"].get(k),
                        "model_rank": rank, "confidence": r["confidence"]})
    return out


def _listed(conn: Connection, date_from: str, date_to: str) -> dict[str, list[dict[str, Any]]]:
    """Each day's list, the likeliest winner first, with how each horse ran."""
    days: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in conn.execute(
            "SELECT l.*, a.off_time, u.place, "
            " (u.horse_name IS NULL OR u.horse_name <> l.horse_name "
            "  OR coalesce(u.place_code, '') LIKE 'W%') AS withdrawn "
            "FROM day_list l JOIN races a ON a.race_date = l.race_date AND a.race_no = l.race_no "
            "LEFT JOIN runners u ON u.race_date = l.race_date AND u.race_no = l.race_no "
            " AND u.horse_no = l.horse_no WHERE l.race_date BETWEEN ? AND ? "
            "ORDER BY l.race_date, l.p_win DESC, l.race_no, l.horse_no", (date_from, date_to)):
        days[r["race_date"]].append({**dict(r), "withdrawn": bool(r["withdrawn"])})
    return days


def _choose(listed: list[dict[str, Any]], strikes: int) -> list[dict[str, Any]]:
    """The likeliest winners still running, one to a race, in the order they run."""
    out: dict[int, dict[str, Any]] = {}
    for r in listed:
        if len(out) < strikes and not r["withdrawn"] and r["race_no"] not in out:
            out[r["race_no"]] = r
    return [out[n] for n in sorted(out)]


def _plans(conn: Connection, date_to: str) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(
        "SELECT race_date, stake, strikes, roll FROM day_stake WHERE race_date <= ? "
        "ORDER BY race_date", (date_to,))]


def _plan(plans: list[dict[str, Any]], date: str) -> dict[str, Any]:
    """What he set for the day, or the last day he set one for, or the usual."""
    held = [p for p in plans if p["race_date"] <= date]
    if not held:
        return {"stake": STAKE, "strikes": STRIKES, "roll": ROLLS, "source": "usual",
                "set_for": None}
    p = held[-1]
    return {"stake": p["stake"], "strikes": p["strikes"], "roll": bool(p["roll"]),
            "set_for": p["race_date"], "source": "today" if p["race_date"] == date else "last"}


def _races(conn: Connection, keys: set[tuple[str, int]]) -> dict[tuple, dict[str, Any]]:
    """What a strike needs of its race: the field and its names, whether it has run,
    the last win prices before it went, and what the three pools paid per $1. A race
    still to run also carries the place prices and the quinella place ones, which is
    what the page shows a strike returning."""
    out = {}
    off = {d: no_result.declared(conn, d) for d in {k[0] for k in keys}}
    for d, n in keys:
        field = conn.execute(
            "SELECT horse_no, horse_name, place FROM runners WHERE race_date = ? AND "
            "race_no = ? AND coalesce(place_code, '') NOT LIKE 'W%'", (d, n)).fetchall()
        ran = any(r["place"] is not None for r in field)
        names = {r["horse_no"]: r["horse_name"] for r in field}
        _, win, place = suggest.win_capture(conn, d, n)
        # a horse withdrawn since the capture is nobody's partner
        win = {h: o for h, o in win.items() if h in names}
        qpl = {} if ran else suggest.pair_capture(conn, d, n, "QPL")[1]
        paid: dict[str, dict[frozenset, float]] = {}
        for pool, combo, div in conn.execute(
                "SELECT pool, combination, max(dividend_per_10) FROM dividends WHERE race_date = ? "
                "AND race_no = ? AND pool IN ('WIN', 'PLACE', 'QPL') AND dividend_per_10 IS NOT "
                "NULL GROUP BY 1, 2", (d, n)):
            paid.setdefault(pool, {})[frozenset(map(int, re.findall(r"\d+", combo)))] = div / 10.0
        out[(d, n)] = {"size": len(field), "ran": ran, "win": win, "place": place, "qpl": qpl,
                       "names": names, "paid": paid, "off": off[d].get(n)}
    return out


def _play(strikes: list[dict[str, Any]], plan: dict[str, Any],
          races: dict[tuple, dict[str, Any]]) -> list[dict[str, Any]]:
    """A day's strikes in the order they run, each with its stake, the roll on it
    and, once its race has paid, what came back. `back` is None until then, and a
    roll waiting on it says so (`profit` None) rather than guessing."""
    out: list[dict[str, Any]] = []
    for s in strikes:
        race = races[(s["race_date"], s["race_no"])]
        share, extra, roll = ROLL.get(s["confidence"], ROLL[None]), 0.0, None
        before = out[-1] if out and plan["roll"] else None
        if before is not None and (before["back"] is None or before["profit"] > 0):
            roll = {"race_no": before["race_no"], "share": share, "profit": before["profit"]}
            extra = share * (before["profit"] or 0.0)
        qpl = race["size"] >= PLACE_PAYING_FIELD
        beside = shortest_others(race["win"], s["horse_no"]) if qpl else []

        def price(pool: str, other: int | None) -> float | None:
            if race["ran"]:
                return None
            h = s["horse_no"]
            if pool != "QPL":
                return race["win" if pool == "WIN" else "place"].get(h)
            return other and race["qpl"].get((min(h, other), max(h, other)))

        def pays(total: float) -> tuple[list[dict[str, Any]], float, float | None]:
            put = amounts(total, qpl=qpl)
            parts = [{"pool": p, "beside": None, "amount": put[p]} for p in ("WIN", "PLACE")]
            parts += [{"pool": "QPL", "beside": h, "amount": put["QPL"]}
                      for h in (beside or [None] * BESIDE if qpl else [])]
            for p in parts:
                p["name"] = race["names"].get(p["beside"])
                p["odds"] = price(p["pool"], p["beside"])
            staked = sum(p["amount"] for p in parts)
            # Called off, HKJC gives back every bet on the race alone.
            if race["off"]:
                for p in parts:
                    p["back"] = p["amount"]
                return parts, staked, staked
            # The placings land minutes before the dividends: a race without
            # its dividends cannot say a strike went unpaid.
            if not race["ran"] or not race["paid"].get("PLACE"):
                return parts, staked, None
            for p in parts:
                hit = frozenset(x for x in (s["horse_no"], p["beside"]) if x is not None)
                p["back"] = round(p["amount"] * race["paid"].get(p["pool"], {}).get(hit, 0.0), 2)
            return parts, staked, round(sum(p["back"] for p in parts), 2)

        parts, staked, back = pays(plan["stake"] + extra)
        _, flat, flat_back = pays(plan["stake"])
        out.append({**s, "ran": race["ran"], "share": share, "roll": roll, "parts": parts,
                    "staked": staked, "back": back,
                    "profit": None if back is None else round(back - staked, 2),
                    "refunded": race["off"],
                    "flat": {"staked": flat, "back": flat_back}})
    return out


def _days(conn: Connection, date_from: str, date_to: str
          ) -> list[tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]]:
    """(plan, strikes played, the whole list) for every day with a list."""
    listed, plans = _listed(conn, date_from, date_to), _plans(conn, date_to)
    chosen = {d: (_plan(plans, d), _choose(rows, _plan(plans, d)["strikes"]))
              for d, rows in listed.items()}
    races = _races(conn, {(s["race_date"], s["race_no"]) for _, c in chosen.values() for s in c})
    return [(p, _play(c, p, races), listed[d]) for d, (p, c) in sorted(chosen.items())]


def today(date: str, *, conn: Connection | None = None) -> dict[str, Any]:
    """The day as it stands: how he is playing it, the strikes in the order they
    run, the horses behind them, and whether the first race has closed it."""
    own = conn is None
    conn = conn or get_conn()
    try:
        gone = races_gone_off(conn, date)
        first = conn.execute("SELECT min(off_time) FROM races WHERE race_date = ?",
                             (date,)).fetchone()[0]
        got = _days(conn, date, date)
        plan, strikes, listed = got[0] if got else (_plan(_plans(conn, date), date), [], [])
        taken = conn.execute(
            "SELECT count(*) FROM ticket_decision WHERE race_date = ? AND late = 0 AND decision "
            "IN ('accepted', 'edited') AND lower(coalesce(account, 'brett')) <> 'kelvin'",
            (date,)).fetchone()[0]
        on = {(s["race_no"], s["horse_no"]) for s in strikes}
        return {"race_date": date, "first_off": first, "closed": bool(gone), "plan": plan,
                "taken": taken, "top": MODEL_TOP, "most": MOST,
                "base": amounts(plan["stake"]),
                "strikes": [{**s, "gone": s["race_no"] in gone} for s in strikes],
                "next": [r for r in listed if (r["race_no"], r["horse_no"]) not in on]}
    finally:
        if own:
            conn.close()


def score(*, conn: Connection | None = None) -> dict[str, Any]:
    """How the strikes have done since `START` at the final dividends, flat and
    with the roll, and his strong picks beside his fair ones."""
    own = conn is None
    conn = conn or get_conn()
    try:
        played = [s for _, strikes, _ in _days(conn, START, _END) for s in strikes]
        # Money back is not a strike that was tested, and not one still to come.
        played = [s for s in played if not s["refunded"]]
        done = [s for s in played if s["back"] is not None]
        chances = ticket_ledger.place_chances(
            conn, START, {(s["race_date"], s["race_no"]) for s in done}) if done else {}
        each = [chances.get((s["race_date"], s["race_no"]), (None, {}, None))[1].get(s["horse_no"])
                for s in done]
        # One race without its prices and there is nothing whole to measure against.
        expected = None if None in each else sum(each)
        placed = sum(1 for s in done if next(p for p in s["parts"] if p["pool"] == "PLACE")["back"])
        ae = actual_over_expected(expected, placed, len(done))
        flat, back = (sum(s["flat"][k] for s in done) for k in ("staked", "back"))
        keys = banker_review.key_horses(conn, START, _END, account="brett")
        said = [r for r in banker_review.rows(conn, keys, evidence=False)
                if r["race"]["result"] and not r["run"]["withdrawn"]
                and r["review"]["claim_timing"] == "before"]
        return {"since": START, "found": FOUND,
                "strikes": {"n": len(done), "waiting": len(played) - len(done), "placed": placed,
                            "expected": ae["expected_wins"], "ae": ae["ae"],
                            "ae_lo": ae["ae_lo"], "ae_hi": ae["ae_hi"],
                            "thin": len(done) < review_record.THIN,
                            "per_dollar": round(back / flat, 2) if flat else None,
                            "flat": round(back - flat, 2),
                            "rolled": round(sum(s["profit"] for s in done), 2)},
                "sure": [{"confidence": k, "label": label, **review_record.line(
                    [r for r in said if r["review"]["confidence"] == k])}
                    for k, label in banker_review.CONFIDENCE]}
    finally:
        if own:
            conn.close()
