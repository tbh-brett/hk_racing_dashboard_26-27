"""A horse's pace profile before a race: how it usually begins and how it usually finishes.

One definition, read by the fit that measures what each profile does under each pace
(`jobs/fit_pace_view`) and by the Form Guide's pace map (`query/pace_view`), so the type
a horse is shown as is the type the figures beside it were measured on.

Two axes, kept apart because they are different things:

  early   where it sits at the first call: its usual share of the field ahead of it
          (0 = led, 1 = last), how often it raced 1st-2nd, and how often it led
  finish  its usual closing section against its own fields (`runner_pace.late_dev`,
          seconds per 400m, negative = quicker than the field)

Neither is the running STYLE (`derive/pace.habitual_style`), which is a four-way label
from the first call alone, and neither is the race's PACE, which is one value per race
(`derive/tempo`). AGENTS.md: they get separate columns and never stand in for each other.

Pure: runs in, a dict out. Runs are a horse's own, NEWEST FIRST, every one strictly before
the race being profiled -- the caller guarantees that, which is the walk-forward rule.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from statistics import mean
from typing import Any

__all__ = ["EARLY_RUNS", "RATE_RUNS", "SPEED_RUNS", "FINISH_CUTS", "FINISHES",
           "early_share", "profile", "finishing_habit"]

# How far back each reading looks. Three runs for the usual position, as the model's
# `hab_early` does; ten for how often it led or raced up there, which needs more runs to
# be a rate; five for the sectional averages.
EARLY_RUNS = 3
RATE_RUNS = 10
SPEED_RUNS = 5

# Terciles of the usual closing section across the archive's runners, Sep 2019 to
# Dec 2026: a third of horses finish faster than -0.122 s/400 against their fields
# and a third slower than +0.185.
FINISH_CUTS = (-0.122, 0.185)
FINISHES = ("quickens", "holds", "fades")


def early_share(first_call: int | None, field: int | None) -> float | None:
    """The share of the field ahead at the first call: 0 led, 1 was last."""
    if first_call is None or not field or field < 2:
        return None
    return (first_call - 1) / (field - 1)


def _present(runs: Sequence[Mapping[str, Any]], key: str, n: int) -> list[float]:
    out = [r[key] for r in runs if r.get(key) is not None]
    return [float(x) for x in out[:n]]


def profile(runs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The profile from a horse's runs, newest first.

    Each run carries `first_call` and `field` (for its early share), `early_dev` and
    `late_dev` (its first and last sections against its own field). A run that lacks one
    reading still counts for the others: a horse pulled up has a first call and no
    closing section. Every value is None where the record has nothing to say -- a
    first-starter has no profile, and "midfield" invented from no evidence would print
    in the same ink as a measured one.
    """
    shares = [early_share(r.get("first_call"), r.get("field")) for r in runs]
    shares = [s for s in shares if s is not None]
    calls = [r["first_call"] for r in runs if r.get("first_call") is not None][:RATE_RUNS]
    early = _present(runs, "early_dev", SPEED_RUNS)
    late = _present(runs, "late_dev", SPEED_RUNS)
    fin = mean(late) if late else None
    return {
        "early_share": round(mean(shares[:EARLY_RUNS]), 4) if shares else None,
        "front_rate": round(sum(c <= 2 for c in calls) / len(calls), 4) if calls else None,
        "lead_rate": round(sum(c <= 1 for c in calls) / len(calls), 4) if calls else None,
        "esz": round(mean(early), 4) if early else None,
        "late": round(fin, 4) if fin is not None else None,
        "finish": finishing_habit(fin),
        "runs": len(runs),
    }


def finishing_habit(late: float | None) -> str | None:
    """Quickens, holds or fades: the horse's usual closing section against its fields,
    cut at the archive's terciles."""
    if late is None:
        return None
    if late < FINISH_CUTS[0]:
        return FINISHES[0]
    if late <= FINISH_CUTS[1]:
        return FINISHES[1]
    return FINISHES[2]
