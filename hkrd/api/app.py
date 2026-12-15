"""FastAPI application. Routers reach data through query/ and return JSON.

No SQL here, no HTML here. The Design output in web/ is served statically and
talks to these endpoints over fetch.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from hkrd.api import auth, live, routes
from hkrd.query import (blackbook as bb_q, formguide as fg_q,
                        health as health_q, market as market_q,
                        meeting as meeting_q, model,
                        race as race_q, raceday as raceday_q,
                        vet as vet_q, freshness as fresh_q,
                        pace as pace_q, speedmap as speedmap_q,
                        pools as pools_q, money as money_q,
                        movement as movement_q)

WEB = Path(__file__).resolve().parent.parent.parent / "web"

app = FastAPI(title="hkrd", version="0.1.0")

# COMPRESSION, which nothing here had. These payloads are JSON — long,
# repetitive and full of the same field names on every row — so they are the
# best case gzip has: measured on the machine, a 500-row Lookup answer is
# 421 KB and a race card is 71 KB, and both come down by roughly ten times.
#
# The machine is in Singapore and the dashboard is read in Hong Kong, often on
# a phone at a racecourse. A tenth of the bytes is the single largest thing
# that can be done about how fast the page feels, and it costs a few
# milliseconds of CPU on a request that was already spending tens on the query.
#
# 900 bytes rather than the 500-byte default: below about a kilobyte the
# header overhead and the round of CPU are not worth it, and most of what is
# under that here is a freshness strip or a poll answering 304.
app.add_middleware(GZipMiddleware, minimum_size=900)

# One shared password in front of everything. Configured at import so a deploy
# that forgot its secret fails here rather than serving the betting ledger to
# the internet — see api/auth for why this refuses to fail open.
auth.configure()
auth.install(app)

# One router per page's domain. Order is not significant between routers, but
# it is WITHIN blackbook's — see the note there.
for _module in (routes.lookup, routes.blackbook, routes.bets, routes.results,
                routes.trials, routes.jobs, routes.tips, routes.screen,
                routes.briefing, routes.background, routes.model_gbm, routes.shape,
                routes.tickets, routes.review, routes.telegram, routes.pace, routes.replay):
    app.include_router(_module.router)


@app.on_event("startup")
def _warm() -> None:
    """Bring the schema up to date, then pay numpy's import cost.

    The schema step is what makes a table added in a later release reach a
    database that predates it — otherwise the page reading it 500s, which is
    the silent-failure class this rebuild exists to remove.

    IT IS A MIGRATION, not only `CREATE ... IF NOT EXISTS`. `store/connect`
    also ALTERs and DROPs where a column had to be replaced rather than added,
    so the first boot after such a release is the moment the production file
    changes shape. Two things make that safe to do here: each step checks the
    schema before touching it, so it is idempotent; and it takes its write lock
    up front, because cron starts before this hook does and `scrape_odds` calls
    the same code every minute — two processes racing to migrate one file
    failed 12 times out of 12 before that changed.

    The warm-up is 1,008ms cold against 5.6ms warm, and on race day the first
    request is the one that matters most.
    """
    from hkrd.jobs import init_store
    from hkrd.query import banker_record

    init_store.run()
    market_q.warm()
    banker_record.warm()


@app.get("/api/health")
def health() -> JSONResponse:
    """Liveness, for the platform. Open, so it says nothing about the data.

    503 rather than a 200 with ok:false — Fly reads the status code, and a
    machine that cannot reach its own database should stop taking traffic
    rather than serve every page as an empty table. Stale data is NOT a
    failure here: killing a healthy machine because Sunday has not happened
    yet turns a quiet week into an outage. Freshness is /api/ops/status.
    """
    try:
        return JSONResponse(health_q.liveness())
    except Exception as exc:            # noqa: BLE001 — reported, not swallowed
        return JSONResponse({"ok": False, "error": f"{type(exc).__name__}: {exc}"},
                            status_code=503)


@app.get("/api/ops/status")
def ops_status() -> dict:
    """What is in the database and how old it is. Behind the password.

    The scrape runs at night with nobody watching, and a dashboard serving
    last week looks exactly like one serving today. This is where the
    difference is written down.
    """
    return health_q.status()


@app.get("/api/freshness")
def freshness() -> dict:
    """Per-source freshness, judged against what is normal FOR THAT SOURCE.

    Odds go stale in minutes and barrier trials are published weekly, so one
    shared threshold would call odds fine and trials broken, or the reverse.
    Design brief 07 §6: the system says what needs attention rather than the
    user remembering to check, which is how the pace column went missing for
    weeks in the old system.
    """
    return fresh_q.strip()


@app.get("/api/changes/{date}")
def changes(date: str, since: str | None = None) -> dict:
    """What moved across the meeting since the viewer last looked.

    `since` is per-person state and comes from the page. Without it there is
    nothing to diff, and the answer says so rather than inventing a baseline.
    """
    return market_q.changes_since(date, since)


@app.get("/api/money/{date}")
def meeting_money(date: str) -> dict:
    """Money across the card, race by race.

    Context for reading a price move, never an ordering of races by interest:
    the biggest win pool on a card is usually an odds-on favourite in a small
    field.
    """
    return money_q.meeting_money(date)


@app.get("/api/money/{date}/{race_no}")
def race_money(date: str, race_no: int) -> dict:
    """Dollars on each runner, and what every pool on the race holds.

    The prices say how the money is divided. This says how much there is, which
    is the difference between "drifted 20%" and "$210,000 left this horse".
    """
    return {"race_date": date, "race_no": race_no,
            "flow": money_q.money_flow(date, race_no),
            "turnover": money_q.pool_turnover(date, race_no)}


@app.get("/api/doubles/{date}/{leg_no}")
def doubles(date: str, leg_no: int) -> dict:
    """What the doubles pool implies about the leg's SECOND race.

    Money bet into this arrives before that race's own win pool matures, so
    early in a card it is a read on a race the win market has barely looked at.
    Compare `implied_pct` against a de-vigged win share, not `implied_odds`
    against a win price — see the docstring in query/pools.
    """
    return pools_q.doubles_conditional(date, leg_no)


@app.get("/api/meetings")
def meetings(limit: int = 50) -> list[dict]:
    return race_q.list_meetings(limit=limit)


@app.get("/api/horses")
def horses(limit: int = 400, q: str | None = None) -> dict:
    """The horse index the command palette searches."""
    return {"horses": race_q.list_horses(limit=limit, query=q)}


@app.get("/api/horse/{name}/where")
def horse_where(name: str) -> dict:
    """Where typing this horse's name should take you.

    The palette handed `?horse=NAME` to the Form Guide, which never read it, so
    every horse landed on race 1 of the newest meeting. Answering it here keeps
    the rule in one place -- the page it sends you to does not have to know it.
    """
    return race_q.latest_appearance(name)


@app.get("/api/horses/where")
def horses_where(horses: str) -> dict:
    """Destinations for the names the palette is about to draw.

    One request for the visible rows rather than one per row: the palette
    redraws on every keystroke and forty round trips a keystroke is not a
    search box. Capped, because the caller only ever shows forty.
    """
    names = [h.strip() for h in horses.split(",") if h.strip()][:40]
    return {"where": {n.upper(): race_q.latest_appearance(n) for n in names}}


@app.get("/api/meeting/{date}")
def meeting(date: str) -> dict:
    races = race_q.get_meeting(date)
    if not races:
        raise HTTPException(404, f"no meeting on {date}")
    return {"race_date": date, "races": [r.to_dict() for r in races]}


@app.get("/api/race/{date}/{race_no}")
def one_race(date: str, race_no: int) -> dict:
    r = race_q.get_race(date, race_no)
    if not r.runners:
        raise HTTPException(404, f"no race {race_no} on {date}")
    return r.to_dict()


@app.get("/api/horse/{name}")
def horse(name: str, limit: int = 6, before: str | None = None) -> dict:
    runs = race_q.get_horse_form(name, limit=limit, before=before)
    return {"horse_name": name.upper(), "runs": [r.to_dict() for r in runs]}


# ── form guide ───────────────────────────────────────────────────────────────

@app.get("/api/formguide/{date}/{race_no}")
def form_guide(date: str, race_no: int, history: int = 6) -> dict:
    """One race's card plus each runner's recent form.

    Two query calls. The version this replaces read eight sources and cost
    15.33s; this measures 32ms on the same data.
    """
    guide = fg_q.build_form_guide(date, race_no, history=history)
    if not guide.race.runners:
        raise HTTPException(404, f"no race {race_no} on {date}")
    out = guide.to_dict()
    # When each piece of gear first appeared, over the WHOLE record rather than
    # the six runs shown — otherwise a blinker first worn eight runs back reads
    # as first-time. Design note 03 §3.
    out["gear_first"] = fg_q.gear_timeline(
        [r.horse_name for r in guide.race.runners], before=date)

    # How fast away each run was, standardised inside its own race. The old
    # dashboard's ESZ column and the design's "JUMP z". Computed for every run
    # on screen in one pass rather than per row.
    keys = {(r.race_date, r.race_no) for r in guide.race.runners}
    for runs in guide.history.values():
        keys |= {(r.race_date, r.race_no) for r in runs}
    out["esz"] = {f"{d}:{n}:{h}": v
                  for (d, n, h), v in pace_q.early_speed_z(sorted(keys)).items()}

    # How fast the RACE was run, for every race on screen. A distinct fact from
    # the runner's own style: "led" in a crawl and "led" in a sprint are
    # opposite readings of the same word, and a form line carrying only the
    # style leaves no way to tell them apart. Measured only — the style-based
    # projection `race_pace` falls back to is an estimate, and an estimate
    # printed beside an actual finishing time reads as a measurement.
    out["pace"] = {f"{d}:{n}": v
                   for (d, n), v in pace_q.race_pace_bulk(sorted(keys)).items()}

    # Veterinary findings over the six runs on screen, so the row can carry the
    # flag before anything is expanded. Same call as Race Day makes, so the two
    # pages cannot report a different horse as sound.
    out["vet_form"] = race_q.vet_form(
        [r.horse_name for r in guide.race.runners], before=date, runs=history)
    return out


@app.get("/api/pace/{date}/{race_no}")
def race_pace(date: str, race_no: int) -> dict:
    """One pace value for the whole race, on the Very Slow → Very Fast scale.

    Measured from the race's own sectionals where it has been run; projected
    from the field's running styles where it has not, and flagged as such.
    """
    out = pace_q.race_pace(date, race_no)
    if not out["field_size"]:
        raise HTTPException(404, f"no race {race_no} on {date}")
    return out


@app.get("/api/speedmap/{date}")
def speed_map_meeting(date: str) -> dict:
    """The pre-race speed map for a whole card — a gate ladder per race.

    Read from `runner_projection`, which `jobs/project_card` writes. Runners
    with no gate or too little form come back with a null `settle` and a stated
    reason rather than being dropped: a horse that cannot be projected is a fact
    about the card, and a zero would read as "breaks at field average".
    """
    out = speedmap_q.meeting_speed_map(date)
    if not out["races"]:
        raise HTTPException(404, f"no projection stored for {date}")
    return out


@app.get("/api/speedmap/{date}/{race_no}")
def speed_map_race(date: str, race_no: int) -> dict:
    """One race's gate ladder."""
    out = speedmap_q.speed_map(date, race_no)
    if not out["runners"]:
        raise HTTPException(404, f"no projection for race {race_no} on {date}")
    return out


