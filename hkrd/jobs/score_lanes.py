"""Each unrun runner's lane once settled and at the home turn, from the lane models learned on
HKJC's aerial stills (model/aerial_lane) -> runner_lane.

A job and not a request: pages never load LightGBM (gbm-SPEC section 6), so the pace map reads
what this stores. jobs/score_shape calls it for every meeting it scores, so the lanes follow the
shape scores within its ten-minute tick, and a lane refit (jobs/scrape_aerial) reaches every card
the same way: the stored rows name the fit and the scores they came from, and a change to either
scores the card again. The settled frame of a 1000 m race is 400 m out, the turn model's mark;
the Sha Tin straight has no rail to count lanes from and is left to the comment-trained lane.
"""
from __future__ import annotations

import datetime as dt
import hashlib
from typing import Any

from hkrd.model import aerial_lane
from hkrd.store import aerial as store
from hkrd.store import gbm as gbm_store
from hkrd.store.connect import Connection, transaction

__all__ = ["score"]


def score(conn: Connection, date: str) -> str | None:
    """Score a meeting's unrun races; a line for the report, or None when nothing needed doing."""
    models = store.latest_lane_models(conn)
    if not models:
        return None
    unrun = sorted(r["race_no"] for r in gbm_store.unrun_races(conn, date))
    rows = store.card_lane_rows(conn, date, unrun)
    if rows.empty:
        return None
    rows = rows[~((rows.venue == "ST") & (rows.surface == "Turf") & (rows.distance == 1000))]
    if rows.empty:
        return None
    fitted = max(m["fitted_at"] for m in models.values())
    key = hashlib.sha1(f"{fitted}|{rows.scored_at.max()}|{len(rows)}".encode()).hexdigest()
    if store.lane_keys(conn, date, unrun) == {key}:
        return None
    f = aerial_lane.features(rows)
    boosters = {k: aerial_lane.booster(m["model_text"]) for k, m in models.items()}
    turn = aerial_lane.predict(boosters["turn"], f) if "turn" in boosters else None
    out: list[dict[str, Any]] = []
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    for i, r in enumerate(f.itertuples()):
        settle_model = boosters.get("settle" if r.distance > 1000 else "turn")
        settle = float(aerial_lane.predict(settle_model, f.iloc[[i]])[0]) if settle_model is not None else None
        out.append(dict(race_date=date, race_no=int(r.race_no), horse_no=int(r.horse_no),
                        lane_settle=None if settle is None else round(settle, 3),
                        lane_turn=None if turn is None else round(float(turn[i]), 3),
                        fitted_at=fitted, inputs_key=key, scored_at=now))
    with transaction(conn):
        n = store.write_lanes(conn, date, unrun, out)
    return f"{date}: lanes for {n} runners from the aerial lane models fitted {fitted}"
