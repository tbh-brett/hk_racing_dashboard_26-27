"""What each type of horse has done under each pace, and how a field's pace projects -> `pace_view_record`.

    python -m hkrd.jobs.fit_pace_view
    python -m hkrd.jobs.fit_pace_view --db scratch.db

On every settled race since 2019 with a pace reading (race_tempo, tempo-2.0):
- each start's pace profile from the horse's EARLIER starts only (derive/pace_profile);
- its race's field make-up;
- the record model/pace_view builds from them: win and place against the final price for every
  early third x pace, and the projection of a field's pace with its walk-forward record.

About twenty seconds of pandas. Before dawn from cron after a meeting has settled; a run with
nothing new since the newest row (at this version) says so and writes nothing. The Form Guide's
pace map reads the newest row.
"""
from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd

from hkrd.derive import pace_profile
from hkrd.derive.probability import place_from_win
from hkrd.model import pace_view
from hkrd.store import pace_view as store
from hkrd.store.coerce import parse_running_positions
from hkrd.store.connect import Connection, get_conn, init_db, transaction

__all__ = ["PROFILE", "first_call", "profiles", "frames", "run"]

PROFILE = ["early_share", "front_rate", "lead_rate", "esz", "late", "finish"]
FIRST_SEASON = 2019
MIN_FIELD = 5


def first_call(token: object) -> int | None:
    pos = parse_running_positions(token)
    return pos[0] if pos else None


def _clean(v: object) -> object:
    return None if v is None or (isinstance(v, float) and v != v) else v


def profiles(h: pd.DataFrame) -> pd.DataFrame:
    """Each start's profile from the same horse's earlier starts. `h` is sorted by horse and
    date, as `store.history` returns it."""
    keep = pace_profile.RATE_RUNS
    out: dict[int, dict] = {}
    cols = ["race_date", "first_call", "field", "early_dev", "late_dev"]
    for _, g in h.groupby("horse_name", sort=False):
        prior: list[dict] = []                         # newest first
        for idx, rec in zip(g.index, g[cols].to_dict("records")):
            rec = {k: _clean(v) for k, v in rec.items()}
            earlier = [r for r in prior if r["race_date"] < rec["race_date"]]
            out[idx] = pace_profile.profile(earlier)
            prior = ([rec] + prior)[:keep + 1]
    return pd.DataFrame.from_dict(out, orient="index")[PROFILE]


def _season(dates: pd.Series) -> np.ndarray:
    d = pd.to_datetime(dates)
    return np.where(d.dt.month >= 8, d.dt.year, d.dt.year - 1)


def frames(conn: Connection, *, before: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(runs, races): one row per start of a settled race with its profile, its early third of
    the field, its pace and its prices; one row per race with its field's make-up and pace."""
    h = store.history(conn, before=before)
    h["first_call"] = h.running_positions.map(first_call)
    h = h.join(profiles(h))
    h["season"] = _season(h.race_date)
    h = h[h.season >= FIRST_SEASON].copy()
    k = ["race_date", "race_no"]
    h = h.sort_values(k + ["horse_no"]).reset_index(drop=True)
    h["third"] = h.groupby(k).early_share.rank(pct=True, method="average").map(pace_view.third_of)
    h["scenario"] = h.band.map(pace_view.scenario_of)

    races = []
    for (date, no), g in h.groupby(k, sort=False):
        facts = g.iloc[0]
        feats = pace_view.race_features(
            [{c: _clean(v) for c, v in p.items()} for p in g[PROFILE].to_dict("records")],
            {"distance": facts.distance, "going": facts.going, "venue": facts.venue, "surface": facts.surface})
        races.append({"race_date": date, "race_no": no, "season": int(facts.season), "tempo": facts.tempo,
                      "scenario": facts.scenario, **feats})
    races = pd.DataFrame(races)

    priced = h[(h.win_odds > 0) & h.scenario.notna() & (h.field >= MIN_FIELD)].copy()
    inv = 1.0 / priced.win_odds
    priced["p_win"] = inv / inv.groupby([priced.race_date, priced.race_no]).transform("sum")
    pp = np.empty(len(priced))
    for _, idx in priced.groupby(k).indices.items():
        p = priced.p_win.to_numpy()[idx]
        pp[idx] = place_from_win(p) if len(p) > 3 else 1.0
    priced["p_place"] = pp
    priced["won"] = (priced.place == 1).astype(int)
    priced["top3"] = (priced.place <= 3).astype(int)
    return priced, races


def run(db: Path | None = None, *, today: str | None = None, force: bool = False) -> str:
    today = today or dt.date.today().isoformat()
    conn = get_conn(db)
    try:
        init_db(conn)
        last, settled = store.latest_record(conn), store.last_settled(conn, before=today)
        if (not force and last and last.get("version") == pace_view.VERSION
                and last["through"] == settled):
            return (f"fit_pace_view: nothing new -- the record fitted {last['fitted_at']} already takes in "
                    f"every settled meeting to {settled}; 0 rows written")
        runs, races = frames(conn, before=today)
        if races.tempo.notna().sum() == 0:
            return "fit_pace_view: no race has a pace reading -- run rebuild_tempo first; 0 rows written"
        rec = pace_view.record(runs, races)
        now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
        with transaction(conn):
            store.save_record(conn, fitted_at=now, through=settled or today, record=rec)
        pr = rec["projection_record"]
        return (f"fit_pace_view: {rec['runs']:,} starts, {rec['races']:,} races with a pace, "
                f"{len(rec['cells'])} cells; projection walk-forward from {pr['from_season']}-"
                f"{(pr['from_season'] + 1) % 100:02d} over {pr['races']:,} races: called the pace right "
                f"{pr['called_right']:.0%} against {pr['chance']:.0%} by chance; a slow call of "
                f"{pace_view.STRONG:.0%}+ came true {pr['Slow']['strong']['came_true']:.0%} of "
                f"{pr['Slow']['strong']['races']:,}; 1 row written ({now})")
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=None)
    ap.add_argument("--force", action="store_true", help="fit even if nothing has settled since")
    a = ap.parse_args(argv)
    print(run(a.db, force=a.force))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
