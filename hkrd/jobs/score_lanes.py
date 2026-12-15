"""Each unrun runner's lane once settled and at the home turn, from the lane models learned on
HKJC's aerial stills (model/aerial_lane) -> runner_lane.

A job and not a request: pages never load LightGBM (gbm-SPEC section 6), so the pace map reads
what this stores. jobs/score_shape calls it for every meeting it scores, so the lanes follow the
shape scores within its ten-minute tick, and a lane refit (jobs/scrape_aerial) reaches every card
the same way: the stored rows name the fit and the scores they came from, and a change to either
scores the card again. The settled lanes are each race's field drawn as a field (model/aerial_lane:
a horse drawn one off takes the rail when it is free), stored with each horse's own chance of
every lane; the turn is the measured move from the lane drawn. A 1000 m race settles at the turn's mark;
the Sha Tin straight has no rail to count lanes from and is left to the comment-trained lane.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from typing import Any

from hkrd.model import aerial_lane
from hkrd.store import aerial as store
from hkrd.store import gbm as gbm_store
from hkrd.store.connect import Connection, transaction

__all__ = ["score"]


def score(conn: Connection, date: str) -> str | None:
    """Score a meeting's unrun races; a line for the report, or None when nothing needed doing."""
    models = {k: m for k, m in store.latest_lane_models(conn).items() if k in aerial_lane.FRAMES}
    if not models:
        return None
    have = sorted({m["version"] for m in models.values()})
    if have != [aerial_lane.VERSION] or set(models) != set(aerial_lane.FRAMES):
        # another version is another kind of model (1.0 was a regression on each frame alone): the
        # card keeps the lanes it has until scrape_aerial --fit stores this version's
        return f"{date}: lanes not scored -- the stored lane fit is {'/'.join(have)}, this code reads {aerial_lane.VERSION}"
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
    ps = aerial_lane.settle_probs(aerial_lane.booster(models["settle"]["model_text"]), f)   # each horse's own
    s_lane = aerial_lane.draw_field(ps, f)                                                     # the field's
    pt = aerial_lane.turn_probs(aerial_lane.booster(models["turn"]["model_text"]), f, s_lane)
    t_lane, _ = aerial_lane.most_likely(pt)
    out: list[dict[str, Any]] = []
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    for i, r in enumerate(f.itertuples()):
        # a 1000 m race settles at the home turn's own mark: both frames read the turn
        settle, sp = (s_lane[i], ps[i]) if r.distance > 1000 else (t_lane[i], pt[i])
        out.append(dict(race_date=date, race_no=int(r.race_no), horse_no=int(r.horse_no),
                        lane_settle=float(settle), lane_turn=float(t_lane[i]),
                        settle_probs=json.dumps([round(float(v), 3) for v in sp]),
                        turn_probs=json.dumps([round(float(v), 3) for v in pt[i]]),
                        fitted_at=fitted, inputs_key=key, scored_at=now))
    with transaction(conn):
        n = store.write_lanes(conn, date, unrun, out)
    return f"{date}: lanes for {n} runners from the aerial lane models fitted {fitted}"