@app.get("/api/notes")
def run_notes(horses: str) -> dict:
    """Run notes for a comma-separated list of horses — one call per card."""
    return {"notes": fg_q.notes_for_horses(horses.split(","))}


@app.post("/api/notes")
def save_run_note(body: dict = Body(...)) -> dict:
    """Write a note on one run. This never creates a blackbook entry.

    Design brief 06 Part 0: most notes are records, not theses, and
    auto-promotion would fill the book with noise. Promotion is /api/blackbook.
    """
    from hkrd.jobs import write_notes

    try:
        return write_notes.save_note(
            body["horse_name"], body["race_date"], int(body["race_no"]),
            body.get("note", ""))
    except KeyError as exc:
        raise HTTPException(422, f"missing field: {exc.args[0]}") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/trial-notes")
def save_trial_note(body: dict = Body(...)) -> dict:
    """Write a note on one trial run. Never creates a blackbook entry.

    Same rule as `/api/notes`: a note is a record, an entry is a judgement, and
    auto-promotion would fill the book with noise. Promotion is /api/blackbook,
    which now takes `source_trial_no` so an entry can name the trial that
    prompted it without pretending it was a race.
    """
    from hkrd.jobs import write_notes

    try:
        return write_notes.save_trial_note(
            body["horse_name"], body["trial_date"], int(body["trial_no"]),
            body.get("note", ""), asked=body.get("asked"),
            response=body.get("response") or None)
    except KeyError as exc:
        raise HTTPException(422, f"missing field: {exc.args[0]}") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.delete("/api/trial-notes")
