"""Re-measure the halfway check's constants (`hkrd/model/halfway.py`).

    python -m hkrd.jobs.fit_halfway --db data/hkrd.db

Reads every settled race that v2 scored before it was run and that has prices at
each of eight moments before the off, and prints:

  - how the price, v2 and their average scored at each moment, for the win (log
    loss on the winner) and the places (Brier), and v2's best share;
  - the two powers behind the likely price, fitted on the earlier meetings and
    tested on the later ones;
  - the range eight finishing prices in ten fell inside.

Prints; it writes nothing. The constants live in the module, next to what they
mean, and this exists so nobody has to take them on trust -- and so they can be
checked again on races that were not in the first measurement (`--since`).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from hkrd.model import halfway as rule
from hkrd.query import gbm, halfway, market
from hkrd.store.connect import Connection, db_path, get_conn

__all__ = ["readings", "measure", "main"]

MINUTES = {"early": (720, 480, 240, 120, 60, 30), "late": (10, 3)}
BANDS = (0, 5, 10, 20, 40, float("inf"))


def readings(conn: Connection, since: str) -> pd.DataFrame:
    """One row per runner per moment, through the same function the page reads."""
    rows: list[dict] = []
    for date, in conn.execute("SELECT DISTINCT race_date FROM market_close WHERE race_date >= ? "
                              "ORDER BY 1", (since,)).fetchall():
        scores = gbm.scores(date, conn=conn)
        for race in conn.execute("SELECT race_no, off_time FROM races WHERE race_date = ?",
                                 (date,)).fetchall():
            no = race["race_no"]
            field = [m for (r, _), m in sorted(scores.items()) if r == no]
            ran = {r["horse_no"]: r for r in conn.execute(
                "SELECT horse_no, place, win_odds FROM runners WHERE race_date = ? AND "
                "race_no = ? AND place > 0 AND win_odds > 1", (date, no))}
            if not field or {m["horse_no"] for m in field} != set(ran):
                continue                        # a runner without a place or a price
            off = datetime.fromisoformat(f"{date}T{race['off_time']}")
            got: list[dict] = []
            for stage, minutes in MINUTES.items():
                for m in minutes:
                    at = conn.execute(
                        "SELECT max(captured_at) FROM odds_snapshots WHERE race_date = ? AND "
                        "race_no = ? AND captured_at <= ?",
                        (date, no, (off - timedelta(minutes=m)).isoformat())).fetchone()[0]
                    x = (halfway.reading(market.latest_prices(date, no, at=at, conn=conn),
                                         field, stage) if at else "no capture")
                    if isinstance(x, str) or any(r["pool_place_pct"] is None for r in x.values()):
                        break
                    got += [{"race": f"{date} {no}", "date": date, "stage": stage, "minutes": m,
                             "horse_no": h, **r, "final": ran[h]["win_odds"],
                             "place": ran[h]["place"]} for h, r in x.items()]
            if len(got) == len(field) * sum(map(len, MINUTES.values())):
                rows += got                     # priced at every moment, or not at all
    return pd.DataFrame(rows)


def _score(d: pd.DataFrame, share: float) -> tuple[float, float]:
    win = (1 - share) * d.price_pct + share * d.v2_pct
    place = (1 - share) * d.price_place_pct + share * d.v2_place_pct
    loss = -np.log(win / 100) * (d.place == 1)
    return float(loss.groupby(d.race).sum().mean()), _brier(d, place)


def _brier(d: pd.DataFrame, place_pct: pd.Series) -> float:
    return float(((place_pct / 100 - (d.place <= 3)) ** 2).groupby(d.race).mean().mean())


def _powers(d: pd.DataFrame) -> np.ndarray:
    key = [d.race, d.minutes]
    centred = lambda s: (s - s.groupby(key).transform("mean")).to_numpy()   # noqa: E731
    x = np.column_stack([centred(np.log(d.price_pct)), centred(np.log(d.v2_pct))])
    return np.linalg.lstsq(x, centred(-np.log(d.final)), rcond=None)[0]


def _ranges(d: pd.DataFrame) -> list[tuple]:
    r = d.final / d.likely
    out = []
    for lo, hi in zip(BANDS, BANDS[1:]):
        z = r[(d.likely >= lo) & (d.likely < hi)]
        inside = ((d.final >= d.low) & (d.final <= d.high))[z.index].mean()
        out.append((lo, hi, len(z), *z.quantile([.1, .5, .9]).round(2), round(float(inside), 2)))
    return out


def measure(d: pd.DataFrame) -> dict:
    """How each forecast scored at each moment: `model.halfway.SCORES`."""
    out: dict = {"races": int(d.race.nunique()), "through": str(d.date.max()), "scores": {}}
    for m, z in d.groupby("minutes", sort=False):
        share = rule.V2_SHARE[z.stage.iloc[0]]
        (pw, _), (vw, vp), (hw, hp) = (_score(z, s) for s in (0, 1, share))
        grid = {s / 20: _score(z, s / 20) for s in range(21)}
        out["scores"][int(m)] = {
            "price": round(pw, 3), "v2": round(vw, 3), "half": round(hw, 3),
            "pool_place": round(_brier(z, z.pool_place_pct), 4),
            "win_place": round(_brier(z, z.win_place_pct), 4),
            "v2_place": round(vp, 4), "half_place": round(hp, 4),
            "best_share": min(grid, key=lambda s: grid[s][0]),
            "best_share_place": min(grid, key=lambda s: grid[s][1])}
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", default=str(db_path()))
    ap.add_argument("--since", default="2026-09-06", help="first meeting to read")
    a = ap.parse_args(argv)
    conn = get_conn(a.db)
    try:
        d = readings(conn, a.since)
    finally:
        conn.close()
    if d.empty:
        print("fit_halfway: no settled race has v2's scores and prices at all eight moments")
        return 1
    got = measure(d)
    print(f"{got['races']} races, {d.date.nunique()} meetings, {d.date.min()} to {got['through']}")
    print("minutes out: win price / v2 / mixed (best share) | "
          "places pool / win price / v2 / mixed (best share)")
    for m, s in got["scores"].items():
        print(f"  {m:>4}  {s['price']:.3f} {s['v2']:.3f} {s['half']:.3f} ({s['best_share']:.2f}) | "
              f"{s['pool_place']:.4f} {s['win_place']:.4f} {s['v2_place']:.4f} "
              f"{s['half_place']:.4f} "
              f"({s['best_share_place']:.2f})")
    dates = sorted(d.date.unique())
    cut = dates[int(len(dates) * .6)]
    for stage, z in d.groupby("stage", sort=False):
        miss = float(np.exp(np.abs(np.log(z.final / z.likely)).median()) - 1)
        now = float(np.exp(np.abs(np.log(z.final / z.price)).median()) - 1)
        print(f"\n{stage}: powers on (price, v2) in use {rule.DRIFT[stage]}, fitted on all "
              f"{_powers(z).round(2)}, before {cut} {_powers(z[z.date < cut]).round(2)}")
        print(f"  median miss: the likely price {100 * miss:.0f}%, the price on the board "
              f"{100 * now:.0f}%")
        print("  likely price from-to, readings, final over likely at 10/50/90%, inside our range")
        for lab, y in (("every meeting", z), (f"from {cut}", z[z.date >= cut])):
            print(f"   {lab}")
            for r in _ranges(y):
                print("    ", *r)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
