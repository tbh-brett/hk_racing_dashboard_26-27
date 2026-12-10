"""Train the fundamental model on every settled meeting; promote it only through the gate.

    python -m hkrd.jobs.fit_gbm [--db PATH] [--through YYYY-MM-DD] [--record]
    python -m hkrd.jobs.fit_gbm --promote VERSION      # by hand, after review

One fit a night after a meeting settles (gbm-SPEC §5). Measured over five
walk-forward seasons, retraining before every meeting beats one fit a season by
0.005 a race and ties a monthly refit -- not §14.8's 0.031, which was 46 races
(docs/gbm.md). It is kept because it costs 30 s and is never worse. In order:

1. The inputs for every settled run (`derive/features`).
2. How many trees: early stopping on the most recent season not in progress,
   trained on the seasons before it, plus a tenth (the lab's rule: 355 on
   Fly's copy of 29 Sep; the curve is flat from ~350 to ~420).
3. The fit on everything from 2020-21 to the last settled meeting.
4. The walk-forward record, rebuilt only when the recipe or the seasons it
   covers change, or it predates a table the pages read (a minute of work);
   otherwise carried from the last fit. It includes what the facts the model
   cannot see were worth against it (`model/gbm_unseen`).
5. The gate (`model/gbm_record.gate`): the new recipe fitted on races before
   the last eight meetings, against what the page showed for them -- until it
   has shown eight, the live recipe fitted the same way. The first is promoted.

Every run reports its counts, and a fit that is not promoted says why: that is
a normal night, and the page keeps the model it has.

Since gbm-1.1 the model reads barrier trials, and a fit needs them for every
season it trains on. HKJC lists only ~13 months of trial days, so an archive
that has not been backfilled (`scrape_trials --backfill 2019-05-01`) holds one
season: trained on that, the model would learn that a horse in 2021 never
trialled. The fit refuses, as an error, and the page keeps the model it has.
"""
from __future__ import annotations

import argparse
import datetime as dt
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from hkrd.derive import features
from hkrd.model import gbm, gbm_record, gbm_unseen
from hkrd.query import trial_bands
from hkrd.store import gbm as store
from hkrd.store import job_log
from hkrd.store.connect import Connection, get_conn, init_db, transaction

__all__ = ["run", "pending", "main", "FitReport", "MIN_TRIAL_DAYS"]

# A season holds ~150-163 trial days (2019-20 to 2025-26). Fewer than this
# means the archive was never backfilled that far, not a quiet season.
MIN_TRIAL_DAYS = 100


@dataclass
class FitReport:
    version: str = ""
    trained_through: str = ""
    runs: int = 0
    races: int = 0
    rounds: int = 0
    place_rounds: int = 0
    record: str = ""            # "built" | "carried from <version>"
    promoted: bool = False
    reason: str = ""
    skipped: str = ""           # a normal state (a new database), not an error
    seconds: float = 0.0
    peak_mb: float | None = None
    errors: list[str] = field(default_factory=list)

    def render(self) -> str:
        if self.errors:
            return "fit_gbm: " + "; ".join(self.errors)
        if self.skipped:
            return f"fit_gbm: {self.skipped}"
        mem = f", peak {self.peak_mb:.0f} MB" if self.peak_mb else ""
        return (f"fit_gbm {self.version}: {self.runs:,} runs in {self.races:,} races, "
                f"{self.rounds} trees (place model {self.place_rounds}), record {self.record}; "
                f"{'PROMOTED' if self.promoted else 'not promoted'} -- {self.reason} "
                f"({self.seconds:.0f}s{mem})")


def peak_mb() -> float | None:
    """This process's peak resident memory (Linux; None elsewhere)."""
    try:
        with open("/proc/self/status", encoding="ascii") as f:
            return next(int(x.split()[1]) / 1024 for x in f if x.startswith("VmHWM:"))
    except (OSError, StopIteration):
        return None


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def _same_recipe(a: dict, b: dict) -> bool:
    return all(a.get(k) == b.get(k) for k in ("recipe", "params", "lightgbm", "first_train"))


