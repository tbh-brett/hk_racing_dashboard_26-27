"""The Race Day card — everything one race needs, in one call.

Design brief 01 names the moment this page is for: twenty minutes before a
race, with money about to go down. Four questions have to be answerable fast.

  Has the market moved since I last looked, and on which horse?
  Do my models disagree with the price, and where?
  Is anything here in my blackbook?
  Is this race concentrated enough to be worth covering?

The market price is the best predictor available -- its win odds rank horses
better (AUC 0.785) than every model here, the best of which reaches 0.727. So
odds are a first-class citizen and the models sit beside them as a second
opinion, never instead of them. Where a model disagrees with the price, that
disagreement is the interesting thing on the screen, and it is computed here
rather than left for the eye to find.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Any

from hkrd.derive.probability import devig
from hkrd.query import (background as background_q, blackbook as bb_q, book_tier,
                        gbm as gbm_q, gear as gear_q, h2h as h2h_q,
                        halfway as halfway_q, market as market_q,
                        money as money_q, movement as movement_q,
                        pools as pools_q, rating as rating_q, vet as vet_q)
from hkrd.query.formguide import recent_form
from hkrd.query.race import (get_horse_form, get_race, habitual_styles,
                             vet_form)
from hkrd.query.types import RaceLine

# How many pairs the card carries, ranked by the money on them. All 91 of a
# 14-runner field would be ~10 KB on a 36 KB card for a tail nobody reads; the
# panel says it is showing the top of a ranking rather than every pair, so a
# runner missing from it reads as "not where the money is" rather than as
# missing data.
PAIR_MONEY_SHOWN = 24
from hkrd.store.connect import Connection, get_conn

__all__ = ["build_card", "spark_points"]

# Routine stewards' notes are stored but never surfaced as a flag. A passed
# veterinary examination rendering like a real finding is how a badge becomes
# noise and gets ignored.
_ROUTINE = {"sampling", "vet_routine", "no_report", "jumped_fairly"}


def spark_points(series: list[float], *, width: int = 66, height: int = 18
                 ) -> tuple[str, float, float]:
    """An odds series as an SVG polyline, plus the final point.

    The design draws the shape of the money per runner in the row. With one
    price there is no shape, so it returns a flat line rather than a
    misleading spike.
    """
    if not series:
        return "", 0.0, height / 2
    lo, hi = min(series), max(series)
    span = (hi - lo) or 1.0
    step = width / max(len(series) - 1, 1)
    pts = []
    for i, v in enumerate(series):
        x = i * step
        # Shorter price = money arriving = drawn higher.
        y = height - 2 - ((hi - v) / span) * (height - 4)
        pts.append((round(x, 1), round(y, 1)))
    return (" ".join(f"{x},{y}" for x, y in pts), pts[-1][0], pts[-1][1])


def _with_live_prices(conn: Connection, date: str, race_no: int,
                      race: RaceLine) -> RaceLine:
    """The card, repriced from the latest odds capture.

    `runners.win_odds` is the STARTING price. It is written by the results
    scrape and by nothing else, so on a card that has not been run it is NULL
    for every runner — which is how this page came to show an empty price
    column, no market rank, no de-vigged percentage and no overround at
    exactly the moment it exists for: twenty minutes before the off. The
    concentration figure was right all along, because it reads
    `odds_snapshots`; nothing else on the card did.

    So the live capture fills the gaps here, once, and everything downstream —
    the price, the rank, the de-vig, the overround, the place ratio — reads
    the same number rather than each reaching for its own.

    It FILLS rather than overwrites, and win and place fill independently.
    Where a starting price exists the race is over and that price is the final
    one, later than any snapshot could be. Place has no starting price at all
    — `runners` has no such column, only the settled `place_dividend` — so a
    place price on this page always comes from a capture, which is why the
    measured place/win ratio read as absent for every race until now.

    Only this page is repriced at all: `get_race` is left alone, because the
    Form Guide, Results and every backtest are asking what a run actually
    paid, which is a different question from what it is trading at now.
    """
    live = market_q.live_prices(date, race_no, conn=conn)
    if not live:
        return race

    def priced(r):
        got = live.get(r.horse_no)
        if got is None:
            return r
        return replace(
            r,
            win_odds=r.win_odds if r.win_odds is not None else got["win_odds"],
            place_odds=(r.place_odds if r.place_odds is not None
                        else got["place_odds"]))

    return replace(race, runners=tuple(priced(r) for r in race.runners))


def _odds_series(conn: Connection, date: str, race_no: int) -> dict[int, list[float]]:
    """The shape of the money, over the race day.

    THE SAME BASELINE AS THE FIGURE BESIDE IT. This line and the percentage in
    the same cell were reading different windows: the number was fixed to start
    at midnight and the line was still drawn from the first capture ever taken,
    so every runner's line opened with a near-vertical cliff and then flattened
    — the shape of a pool being opened, drawn on top of the shape of a race
    being bet on, at a scale that made the second invisible.
    """
    since = (market_q.opening_capture(conn, date, race_no)
             or market_q.day_start(date))
    rows = conn.execute(
        "SELECT horse_no, win_odds FROM odds_snapshots "
        "WHERE race_date = ? AND race_no = ? AND captured_at >= ? "
        # And never the placeholder. `win_odds IS NOT NULL` let 999.0 through,
        # so a line could open at the top of its own scale for a price HKJC
        # was using to say it had none.
        "  AND win_odds IS NOT NULL AND win_odds < ? "
        "ORDER BY horse_no, captured_at",
        (date, race_no, since, market_q.NO_PRICE)).fetchall()
    out: dict[int, list[float]] = {}
    for r in rows:
        out.setdefault(r["horse_no"], []).append(r["win_odds"])
    return out


def build_card(date: str, race_no: int, *,
               conn: Connection | None = None) -> dict[str, Any]:
    """One race, assembled for the card."""
    own = conn is None
    conn = conn or get_conn()
    try:
        race = get_race(date, race_no, conn=conn)
        if not race.runners:
            return {"race_date": date, "race_no": race_no, "runners": []}
        # Before anything reads a price off it. Every figure below — rank,
        # de-vig, overround, place ratio — has to come from one set of odds,
        # or the page disagrees with itself about what the market is doing.
        race = _with_live_prices(conn, date, race_no, race)

        conc = market_q.concentration(date, race_no, conn=conn)
        booked = {b["horse_name"]: b
                  for b in bb_q.for_race(date, race_no, conn=conn)}
        tiers = book_tier.for_meeting(date, conn=conn)
        # `split_move`, not `price_movement`: same three fields the card
        # already reads, plus the last ten minutes on their own. A horse that
        # sat all day and was let go 22% in the run-in reads as FLAT on a
        # single first-to-last figure — 2026-09-06 R9 #4 is exactly that, and
        # it is the window the whole cadence ladder exists to sample.
        moves = {m["horse_no"]: m
                 for m in movement_q.split_move(date, race_no, conn=conn)}
        # Scraped since the first build and never read back until now.
        vet = vet_q.for_race(date, race_no, conn=conn)

        # The fundamental model's chances, scored before any price (query/gbm).
        model = gbm_q.scores(date, race_no, conn=conn)
        # And halfway between them and the price, for the hours before the late
        # money, when neither is the better forecast (query/halfway).
        halfway = halfway_q.for_race(date, race_no, scores=model, conn=conn)
        half_of = halfway.pop("runners")

        # Market rank by price, so model-versus-market disagreement is explicit
        # rather than something the reader has to work out.
        priced = sorted((r for r in race.runners if r.win_odds),
                        key=lambda r: r.win_odds)
        market_rank = {r.horse_no: i + 1 for i, r in enumerate(priced)}

        series = _odds_series(conn, date, race_no)

        # De-vigged win probability, shown as a percentage beside the price.
        # The market's own estimate, not a model's.
        priced_odds = [r.win_odds for r in race.runners if r.win_odds]
        win_pct: dict[int, float] = {}
        overround = None
        if priced_odds:
            probs = devig(priced_odds)
            for r, p in zip((x for x in race.runners if x.win_odds), probs):
                win_pct[r.horse_no] = round(100 * float(p), 1)
            # Over 100% is the bookmaker's margin. A NEGATIVE value means the
            # field is not fully priced -- scratchings, or a pre-market
            # capture -- which is worth seeing rather than hiding.
            overround = round(100 * (sum(1 / o for o in priced_odds) - 1), 1)

        # Veterinary findings over each runner's last six starts — the same
        # call the Form Guide makes, so the two pages cannot disagree about
        # whether a horse has been found wrong. One query for the card.
        vet_recent = vet_form(
            [r.horse_name for r in race.runners], before=date, runs=6, conn=conn)

        # What HKJC already said about the gear, and what the record adds. The
        # suffix — B1 first time, B- off — has been in every card since the
        # first scrape and no page read it; re-instatement and the barrier-trial
        # schooling step need the archive and nothing was asking it.
        gear = gear_q.for_horses(
            [r.horse_name for r in race.runners],
            {r.horse_name: r.gear for r in race.runners},
            before=date, conn=conn)

        # HOW THE HORSE RUNS, not where it happened to sit last start. The
        # STYLE column read `last_run.pace_style` — one observation, and the
        # single worst estimator of the next one: a Leader ridden quietly once
        # showed as a Midfield on the card everyone was about to bet into,
        # while the Speed Map beside it drew the same horse on the lead,
        # because `runner_projection.style` has always been the habitual one.
        # One definition now, `derive.pace.habitual_style`, read here and by
        # SARR's profile — so the card, the model and the map cannot give three
        # answers about the same horse in the same race. One query for the card.
        styles = habitual_styles([r.horse_name for r in race.runners],
                                 before=date, conn=conn)

        # HOW MUCH MONEY, not just how it is divided. The column on this card
        # has been labelled MOVE · MONEY since the first build and the money
        # half of it was a sparkline of the PRICE — a ratio, which says nothing
        # about scale. A tenth of a $9,000 pool and a tenth of a $430,000 pool
        # are the same number describing amounts fifty times apart.
        #
        # The pair pools are here because they are where this book actually
        # bets and because they are the bigger market: 2026-09-09 HV race 1 held
        # $251,403 in quinella place and $202,395 in quinella against $174,539
        # in win. A win-only reading of "where the money is" misses more than
        # half of it.
        cash = money_q.runner_money(date, race_no, conn=conn)
        by_no = {r["horse_no"]: r for r in cash["runners"]}
        pairs = money_q.pair_money(date, race_no, top=PAIR_MONEY_SHOWN,
                                   conn=conn)
        # WHO THE NEW MONEY CAME FOR. A price move says the ratio changed and
        # cannot say why: a runner shortens when money arrives on it and also
        # when money arrives on everything else. Measured on 2026-09-09 HV race
        # 1 between 15:01 and 17:29, $135,507 came into the win pool and runner
        # 5 took the largest single share of it — $16,689 — while its price
        # DRIFTED, because the rest of the field took more. That distinction is
        # invisible in the odds.
        flow = {r["horse_no"]: r for r in
                money_q.money_arrived(date, race_no, conn=conn)["runners"]}

        # How much history each horse brings. Model Analysis asks the same
        # question of the same field, so the count and the rule it counts to
        # are `query/rating`'s, not this page's.
        prior_runs = rating_q.prior_run_counts(
            conn, [r.horse_name for r in race.runners], before=date)
        # A card nobody scored is a fault the strip above this table can act
        # on, and it outranks every per-runner reason below it.
        scored_card = rating_q.race_was_scored(conn, date, race_no)
        # Where each import came from, for its first few starts only: after
        # that its own form says more (query/background).
        backgrounds = background_q.for_horses(
            [r.horse_name for r in race.runners
             if prior_runs.get(r.horse_name, 0) < background_q.EARLY_STARTS],
            conn=conn)
        # What the profile says of the trip, at any start, wherever today's
        # trip bears on it: 1600 m and over, or further than it has been.
        trip_verdicts = background_q.distance_verdicts(
            [r.horse_name for r in race.runners], distance=race.distance,
            before=date, conn=conn)

        # Three runs back, not one: the figure column reads LAST 3 -- the last
        # three figures weighted to the newest and ranked in this field -- which
        # picked the next winner better than the last run alone (69% against
        # 67%, query/formguide.RECENT_WEIGHTS). Still one query per runner; the
        # rank needs the whole field, so the runs are gathered before the rows.
        priors = {r.horse_name: tuple(get_horse_form(r.horse_name, limit=3,
                                                     before=date, conn=conn))
                  for r in race.runners}
        recent = recent_form(priors)

        runners: list[dict[str, Any]] = []
        for r in race.runners:
            prior = priors[r.horse_name]
            last = prior[0] if prior else None
            m_rank = market_rank.get(r.horse_no)
            pts, dot_x, dot_y = spark_points(series.get(r.horse_no, []))
            # A trainer change since the horse's last run is a real signal, and
            # the comparison that matters is today against ONE run back.
            trainer_changed = bool(
                last and last.trainer and r.trainer and last.trainer != r.trainer)
            row = r.to_dict()
            book = booked.get(r.horse_name)
            row.update({
                # The band above the card lists these; the row carries the flag
                # so the marker and the band cannot disagree.
                "blackbook": {
                    "id": book["id"], "status": book["status"],
                    "confidence": book["confidence"],
                    # Who booked it — a system entry is drawn in its own
                    # colour until the owner adopts it (`jobs/auto_book`).
                    "origin": book["origin"],
                    "adopted_date": book["adopted_date"],
                    # Picked by both books (`blackbook_band._mark_both`).
                    "both": book["both"],
                    "added_date": book["added_date"],
                    "reasoning": book["reasoning"],
                    # A closed thesis is still worth knowing about when the
                    # horse turns up — it is just not a live one. The row
                    # carries both so the page can say "you followed this and
                    # gave up on it in June" without lighting it up as though
                    # you still were.
                    "closed_date": book["closed_date"],
                    "closed_reason": book["closed_reason"],
                    "on_conditions": book["on_conditions"],
                    # What it has done since it was booked, as at this race
                    # (`query/book_state`): the colour of its name.
                    "state": book.get("state"),
                    "conditions_text": book["conditions_text"],
                    "live_at_race": bool(book["live_at_race"]),
                    "booked_before_race": bool(book["booked_before_race"]),
                    "tags": sorted((book["tag_csv"] or "").split(","))
                            if book["tag_csv"] else [],
                } if book else None,
                # Which of the book's horses to back (query/book_tier) -- set
                # for a noted horse outside the book too.
                "book_tier": tiers.get((race_no, r.horse_no)),
                "win_pct": win_pct.get(r.horse_no),
                "spark": pts, "spark_dot": [dot_x, dot_y],
                "spark_points_n": len(series.get(r.horse_no, [])),
                "trainer_changed": trainer_changed,
                "trainer_prev": last.trainer if trainer_changed else None,
                # The horse's settled style, with the tally it was read off.
                # Never a bare badge: `n`, `counts` and the last classified run
                # travel with it, so the page can show a habit and say when the
                # most recent start disagreed with it.
                "running_style": styles.get(r.horse_name),
                "market_rank": m_rank,
                "movement": moves.get(r.horse_no),
                "gear_change": gear.get(r.horse_name),
                "money": (by_no.get(r.horse_no) or {}).get("pools"),
                "money_flow": flow.get(r.horse_no),
                "vet": vet.get(r.horse_name, []),
                "vet_form": vet_recent.get(r.horse_name, []),
                # The model's chance, its groups, flags and what it assumed;
                # and the gap to the market in points. Shown, never ranked or
                # coloured: where the model is keener, the price has been right.
                "model": (mine := model.get((race_no, r.horse_no))),
                "gap": (round(mine["model_pct"] - win_pct[r.horse_no], 1)
                        if mine and r.horse_no in win_pct else None),
                "halfway": half_of.get(r.horse_no),
                "sarr_prior": prior_runs.get(r.horse_name, 0),
                "background": backgrounds.get(r.horse_name),
                "distance_verdict": trip_verdicts.get(r.horse_name),
                "sarr_unrated": rating_q.unrated_reason(
                    r.sarr_rank, prior_runs.get(r.horse_name, 0),
                    card_scored=scored_card),
                "recent_form": recent.get(r.horse_name),
                "last_run": {
                    "race_date": last.race_date, "place": last.place,
                    "figure": last.et_figure, "figure_display": last.figure_display,
                    "pace_style": last.pace_style,
                    "days_ago": _days_between(last.race_date, date),
                    "tags": [t for t in last.tags if t not in _ROUTINE],
                    # The sentence the tags were derived from. A chip reading
                    # "bled" is the signal; the stewards' own words are what
                    # the reader wants the moment they hover it.
                    "comment": last.incident_comment or last.running_comment,
                    "lane_notes": list(last.lane_notes),
                } if last else None,
            })
            runners.append(row)

        return {
            "race_date": date, "race_no": race_no,
            "venue": race.venue, "course": race.course, "surface": race.surface,
            "going": race.going, "distance": race.distance,
            "off_time": race.off_time,
            "race_class": race.race_class, "field_size": race.field_size,
            "concentration": conc,
            "overround": overround,
            "place_ratio_range": _place_ratio_range(race.runners),
            # Who in this field has met before, most open rematch first
            # (query/h2h): the margin, the draw and the rider, never the weight.
            "head_to_head": h2h_q.pairs(conn, date, race.runners),
            # What each pool on this race holds, and the pairs the money is
            # actually on. Race-level rather than per-runner because a pool
            # size is a fact about the race.
            "pool_money": {"pools": {**cash["pools"], **pairs["pools"]},
                           "captured_at": cash["turnover_captured_at"],
                           "pairs": pairs["pairs"],
                           "pairs_priced": pairs["priced"]},
            # THE PREVIOUS RACE'S DOUBLE, once that race has been decided.
            # Betting on a double shuts when its FIRST race goes off, so from
            # that moment the grid is frozen — and the winner's row in it is a
            # complete, settled book on THIS race, formed from different money
            # and half an hour earlier than anything in this race's own pool.
            # The first leg divides out exactly, so no estimate of it is made.
            "doubles": (pools_q.doubles_after_leg(date, race_no - 1, conn=conn)
                        if race_no > 1 else None),
            "blackbook": [
                {**{k: v for k, v in b.items() if k != "tag_csv"},
                 "tags": sorted((b["tag_csv"] or "").split(","))
                         if b["tag_csv"] else []}
                for b in booked.values()],
            # Which model scored the race, the going it assumed, and the
            # notes the page reads from the model's record (query/gbm).
            "model": gbm_q.race_notes(date, race_no, conn=conn, got=model),
            # Which price the halfway check read, v2's share of it, and why
            # there is none when there is none.
            "halfway": halfway,
            "runners": runners,
        }
    finally:
        if own:
            conn.close()


def _days_between(earlier: str, later: str) -> int | None:
    from datetime import date as _date
    try:
        a = _date.fromisoformat(earlier)
        b = _date.fromisoformat(later)
    except ValueError:
        return None
    return (b - a).days


def _place_ratio_range(runners) -> str | None:
    """The spread of place-to-win ratios actually on this card.

    Place odds cannot be derived from win odds: there is no fixed
    relationship, it depends on how concentrated the market is. The common
    "a third of the win odds" rule is structurally invalid, and showing the
    real range is how that stays obvious.
    """
    ratios = [r.place_odds / r.win_odds for r in runners
              if r.place_odds and r.win_odds]
    if len(ratios) < 2:
        return None
    return f"{min(ratios):.2f}–{max(ratios):.2f}"
