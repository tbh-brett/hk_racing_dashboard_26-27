"""What $1 on a runner paid back in the four pools the owner bets.

The owner judges value in WIN, PLACE, QUINELLA and QUINELLA PLACE, not in a win
rate short favourites can inflate (26 Oct 2026), so a record that says only
"won 10 of 89" answers a question he does not bet. This settles each runner at
HKJC's own dividends: WIN and PLACE on the horse, QIN and QPL on the horse with
the race favourite (with the second favourite when it IS the favourite) -- the
partner the blackbook review struck every pair with.

A return is dollars back per dollar staked: 1.00 is break-even, 0.83 is
seventeen cents a dollar lost. A race with no dividends recorded is left out of
the returns rather than read as a loss.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from hkrd.store.connect import Connection

__all__ = ["returns", "summary", "POOLS"]

POOLS = ("win", "place", "qin", "qpl")


def returns(conn: Connection, since: str) -> dict[tuple[str, int, int], dict[str, float]]:
    """{(race_date, race_no, horse_no): {win, place, qin, qpl}} for every
    finished runner since `since` in a race HKJC published dividends for."""
    div: dict[tuple, float] = {}
    paid: set[tuple[str, int]] = set()
    for r in conn.execute(
            "SELECT race_date, race_no, pool, combination, dividend_per_10 FROM dividends "
            "WHERE race_date >= ? AND pool IN ('WIN', 'PLACE', 'QIN', 'QPL')", (since,)):
        key = (r[0], r[1], r[2], r[3].replace(" ", ""))
        div[key] = div.get(key, 0.0) + (r[4] or 0.0) / 10.0
        paid.add((r[0], r[1]))
    field: dict[tuple[str, int], list[tuple[float, int]]] = defaultdict(list)
    for r in conn.execute(
            "SELECT race_date, race_no, horse_no, win_odds FROM runners "
            "WHERE race_date >= ? AND place IS NOT NULL AND win_odds > 1", (since,)):
        if (r[0], r[1]) in paid:
            field[(r[0], r[1])].append((r[3], r[2]))
    out = {}
    for (d, no), runners in field.items():
        by_price = sorted(runners)
        favs = [h for _, h in by_price[:2]]
        for _, h in runners:
            partner = favs[1] if favs and favs[0] == h and len(favs) > 1 else favs[0]
            a, b = sorted((h, partner))
            pair = f"{a},{b}"
            out[(d, no, h)] = {
                "win": div.get((d, no, "WIN", str(h)), 0.0),
                "place": div.get((d, no, "PLACE", str(h)), 0.0),
                "qin": div.get((d, no, "QIN", pair), 0.0) if partner != h else 0.0,
                "qpl": div.get((d, no, "QPL", pair), 0.0) if partner != h else 0.0}
    return out


def summary(items: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """A record from runs that each carry `won`, `top3`, `expected` (the tote's
    win chance) and `money` (from `returns`, or None): runs, won, expected,
    A/E, top3 and the mean return per $1 in each pool over the runs paid."""
    items = list(items)
    won = sum(1 for i in items if i["won"])
    expected = sum(i["expected"] for i in items)
    paid = [i["money"] for i in items if i.get("money")]
    return {"runs": len(items), "won": won, "expected": round(expected, 1),
            "ae": round(won / expected, 2) if expected else None,
            "top3": sum(1 for i in items if i["top3"]), "paid": len(paid),
            "returns": ({p: round(sum(m[p] for m in paid) / len(paid), 2) for p in POOLS}
                        if paid else None)}
