"""Who leads, and where each runner settles: one answer, read by every page.

Until 31 Dec 2026 the dashboard answered this in three places. The Speed Map's gate ladder
used a fixed formula from September (`derive/settle`), the Form Guide and the Desk the
pace model of 23 October (`model/shape`), and the Briefing and Telegram counted habitual
leaders. Over 148 races to 29 December the pace model's first choice led 41% of the time
and the formula's 28%, and they named different horses in 61% of them. The owner did not
know there were several, and asked for one.

THE ANSWER IS THE PACE MODEL'S (`runner_shape`, scored for every declared runner within
minutes of the card): `pct`, its chance of being first at the first call, and `rank`,
where it is expected to settle. The race simulation is run on the same two numbers.

THE LIKELIEST LEADER IS PUT FIRST and the rest follow by expected position (`order`), as
the simulation has always run it. The model fits the two separately, and in a quarter of
races they had different horses in front: over 50 of those the likeliest leader led 16
times and the first by position 10, and the order as a whole was no further out (2.36
places against 2.37).

WHAT A HORSE USUALLY DOES IS NOT AN ANSWER TO IT. The running style (`derive/pace`) stays
on the pages as history: it knows nothing of today's gate or today's rivals.

A CLEAR LEADER is one given an even chance or better. On the season to 29 December those
were rated 63% on average and led 61% of the time (41 races of 197); in the rest the
likeliest leader led about one race in three, which is why the chance is always printed.
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from hkrd.model.pace_view import third_of
from hkrd.store.connect import Connection

__all__ = ["CLEAR", "SCORED_FROM", "meeting", "order", "record"]

CLEAR = 0.5
# The first card the pace model scored. An older one has no answer, and is not given another's.
SCORED_FROM = "2026-10-25"

_SQL = """
SELECT s.race_no, s.horse_no, u.horse_name, s.pred_early AS settle, s.p_lead, s.model_version
FROM runner_shape s
JOIN runners u ON u.race_date = s.race_date AND u.race_no = s.race_no AND u.horse_no = s.horse_no
WHERE s.race_date = ? AND s.pred_early IS NOT NULL
  AND coalesce(u.place_code, '') NOT LIKE 'W%'
ORDER BY s.race_no, s.horse_no
"""


def order(field: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """A race's runners as they should settle: the likeliest leader, then by expected
    position. Each needs `horse_no`, `settle` and `p_lead` (None where unscored)."""
    chances = [r for r in field if r["p_lead"] is not None]
    first = min(chances, key=lambda r: (-r["p_lead"], r["horse_no"]), default=None)
    return sorted(field, key=lambda r: (r is not first, r["settle"], r["horse_no"]))


def meeting(conn: Connection, date: str) -> dict[int, dict[str, Any]]:
    """Each scored race of a card: `settle` by horse number (expected position at the first
    call, 0 in front to 1 last, its rank and third of the field, and its chance to lead),
    `likely` the runners by that chance, and `clear`, the first of them when it has an even
    chance or better. A race the pace model has not scored is absent."""
    rows: dict[int, list[dict[str, Any]]] = {}
    for r in conn.execute(_SQL, (date,)):
        rows.setdefault(r["race_no"], []).append(dict(r))
    out: dict[int, dict[str, Any]] = {}
    for race_no, field in rows.items():
        settle = {r["horse_no"]: {"settle": round(r["settle"], 4), "rank": i,
                                  "third": third_of(i / len(field)),
                                  "pct": None if r["p_lead"] is None else round(100 * r["p_lead"])}
                  for i, r in enumerate(order(field), start=1)}
        likely = sorted((r for r in field if r["p_lead"] is not None),
                        key=lambda r: (-r["p_lead"], r["horse_no"]))
        named = [{"horse_no": r["horse_no"], "horse_name": r["horse_name"],
                  "pct": settle[r["horse_no"]]["pct"]} for r in likely]
        out[race_no] = {"settle": settle, "likely": named, "version": field[0]["model_version"],
                        "clear": named[0] if likely and likely[0]["p_lead"] >= CLEAR else None}
    return out


def record(conn: Connection) -> dict[str, Any] | None:
    """How the pace model has done this season, from its own nightly check (`jobs/fit_shape`):
    how far off its positions were, as a share of the field, and how often its first choice
    led. None before its first check."""
    row = conn.execute(
        "SELECT record_json FROM shape_models WHERE kind = 'early' AND version NOT LIKE '%+check-%' "
        "ORDER BY created_at DESC, version DESC LIMIT 1").fetchone()
    rec = json.loads(row[0] or "null") if row else None
    if not isinstance(rec, dict) or rec.get("mae_frac") is None:
        return None
    return {"off_share": rec["mae_frac"], "races": rec.get("races"),
            "first_choice_led": (rec.get("top_pick_led") or {}).get("model")}