def remove_trial_note(horse_name: str, trial_date: str,
                      trial_no: int) -> dict:
    from hkrd.jobs import write_notes

    return {"deleted": write_notes.delete_trial_note(
        horse_name, trial_date, trial_no)}


@app.post("/api/blackbook")
def create_blackbook_entry(body: dict = Body(...)) -> dict:
    """Promote a run to a blackbook entry — the deliberate step."""
    from hkrd.jobs import write_book

    try:
        return write_book.promote_to_blackbook(
            body["horse_name"],
            reasoning=body.get("reasoning", ""),
            source_date=body.get("source_date"),
            source_race_no=(int(body["source_race_no"])
                            if body.get("source_race_no") is not None else None),
            source_trial_no=(int(body["source_trial_no"])
                             if body.get("source_trial_no") is not None else None),
            tags=body.get("tags") or [],
            # The circumstances the thesis depends on, written with the entry
            # rather than added later — the moment you know them is the moment
            # you are writing down why the horse is interesting.
            conditions=body.get("conditions") or [],
            confidence=body.get("confidence", "medium"))
    except KeyError as exc:
        raise HTTPException(422, f"missing field: {exc.args[0]}") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/race-quality/{date}/{race_no}")
def race_quality(date: str, race_no: int, top: int = 5) -> dict:
    """The top finishers of a past race and what each did next.

    Turns "won a race" into "won a race whose form held up".
    """
    return {"race_date": date, "race_no": race_no,
            "finishers": fg_q.race_quality(date, race_no, top=top)}