def _gate(frame: pd.DataFrame, dates: list[str], rounds: int, live: dict | None,
          shown: pd.DataFrame) -> dict:
    """The candidate recipe, fitted on races before the last eight meetings,
    against what the page showed for them -- or, until the page has shown
    eight, the live model's recipe fitted the same way."""
    if live is None:
        return {"promote": True, "reason": "the first model", "benchmark": None}
    window = dates[-gbm_record.GATE_MEETINGS:]
    rd = frame["race_date"].to_numpy()
    before = (frame["season"].to_numpy() >= gbm.FIRST_TRAIN) & (rd < window[0])
    test = np.isin(rd, window)
    part = frame.loc[test, ["race_id", "race_date", "race_no", "horse_no", "y", "won"]]
    part = part.reset_index(drop=True)
    races, y = gbm.Races(part["race_id"].to_numpy()), part["y"].to_numpy()
    p = gbm.predict(gbm.fit(frame, before, rounds=rounds), frame, test)
    q = gbm_record.align_shown(part, shown)
    # the trees count here, unlike for carrying the record (which picks its own)
    same = _same_recipe(gbm.recipe(rounds), live["params"]) and rounds == live["rounds"]
    if q is not None:
        benchmark = "what the page showed"
    elif (live["features_version"] != features.DERIVE_VERSION
          or live["params"].get("lightgbm") != gbm.recipe(0)["lightgbm"]):
        return {"promote": False, "benchmark": None,
                "reason": "the live model's inputs or library differ and the page has not "
                          "shown eight meetings yet: review, then --promote by hand"}
    else:
        benchmark = f"the live recipe ({live['version']})"
        q = p if same else gbm.predict(
            gbm.fit(frame, before, rounds=live["rounds"], params=live["params"]["params"]),
            frame, test)
    verdict = gbm_record.gate(races.nll(p, y), races.nll(q, y), p, part["won"].to_numpy(),
                              benchmark=benchmark)
    return {**verdict, "window": [window[0], window[-1]], "same_recipe": same}


def _meetings(conn, frame: pd.DataFrame, prior: list[dict]) -> list[dict]:
    """Every settled meeting the model scored, against its result (§13.4),
    oldest first. Kept in the record as well as derived from runner_gbm, so a
    meeting survives that table being rebuilt."""
    rows = {m["date"]: m for m in prior}
    for date in store.scored_dates(conn):
        results = frame.loc[frame["race_date"] == date].reset_index(drop=True)
        latest = gbm_record.align_shown(results, store.shown(conn, [date]))
        if results.empty or latest is None:
            continue
        card = gbm_record.align_shown(results, store.shown(conn, [date], stage="card"))
        rows[date] = gbm_record.meeting_row(results, latest, card)
    return [rows[d] for d in sorted(rows)]


def _carries(prior: dict | None, recipe: dict, seasons: list[int]) -> bool:
    """May the last fit's walk-forward record stand for this one? Only when
    it was built by this recipe on these inputs over these seasons, and holds
    every table the pages read -- a record from before `unseen` is rebuilt."""
    if prior is None:
        return False
    wf = prior["record"].get("walk_forward", {})
    return (_same_recipe(recipe, prior["params"])
            and prior["features_version"] == features.DERIVE_VERSION
            and "unseen" in wf
            and wf.get("test_seasons") == [f"{s}-{(s + 1) % 100:02d}" for s in seasons])


def _mark_unseen(frame: pd.DataFrame, starts: pd.DataFrame, conn: Connection) -> None:
    """A column per fact the model cannot see, on every row of `frame`, so
    the walk-forward carries them into the record. This recipe reads trials,
    so only the facts it cannot see are marked: a new stable."""
    key = ["race_date", "race_no", "horse_no"]
    reads = features.reads_trials(features.DERIVE_VERSION)
    marks = gbm_unseen.mark(starts, {} if reads else trial_bands.bands(conn=conn),
                            reads_trials=reads).set_index(key)
    got = marks.reindex(pd.MultiIndex.from_frame(frame[key]))
    for k in gbm_unseen.facts_for(reads):
        frame[k] = got[k].eq(True).to_numpy()          # a row never marked is False


def short_of_trials(conn: Connection, now: int) -> str:
    """'' when the trial archive covers every season the fit trains on (and
    the one before the first, whose trials its first starts read); otherwise
    what is missing and what to run."""
    days = store.trial_days_by_season(conn)
    short = [s for s in range(gbm.FIRST_TRAIN - 1, now) if days.get(s, 0) < MIN_TRIAL_DAYS]
    if not short:
        return ""
    held = ", ".join(f"{s}-{(s + 1) % 100:02d} {days.get(s, 0)} days" for s in short)
    return (f"the trial archive is short of the seasons the model trains on ({held}; a "
            f"season holds ~150): run `python -m hkrd.jobs.scrape_trials --backfill "
            f"{gbm.FIRST_TRAIN - 1}-05-01` first. The live model stays.")


def _seasons(dates: list[str]) -> set[int]:
    return {int(s) for s in features.season_of(pd.Series(pd.to_datetime(dates)))} if dates else set()


def pending(db: Path | None = None, *, today: str | None = None) -> bool:
    """Has a meeting settled since the live model was trained?"""
    today = today or dt.date.today().isoformat()
    conn = get_conn(db)
    try:
        init_db(conn)
        dates = store.settled_dates(conn, through=today, today=today)
        live = store.live_model(conn)
        return bool(dates) and (live is None or dates[-1] > live["trained_through"])
    finally:
        conn.close()


