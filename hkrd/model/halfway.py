"""Halfway between v2 and the price, and where the price is likely to finish.

The question is the owner's: "is my view on point or far off?", asked before the
late money. The final price is the best forecast there is, and it does not exist
yet: half an hour before the off about a seventh of the win pool is in. Until
then the price and v2 (the fundamental model, scored before any price) forecast
about equally well, they are wrong about different horses, and their average
beats both of them.

This is not `model/blend.py`, and it does not contradict it. That one mixes a
rating with the CLOSING price, where the fitted weight on the rating is zero.
The same is true of v2: mixed into the last price before the shut it adds
nothing. The mix earns its place only while the money is still to come, so the
share v2 gets falls as the off approaches and is nothing once it has passed.

THE SHARE IS A ROUND NUMBER ON PURPOSE. Any share from 40% to 60% scores the
same before the last ten minutes, and "add the two and halve it" can be checked
by eye. Inside the last ten minutes the best share is 35%, so a third.

A PLACE HAS TWO MARKET PRICES, the place pool's and the one the win price implies
(`derive/probability.place_from_win`), and the market's half is the two averaged.
An early place pool is small enough for one bet to turn over: on 29 Dec 2026
COUNTRY PRIDE went from 1.4 to 1.0 for a place inside an hour with its win price
unmoved, and a check that read the pool alone took it from 56% to 71%. This season
28 horses had an early place pool 25 points or more above their win price: read
from the pool alone the check gave them 54%, and 12 of them placed (43%).

THE LIKELY PRICE is where races like this one finished, not a target and not a
timing edge: settlement is tote, and everybody is paid the final dividend. It is
the price and v2 multiplied, each to a fitted power, and shared out again over
the field. The two powers add to more than one because the late money spreads a
book out: favourites hold, outsiders drift. Half the way to v2, the rule of
thumb this replaced, left outsiders finishing 45% longer than it said.

Every number here is measured, on prices captured at 12, 8, 4, 2 and 1 hours and
30 minutes before the off (`early`) and 10 and 3 minutes before it (`late`).
Re-derive them with `python -m hkrd.jobs.fit_halfway`.
"""
from __future__ import annotations

import numpy as np

__all__ = ["V2_SHARE", "DRIFT", "RANGE", "MIN_POOL", "TESTED_POOL", "MEASURED",
           "SCORES", "PLACE_SPLIT", "mix", "market_place", "likely_price", "usual_range"]

# v2's share of the average, by how far from the off the PRICE was captured.
V2_SHARE = {"early": 1 / 2, "late": 1 / 3}

# (power on the price's chance, power on v2's), fitted on the final price.
DRIFT = {"early": (0.80, 0.45), "late": (0.80, 0.35)}

# Eight in ten finished between these multiples of the likely price, by how
# short the likely price is: (likely price below, low, high).
RANGE: dict[str, tuple[tuple[float, float, float], ...]] = {
    "early": ((5, 0.80, 1.60), (10, 0.65, 1.70), (20, 0.60, 1.70),
              (40, 0.55, 1.85), (float("inf"), 0.60, 1.70)),
    "late": ((5, 0.80, 1.55), (10, 0.65, 1.60), (20, 0.60, 1.60),
             (40, 0.55, 1.65), (float("inf"), 0.70, 1.60)),
}

# The place pool and the win price this far apart on a place are both named.
PLACE_SPLIT = 0.12

# Below this a win pool is a handful of bets and its prices are noise, however
# plausible they look (AGENTS.md: 2.2 is one person having bet). Nothing is said.
MIN_POOL = 50_000
# The thinnest win pool in the races this was measured on. Between the two the
# check is shown and said to be outside what was tested.
TESTED_POOL = 175_000

# What the page says about its own record. `python -m hkrd.jobs.fit_halfway`,
# 28 Dec 2026. The miss is the median distance from the finishing price, over
# every runner: of the likely price, and of the price on the board.
MEASURED = {
    "races": 254, "meetings": 26, "through": "2026-12-26",
    "miss_pct": {"early": 31, "late": 29},
    "board_miss_pct": {"early": 49, "late": 44},
    "in_range_pct": 80,
}
# Minutes before the off: win log loss of the price, v2 and the two mixed, then
# the places' Brier score of the place pool, the win price's own place chance, v2
# and the mix of all three (29 Dec 2026). Lower is better.
SCORES = {
    720: (2.266, 2.261, 2.235, 0.1646, 0.1632, 0.1628, 0.1606),
    480: (2.262, 2.261, 2.233, 0.1645, 0.1630, 0.1628, 0.1607),
    240: (2.249, 2.261, 2.226, 0.1632, 0.1623, 0.1628, 0.1604),
    120: (2.246, 2.261, 2.224, 0.1620, 0.1618, 0.1628, 0.1601),
    60: (2.243, 2.261, 2.222, 0.1621, 0.1616, 0.1628, 0.1600),
    30: (2.244, 2.261, 2.223, 0.1620, 0.1615, 0.1628, 0.1599),
    10: (2.229, 2.261, 2.210, 0.1625, 0.1613, 0.1628, 0.1591),
    3: (2.226, 2.261, 2.210, 0.1607, 0.1608, 0.1628, 0.1590),
}


def mix(price: np.ndarray, v2: np.ndarray, stage: str) -> np.ndarray:
    """The check itself: each runner's two chances, averaged. One weight for
    the race, so chances that each add to one still do."""
    w = V2_SHARE[stage]
    return (1 - w) * np.asarray(price, float) + w * np.asarray(v2, float)


def market_place(won: np.ndarray, pool: np.ndarray | None) -> np.ndarray:
    """What the market says of a place: the chance the win prices imply and the
    place pool's own, averaged. The first alone where no pool was captured."""
    return np.asarray(won, float) if pool is None else (np.asarray(won, float) + pool) / 2


def likely_price(price: np.ndarray, v2: np.ndarray, book: float,
                 stage: str) -> np.ndarray:
    """Where each price tends to finish, given the race's win chances from the
    price and from v2. `book` is what the prices on the board add to (about
    1.22 at HKJC's takeout), so the answer is a tote price like the one shown."""
    a, b = DRIFT[stage]
    g = np.clip(price, 1e-6, 1) ** a * np.clip(v2, 1e-6, 1) ** b
    return np.maximum(1 / (g / g.sum() * book), 1.0)


def usual_range(likely: float, stage: str) -> tuple[float, float]:
    """The prices eight in ten finished between, for a likely price like this."""
    lo, hi = next((a, b) for below, a, b in RANGE[stage] if likely < below)
    return max(likely * lo, 1.0), likely * hi