@app.get("/api/condition-fit/{name}")
def condition_fit(name: str, distance: int | None = None, course: str | None = None,
                  going: str | None = None, surface: str | None = None,
                  before: str | None = None) -> dict:
    """How a horse's record looks under a set of conditions.

    Context, not an edge indicator -- every cell carries its sample size and
    declares whether it is thin.
    """
    cells = fg_q.condition_fit(name, distance=distance, course=course, going=going,
                               surface=surface, before=before)
    return {"horse_name": name.upper(), "cells": [c.to_dict() for c in cells]}


@app.get("/api/vet/{name}")
def vet_history(name: str, before: str | None = None, limit: int = 20) -> dict:
    """One horse's veterinary record, newest first, unfiltered.

    Design brief 07 §2 wants recent records only ON THE CARD. Here the question
    is the horse's history, so nothing is dropped for age — the grade travels
    with each record and the page decides how loudly to draw it.
    """
    return {"horse_name": name.upper(),
            "records": vet_q.for_horse(name, before=before, limit=limit)}


@app.get("/api/head-to-head/{horse_a}/{horse_b}")
def head_to_head(horse_a: str, horse_b: str, before: str | None = None) -> dict:
    return fg_q.head_to_head(horse_a, horse_b, before=before)


# ── race day ─────────────────────────────────────────────────────────────────

@app.get("/api/raceday/{date}/blackbook")
def meeting_blackbook(date: str) -> dict:
    """The sticky band's data: booked horses across the whole meeting."""
    return meeting_q.meeting_blackbook(date)


@app.get("/api/raceday/{date}/{race_no}")
def race_card(request: Request, date: str, race_no: int) -> Response:
    """One race assembled for the card: prices, movement, models, last run.

    Conditional, because the page polls it. This is the expensive endpoint —
    36 KB and ~220ms — and on race day it is asked every fifteen seconds by a
    card that mostly has not changed. `live.conditional` answers those from two
    indexed lookups and never calls the builder. See `api/live.py`.
    """
    def build() -> dict:
        card = raceday_q.build_card(date, race_no)
        if not card["runners"]:
            raise HTTPException(404, f"no race {race_no} on {date}")
        return card

    return live.conditional(request, date=date, race_no=race_no, build=build)


@app.get("/api/raceday/{date}")
def meeting_card(date: str) -> dict:
    summary = meeting_q.meeting_summary(date)
    if not summary["races"]:
        raise HTTPException(404, f"no meeting on {date}")
    return summary


# ── backtest ─────────────────────────────────────────────────────────────────