def run(db: Path | None = None, *, through: str | None = None, rebuild_record: bool = False,
        today: str | None = None) -> FitReport:
    t0 = time.time()
    report = FitReport()
    conn = get_conn(db)
    try:
        init_db(conn)
        today = today or dt.date.today().isoformat()
        dates = store.settled_dates(conn, through=through or today, today=today)
        held = _seasons(dates)
        now = max(held, default=0)
        if not ({now - 1, now - 2} <= held and now - 2 >= gbm.FIRST_TRAIN):
            report.skipped = ("not enough history to fit: it needs settled meetings in both "
                              f"seasons before the latest ({len(dates)} meetings held)")
            return report
        last = dates[-1]
        if features.reads_trials(features.DERIVE_VERSION):
            missing = short_of_trials(conn, now)
            if missing:
                report.errors.append(missing)
                return report
        runs = store.load_runs(conn, through=last)
        # Every start, for what the model cannot see (a trainer against the
        # last start's); a scratched runner never ran for anyone.
        starts = runs.loc[~runs["place_code"].fillna("").str.startswith("W"),
                          ["race_date", "race_no", "horse_no", "horse_name", "trainer"]]
        frame = features.build(runs, trials=store.load_trials(conn, through=last))
        del runs
        frame = frame[~frame["is_card"]].reset_index(drop=True)
        season = frame["season"].to_numpy()
        inner = (season >= gbm.FIRST_TRAIN) & (season <= now - 2)
        rounds = gbm.choose_rounds(frame, inner, season == now - 1)
        train = season >= gbm.FIRST_TRAIN
        booster = gbm.fit(frame, train, rounds=rounds)
        # the place model, chosen and fitted the same way (gbm-1.2)
        place_rounds = gbm.choose_place_rounds(frame, inner, season == now - 1)
        place_booster = gbm.fit_place(frame, train, rounds=place_rounds)
        report.place_rounds = place_rounds
        report.runs = int(train.sum())
        report.races = int(frame.loc[train, "race_id"].nunique())
        report.rounds, report.trained_through = rounds, last
        report.version = f"{gbm.RECIPE}+{last}"
        recipe = gbm.recipe(rounds, place_rounds)

        live = store.live_model(conn)
        prior = live or store.model_row(conn)
        seasons = list(range(2021, now))
        if not rebuild_record and _carries(prior, recipe, seasons):
            wf = prior["record"]["walk_forward"]
            report.record = f"carried from {prior['version']}"
        else:
            _mark_unseen(frame, starts, conn)
            wf = gbm_record.record(gbm_record.walk_forward(frame, seasons))
            report.record = "built"
        window = dates[-gbm_record.GATE_MEETINGS:]
        verdict = _gate(frame, dates, rounds, live, store.shown(conn, window))
        meetings = _meetings(conn, frame, (prior or {}).get("record", {}).get("meetings", []))
        report.promoted, report.reason = bool(verdict["promote"]), verdict["reason"]
        at = _now()
        with transaction(conn):
            store.save_model(conn, {
                "version": report.version, "kind": gbm.KIND, "trained_through": last,
                "features_version": features.DERIVE_VERSION, "params": recipe,
                "rounds": rounds, "model_text": booster.model_to_string(),
                "place_model_text": place_booster.model_to_string(),
                "record": {"walk_forward": wf, "gate": verdict, "meetings": meetings},
                "created_at": at})
            if report.promoted:
                store.promote(conn, report.version, at=at)
    finally:
        conn.close()
    report.seconds, report.peak_mb = time.time() - t0, peak_mb()
    return report


def promote_by_hand(version: str, db: Path | None = None) -> str:
    conn = get_conn(db)
    try:
        init_db(conn)
        if store.model_row(conn, version) is None:
            return f"no fit {version}"
        with transaction(conn):
            store.promote(conn, version, at=_now())
        return f"{version} promoted by hand"
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, default=None)
    ap.add_argument("--through", help="train on meetings up to this date (YYYY-MM-DD)")
    ap.add_argument("--record", action="store_true", help="rebuild the walk-forward record")
    ap.add_argument("--promote", metavar="VERSION", help="make a stored fit live, by hand")
    a = ap.parse_args(argv)
    if a.promote:
        print(promote_by_hand(a.promote, a.db))
        return 0
    with job_log.running("fit_gbm", a.db) as outcome:
        report = run(a.db, through=a.through, rebuild_record=a.record)
        outcome["ok"] = not report.errors
        outcome["detail"] = report.render()
    print(report.render())
    return 1 if report.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
