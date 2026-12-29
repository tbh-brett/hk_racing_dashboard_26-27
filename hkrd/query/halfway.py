"""The halfway check for one race: the price, v2, the average of the two, and
where the price is likely to finish (`model/halfway` has the arithmetic and what
it was measured on).

WHICH PRICE decides which rule, not what time it is now. A price captured twelve
hours out is an early price whenever it is read, and a page whose figures moved
with the clock would change under an ETag that says nothing has.

ONCE THE OFF HAS PASSED the price alone is the best forecast, so nothing new is
mixed. The check then keeps what it said before the late money -- the last
capture more than ten minutes out -- so it can be held against the result.

THE EVENING BEFORE there is no price unless someone asks for one: the unattended
capture starts at midnight on the race day. That is when this check is wanted
most, so the note says how to ask rather than leaving the column blank.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import numpy as np

from hkrd.derive.probability import devig, market_place_probability, place_from_win
from hkrd.model import halfway as rule
from hkrd.query import market, pools
from hkrd.store.connect import Connection

__all__ = ["for_race", "reading"]

NO_PRICE_YET = ("No tote price yet. HKJC opens the pool around midday the day before "
                "and this site reads it from midnight: click ODDS at the top of the "
                "page to read it now.")
# The same in the width of the race bar.
NO_PRICE_SHORT = "No price yet: click ODDS at the top to read it now."
AWT_NOTE = ("Has won on the all-weather and never on turf. The model reads those wins as "
            "turf form and is too high: over six seasons it expected 136 such runners "
            "to place and 90 did. Believe the price.")


def _capture(conn: Connection, date: str, race_no: int,
             off_time: str | None) -> tuple[str | None, str]:
    """The capture to read and the stage it belongs to: early, late or done."""
    last = conn.execute("SELECT max(captured_at) FROM odds_snapshots WHERE race_date = ? "
                        "AND race_no = ?", (date, race_no)).fetchone()[0]
    over = conn.execute(
        "SELECT EXISTS(SELECT 1 FROM market_close WHERE race_date = ? AND race_no = ?) "
        "OR EXISTS(SELECT 1 FROM runners WHERE race_date = ? AND race_no = ? "
        "AND win_odds IS NOT NULL)", (date, race_no, date, race_no)).fetchone()[0]
    if last is None:
        return None, "done" if over else "early"
    to_off = market.minutes_to_off(date, off_time, datetime.fromisoformat(last[:19]))
    if to_off is None:                          # no off time on the card
        return (None, "done") if over else (last, "early")
    if not over and to_off > 0:
        return last, "early" if to_off > market.LATE_MINUTES else "late"
    cut = (datetime.fromisoformat(last[:19])
           + timedelta(minutes=to_off - market.LATE_MINUTES)).isoformat()
    return conn.execute("SELECT max(captured_at) FROM odds_snapshots WHERE race_date = ? "
                        "AND race_no = ? AND captured_at < ?",
                        (date, race_no, cut)).fetchone()[0], "done"


def _pool(conn: Connection, date: str, race_no: int, captured: str) -> float | None:
    """The win pool when these prices were read. Its reading is stored by a
    second request a few seconds after them."""
    until = (datetime.fromisoformat(captured[:19]) + timedelta(minutes=2)).isoformat()
    r = conn.execute("SELECT turnover FROM odds_pool_turnover WHERE race_date = ? AND "
                     "race_no = ? AND pool = 'WIN' AND captured_at <= ? "
                     "ORDER BY captured_at DESC LIMIT 1", (date, race_no, until)).fetchone()
    return r["turnover"] if r else None


def _awt_only(conn: Connection, date: str, names: list[str]) -> set[str]:
    """Winners on the all-weather that have never won on turf."""
    rows = conn.execute(
        "SELECT r.horse_name FROM runners r JOIN races a USING (race_date, race_no) "
        f"WHERE r.horse_name IN ({', '.join('?' * len(names))}) AND r.place = 1 "
        "AND r.race_date < ? GROUP BY r.horse_name "
        "HAVING sum(a.surface = 'AWT') > 0 AND sum(a.surface = 'Turf') = 0",
        (*names, date))
    return {r["horse_name"] for r in rows}


def _place_note(pool: float | None, won: float) -> str | None:
    """Said when the market's two prices for a place disagree, or one is missing:
    PRICE on the page is then neither of the numbers the reader can work out."""
    if pool is None:
        return "No place prices yet, so PLACE is read from the win price."
    if abs(pool - won) < rule.PLACE_SPLIT:
        return None
    return (f"The place pool says {100 * pool:.0f}% and the win price {100 * won:.0f}%. They often "
            f"disagree before the last money lands, so PRICE for a place is their average.")


def reading(prices: list[dict[str, Any]], field: list[dict[str, Any]],
            stage: str) -> dict[int, dict[str, Any]] | str:
    """One capture's prices against v2's field: a row per runner, or the reason
    there is none. A field with a runner missing a price has no book to share
    out, so it is refused whole rather than read over the runners it has."""
    by_no = {p["horse_no"]: p for p in prices}
    short = [m["horse_name"] for m in field
             if not (by_no.get(m["horse_no"]) or {}).get("win_odds")]
    if short:
        return (f"{', '.join(short[:3])}{' and others' if len(short) > 3 else ''} "
                f"{'has' if len(short) == 1 else 'have'} no win price yet.")
    odds = [by_no[m["horse_no"]]["win_odds"] for m in field]
    price = devig(odds)
    v2 = np.array([m["model_pct"] for m in field], float)
    v2 = v2 / v2.sum()                          # stored to a tenth of a point
    half = rule.mix(price, v2, stage)
    likely = rule.likely_price(price, v2, sum(1 / o for o in odds), stage)
    places = pools.places_paid(len(field))
    quoted = [by_no[m["horse_no"]]["place_odds"] for m in field]
    pool = market_place_probability(quoted, places=places) if all(quoted) else None
    won = place_from_win(price, places=places)
    market_place = rule.market_place(won, pool)
    v2_place = np.array([m["place_pct"] for m in field], float) / 100
    place = rule.mix(market_place, v2_place, stage)
    pct = lambda x: round(100 * float(x), 1)    # noqa: E731
    out = {}
    for i, m in enumerate(field):
        low, high = rule.usual_range(float(likely[i]), stage)
        out[m["horse_no"]] = {
            "win_pct": pct(half[i]), "price": odds[i], "price_pct": pct(price[i]),
            "v2_pct": pct(v2[i]),
            "place_pct": pct(place[i]), "price_place_pct": pct(market_place[i]),
            "pool_place_pct": None if pool is None else pct(pool[i]),
            "win_place_pct": pct(won[i]), "v2_place_pct": m["place_pct"],
            "place_note": _place_note(None if pool is None else float(pool[i]), float(won[i])),
            "likely": round(float(likely[i]), 1),
            "low": round(low, 1), "high": round(high, 1), "note": None}
    return out


def for_race(date: str, race_no: int, *, scores: dict[tuple[int, int], dict[str, Any]],
             conn: Connection) -> dict[str, Any]:
    """The check for a race whose v2 chances the caller has already read
    (`query/gbm.scores`). `runners` is empty exactly when `note` says why."""
    race = conn.execute("SELECT off_time, surface FROM races WHERE race_date = ? AND "
                        "race_no = ?", (date, race_no)).fetchone()
    field = [m for (rno, _), m in sorted(scores.items()) if rno == race_no]
    captured, stage = _capture(conn, date, race_no, race["off_time"] if race else None)
    base = "early" if stage == "done" else stage
    out: dict[str, Any] = {
        "stage": stage, "captured_at": captured, "pool": None, "thin": False,
        "v2_share_pct": round(100 * rule.V2_SHARE[base]), "note": None, "short": None,
        "measured": {"races": rule.MEASURED["races"], "through": rule.MEASURED["through"],
                     "in_range_pct": rule.MEASURED["in_range_pct"],
                     "miss_pct": rule.MEASURED["miss_pct"][base],
                     "board_miss_pct": rule.MEASURED["board_miss_pct"][base]},
        "runners": {}}
    if not field:
        out["note"] = "The model has not scored this race."
        return out
    if captured is None:
        if stage == "done":
            out["note"] = "No price was kept from before the last ten minutes."
        else:
            out["note"], out["short"] = NO_PRICE_YET, NO_PRICE_SHORT
        return out
    pool = out["pool"] = _pool(conn, date, race_no, captured)
    if (pool or 0) < rule.MIN_POOL and (pool is not None or captured < market.day_start(date)):
        held = "an unknown amount" if pool is None else f"${pool:,.0f}"
        out["note"] = f"Only {held} in the win pool: too little for its prices to mean anything."
        return out
    out["thin"] = pool is not None and pool < rule.TESTED_POOL
    got = reading(market.latest_prices(date, race_no, at=captured, conn=conn), field, base)
    if isinstance(got, str):
        out["note"] = got
        return out
    if race["surface"] == "Turf":
        awt = _awt_only(conn, date, [m["horse_name"] for m in field])
        for m in field:
            r = got[m["horse_no"]]
            if m["horse_name"] in awt and r["v2_pct"] > r["price_pct"]:
                r["note"] = AWT_NOTE
    out["runners"] = got
    return out