@app.get("/api/model/backtest")
def model_backtest(split_date: str | None = None, weight: float | None = None,
                   edge: float = 0.0) -> dict:
    """Walk-forward calibration and value, recomputed rather than quoted.

    Two questions, not one: is the model calibrated, and is there anything to
    bet on. A model can be well calibrated and unprofitable, and reporting
    only the second is how a filter that got lucky becomes a rule.
    """
    from hkrd.model import backtest as bt

    body = bt.walk_forward(split_date=split_date, weight=weight, edge=edge)
    body["measured"] = bt.MEASURED
    return body


# ── market ───────────────────────────────────────────────────────────────────

@app.get("/api/market/concentration/{date}/{race_no}")
def concentration(date: str, race_no: int, at: str = "latest") -> dict:
    """Top-3 de-vigged win probability, with the age of the price it used.

    Read early this understates the band in ~60% of races, so the figure
    carries its own staleness rather than presenting as post-time.
    """
    return market_q.concentration(date, race_no, at=at)


@app.get("/api/market/movement/{date}/{race_no}")
def movement(date: str, race_no: int) -> dict:
    return {"race_date": date, "race_no": race_no,
            "runners": movement_q.price_movement(date, race_no)}


@app.get("/api/market/coverage")
def coverage() -> dict:
    """Which meetings have odds and which do not.

    A capture that silently did not run is what actually cost the odds history.
    """
    return market_q.odds_coverage()


# ── model transparency (Lab / Model Analysis) ────────────────────────────────

@app.get("/api/model/et/{date}/{race_no}")
def et_race(date: str, race_no: int) -> dict:
    out = model.et_breakdown(date, race_no)
    if not out["runners"]:
        raise HTTPException(404, f"no race {race_no} on {date}")
    return out


@app.get("/api/model/sarr/{date}/{race_no}")
def sarr_race(date: str, race_no: int) -> dict:
    """Per-runner SARR components — why each horse ranked where it did."""
    out = model.sarr_breakdown(date, race_no)
    if not out["runners"] and not out["unscored"]:
        raise HTTPException(404, f"no race {race_no} on {date}")
    return out


@app.get("/api/model/blend/{date}/{race_no}")
def blend_race(request: Request, date: str, race_no: int,
               weight: float | None = None) -> Response:
    """The blend's components side by side. `weight` is the share carried by
    the fundamental stream; omit it for the fitted value (0.00).

    Conditional for the same reason the card is: the market stream in here is
    the live price, so this answer changes exactly when a capture lands and at
    no other time.
    """
    def build() -> dict:
        out = model.blend_breakdown(date, race_no, weight=weight)
        if not out["runners"]:
            raise HTTPException(404, f"no race {race_no} on {date}")
        return out

    return live.conditional(request, date=date, race_no=race_no, build=build,
                            variant=weight)


@app.get("/api/model/et/summary")
def et_summary() -> dict:
    return model.et_reference_summary()


@app.get("/api/status")
def status() -> dict:
    return model.model_status()


# Which job answers for which source on the freshness strip. `scrape_meeting`
# fetches the card, the results, the dividends and the vet records in one pass,
# so three of the five names map onto it — the strip reports them separately
# because they can fail separately, not because they are separate fetches.
# The root is the Briefing, the front page the owner asked for. Landing on a
# directory listing, or a 404, is not a useful first impression of a dashboard.
@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse("/pages/briefing.html")


class _RevalidatingStatic(StaticFiles):
    """The dashboard's own files, always revalidated.

    Served with no Cache-Control at all, a browser applies HEURISTIC freshness
    — typically a tenth of the file's age — and simply does not ask again. A
    deploy then lands on the machine and never reaches the screen: the bet-type
    chips gained WP and QQP, shipped, and the page went on drawing five chips
    from a copy in the browser's cache. There is nothing on screen to say that
    is what happened, which makes it the worst kind of stale.

    `no-cache` does not mean "do not store" — the file stays in the cache and
    the ETag still saves the download. It means "ask first", so a deploy costs
    one 304 per asset and is always the thing being looked at.
    """

    def is_not_modified(self, response_headers, request_headers) -> bool:
        return super().is_not_modified(response_headers, request_headers)

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        response.headers.setdefault("Cache-Control", "no-cache")
        return response


if WEB.is_dir():
    app.mount("/", _RevalidatingStatic(directory=WEB, html=True), name="web")
