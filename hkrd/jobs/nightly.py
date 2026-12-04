"""The one job cron runs. Scrape whatever is outstanding, then derive.

    python -m hkrd.jobs.nightly                      # the default window
    python -m hkrd.jobs.nightly --back 7 --ahead 3
    python -m hkrd.jobs.nightly --dry-run            # decide, fetch nothing

WHY A WINDOW AND NOT A FIXTURE LIST. Hong Kong races roughly twice a week, but
the calendar moves for typhoons, public holidays and international meetings, so
a hardcoded "Wednesday and Sunday" would be wrong several times a season and
wrong silently. Keeping a fixture table in sync is the same problem one layer
down. Instead this walks a few days either side of today and asks HKJC, which
is the only source that always knows.

WHY IT SKIPS SETTLED MEETINGS. A meeting with results and dividends for every
race will never change again, so re-fetching it is 11 requests of pure noise
against a public site run for punters. Nothing outstanding means a night that
makes two requests and stops.

WHY IT WRITES A ROW BEFORE IT STARTS. See store/job_log — a scrape that fails
at 23:15 on a Wednesday leaves a dashboard that looks exactly like a working
one, and the only difference is a date nobody checks. The health endpoint reads
what this writes.
"""
from __future__ import annotations

import argparse
import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

from hkrd.ingest import corunning, racecard
from hkrd.ingest._client import FetchError, NotFound
from hkrd.ingest.standards import StandardsError
from hkrd.jobs import derive_all, fit_gbm, record_screen, score_gbm, scrape_corunning, scrape_standards, scrape_meeting as scrape_job
from hkrd.store import job_log
from hkrd.store.connect import db_path, get_conn, init_db

__all__ = ["Plan", "plan_window", "probe", "run"]

VENUES = ("ST", "HV")

# Far enough back to catch a meeting whose results were late or whose scrape
# failed on the night. FOUR days forward, not one: HKJC posts a card two to
# three days early, and one day left 6 Dec's unfetched from Thursday to
# Saturday. A later date costs a probe a venue until its card is stored, then
# waits for the day before (`_decide`), so tomorrow's cadence is unchanged.
DEFAULT_BACK = 4
DEFAULT_AHEAD = 4

# HOW LONG TO KEEP ASKING FOR THE COMMENTS ON RUNNING, which is not the window
# above and must not be. Results, dividends and sectionals land within hours;
# the comments are written up DAYS later. Measured on 2026-09-21 against HKJC's
# own page: 6, 9 and 13 September were published by then and 16 September,
# five days old, was not -- so the lag is past five days and inside eight.
#
# The four-day window was shorter than the lag, so every meeting fell out of it
# before HKJC had written a word, and September's four meetings never got their
# comments at all: 446 runners, no running comment, no lane notes, and no tag
# from either on any page.
#
# Twenty-one days is the measured lag with room to spare. It is cheap to be
# generous: a meeting still waiting costs ONE request a run -- race 1 answers
# for the card, see `scrape_corunning.published` -- and a meeting HKJC never
# writes up falls out of range on its own.
COMMENTS_BACK = 21


@dataclass
class Plan:
    """One date's decision, and why. The reason is printed — a night that does
    nothing has to say what it looked at."""

    date: str
    venue: str | None          # known from the database, else None (probe both)
    reason: str                # settled | results outstanding | unknown
    act: bool
    # Everything landed except HKJC's comments on running. Asked for on their
    # own -- one request to see whether they exist yet -- rather than by
    # re-scraping a settled meeting five times a day for three weeks.
    comments_only: bool = False


@dataclass
class NightlyReport:
    plans: list[Plan] = field(default_factory=list)
    scraped: list[str] = field(default_factory=list)
    derived: str = ""
    # Cards scored for SARR this run. Its own line because it is the step that
    # did not exist: the dateless derive below only reaches races with results,
    # so an upcoming card was fetched here five times a day and ranked by
    # nobody. A run that scored one says so.
    scored_cards: list[str] = field(default_factory=list)
    # Settled meetings whose Screen order was recorded for the sources'
    # record (jobs/record_screen). Once per meeting, after its results.
    screened: list[str] = field(default_factory=list)
    # The fundamental model: a refit once a meeting has settled, and the cards
    # it scored (jobs/fit_gbm, jobs/score_gbm). Said every time it acts.
    model: list[str] = field(default_factory=list)
    # Meetings whose comments on running HKJC has not written yet. Not an
    # error and not a warning -- it is the normal state of a meeting for its
    # first week -- but said, so a quiet night explains itself.
    pending_comments: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def render(self) -> str:
        lines = ["  window"]
        for p in self.plans:
            mark = "→" if p.act else " "
            venue = p.venue or "??"
            lines.append(f"    {mark} {p.date}  {venue:<2}  {p.reason}")
        lines.append(f"  scraped            {len(self.scraped):>6}")
        for s in self.scraped:
            lines.append(f"    {s}")
        if self.derived:
            lines.append("  derived")
            lines += [f"  {line}" for line in self.derived.splitlines()]
        lines.append(f"  cards scored       {len(self.scored_cards):>6}")
        for c in self.scored_cards:
            lines.append(f"    {c}")
        for s in self.screened:
            lines.append(f"  screen recorded    {s}")
        lines += [f"  model              {m}" for m in self.model]
        if self.pending_comments:
            lines.append(f"  comments pending   {len(self.pending_comments):>6}"
                         "   (HKJC writes these up days after the meeting)")
            lines += [f"    {d}" for d in self.pending_comments]
        if self.warnings:
            lines.append(f"  not available      {len(self.warnings):>6}")
            lines += [f"    {w}" for w in self.warnings[:8]]
        if self.errors:
            lines.append(f"  ERRORS             {len(self.errors):>6}")
            lines += [f"    {e}" for e in self.errors[:10]]
        return "\n".join(lines)

    def one_line(self) -> str:
        """What goes in job_runs.detail and, from there, onto the page."""
        if self.errors:
            return f"{len(self.errors)} error(s): {self.errors[0][:160]}"
        if self.scraped or self.scored_cards or self.screened or self.model:
            return "; ".join([*self.scraped, *self.scored_cards,
                              *self.screened, *self.model])
        if self.pending_comments:
            return ("waiting on HKJC's comments on running for "
                    + ", ".join(self.pending_comments))
        return "nothing outstanding"


def plan_window(db: Path | None = None, *, today: dt.date | None = None,
                back: int = DEFAULT_BACK, ahead: int = DEFAULT_AHEAD,
                comments_back: int = COMMENTS_BACK) -> list[Plan]:
    """Decide what to touch, using only the database. Makes no requests."""
    today = today or dt.date.today()
    conn = get_conn(db if db is not None else db_path())
    try:
        init_db(conn)
        plans = []
        # Past the main window, only one question is still worth asking: have
        # the comments on running been written yet. A meeting that is missing
        # anything ELSE this late is a repair job, not a nightly one, and is
        # left to `jobs/repair` as before.
        for offset in range(-comments_back, -back):
            date = (today + dt.timedelta(days=offset)).isoformat()
            plan = _decide(conn, date, future=False, void_ok=True)
            if plan.comments_only:
                plans.append(plan)
        for offset in range(-back, ahead + 1):
            date = (today + dt.timedelta(days=offset)).isoformat()
            plans.append(_decide(conn, date, future=offset > 0,
                                 far=offset > 1, void_ok=offset <= -2))
        return plans
    finally:
        conn.close()


def _decide(conn, date: str, *, future: bool, far: bool = False,
            void_ok: bool = False) -> Plan:
    # WHAT "SETTLED" HAS TO MEAN. Results and dividends are published within
    # the hour; the comments on running and the sectional times are not. A
    # meeting called settled is never looked at again, so testing only the two
    # fast sources meant the two slow ones never arrived: 2026-09-06 was marked
    # settled with all 119 of its comments still reading "No Comments on
    # Running information for this horse.", and therefore with no tags on any
    # runner and nothing on the strip to say why.
    #
    # The window is four days, so a source HKJC never publishes is retried a
    # handful of times and then falls out of range on its own. There is no
    # runaway here to guard against.
    row = conn.execute(
        "SELECT r.venue AS venue, count(*) AS races, "
        "       sum(CASE WHEN r.finished  THEN 1 ELSE 0 END) AS finished, "
        "       sum(CASE WHEN r.paid      THEN 1 ELSE 0 END) AS paid, "
        "       sum(CASE WHEN r.timed     THEN 1 ELSE 0 END) AS timed, "
        "       sum(CASE WHEN r.commented THEN 1 ELSE 0 END) AS commented, "
        "       sum(CASE WHEN r.finished OR r.paid THEN 0 ELSE 1 END) AS unrun "
        "FROM ("
        "  SELECT ra.race_date, ra.race_no, ra.venue,"
        "         EXISTS (SELECT 1 FROM runners ru WHERE ru.race_date = ra.race_date"
        "                  AND ru.race_no = ra.race_no AND ru.place IS NOT NULL)"
        "           AS finished,"
        "         EXISTS (SELECT 1 FROM dividends d WHERE d.race_date = ra.race_date"
        "                  AND d.race_no = ra.race_no) AS paid,"
        "         EXISTS (SELECT 1 FROM runners rs WHERE rs.race_date = ra.race_date"
        "                  AND rs.race_no = ra.race_no"
        "                  AND rs.section_times IS NOT NULL AND rs.section_times != '')"
        "           AS timed,"
        # A race is commented when HKJC's COMMENTS ON RUNNING for it are in.
        #
        # The source matters, and it was missing. The stewards' incident report
        # is scraped off the results page and lands the same night, so once it
        # was being stored, "any comment for this race" was true within the
        # hour of every race -- every meeting read as commented, and settled,
        # before HKJC had written a word of the running comments. They were
        # never asked for again.
        #
        # The placeholder is stored on purpose (`coerce.NO_COMMENT_PREFIX`)
        # and means the opposite of a comment, so it does not count.
        "         EXISTS (SELECT 1 FROM runner_comments rc"
        "                  WHERE rc.race_date = ra.race_date"
        "                    AND rc.race_no = ra.race_no"
        "                    AND rc.source = 'corunning'"
        "                    AND rc.comment_text IS NOT NULL"
        "                    AND rc.comment_text NOT LIKE 'No Comments on Running%')"
        "           AS commented"
        "  FROM races ra WHERE ra.race_date = ?"
        ") r", (date,)).fetchone()

    races = row["races"] or 0
    venue = row["venue"]
    if not races:
        # The database has never seen this date. It is either not a race day or
        # a meeting nobody has fetched yet, and only HKJC can say which.
        return Plan(date, None, "not in the database yet", act=True)
    if future:
        # Stored days ahead: re-read from the day before, as it always was.
        return Plan(date, venue, f"{races} races carded", act=not far)
    if void_ok and row["finished"]:
        # Two days on, a race with neither result nor dividend was declared
        # void. Counted, it kept 14 Nov 2026 unsettled for good, and so its
        # comments on running were never asked for and it had no tags.
        races -= row["unrun"] or 0
    complete = all(row[k] == races
                   for k in ("finished", "paid", "timed", "commented"))
    if complete:
        return Plan(date, venue, f"settled, {races} races", act=False)
    if all(row[k] == races for k in ("finished", "paid", "timed")):
        # Only the comments are missing, and they are late by design. Ask for
        # them alone; re-scraping the results to get them would be ten
        # requests to re-read a page that has not changed since race night.
        waiting = races - (row["commented"] or 0)
        return Plan(date, venue,
                    f"{waiting} races without comments on running",
                    act=True, comments_only=True)
    missing = []
    for key, label in (("finished", "without results"),
                       ("paid", "without dividends"),
                       ("timed", "without sectionals"),
                       ("commented", "without comments")):
        if row[key] != races:
            missing.append(f"{races - (row[key] or 0)} {label}")
    return Plan(date, venue, ", ".join(missing), act=True)


def probe(date: str, venue: str, *, session=None) -> tuple[str, str]:
    """One request: is there a meeting here?

    Returns (verdict, detail) where verdict is `card`, `none` or `unparsed`.

    A full scrape walks up to eleven races before it concludes a date is not a
    race day, and five nights a week no date in the window is. One request for
    race 1 answers the same question, so a quiet night costs two requests
    instead of a hundred and seventy.

    `unparsed` is kept separate from `none` on purpose. Measured since: for a
    date with no meeting HKJC answers 200 with an error panel rather than a
    404, and `racecard.fetch_race` recognises that panel and raises NotFound —
    so a quiet night arrives here as `none`. A page that is neither a card nor
    that panel is a third thing, and a window where EVERY probe came back
    unparsed is the shape a layout change makes: that gets said out loud
    rather than passing as five quiet nights.
    """
    try:
        got = racecard.fetch_race(date, venue, 1, session=session)
    except NotFound:
        return "none", "no card published"
    except racecard.RacecardError as exc:
        return "unparsed", str(exc)
    except FetchError as exc:
        # Transport. Not an answer about the meeting at all.
        return "unparsed", str(exc)
    runners = got.get("runners") or []
    if not runners:
        return "none", "card table present but empty"
    return "card", f"{len(runners)} declared"


def run(db: Path | None = None, *, today: dt.date | None = None,
        back: int = DEFAULT_BACK, ahead: int = DEFAULT_AHEAD,
        comments_back: int = COMMENTS_BACK,
        dry_run: bool = False, derive: bool = True,
        session=None) -> NightlyReport:
    """Scrape everything the window says is outstanding, then re-derive."""
    today = today or dt.date.today()
    report = NightlyReport(plans=plan_window(db, today=today, back=back,
                                             ahead=ahead,
                                             comments_back=comments_back))
    if dry_run:
        return report

    touched = False
    landed: list[str] = []         # dates whose results landed this run
    commented = False              # comments on running landed this run
    cards: list[str] = []          # dates whose card landed this run
    probes = unparsed = 0
    for plan in report.plans:
        if not plan.act:
            continue
        if plan.comments_only:
            commented |= _comments(report, plan.date, db=db, session=session)
            continue
        past = dt.date.fromisoformat(plan.date) <= today

        if plan.venue:
            # The database already knows this meeting and its venue. No probe.
            results, card = _scrape(report, plan.date, plan.venue, past=past,
                                    db=db, session=session, expected=True)
            touched |= results
            if results:
                landed.append(plan.date)
            if results or card:
                cards.append(plan.date)
            continue

        for venue in VENUES:
            probes += 1
            verdict, detail = probe(plan.date, venue, session=session)
            if verdict == "unparsed":
                unparsed += 1
                report.warnings.append(f"{plan.date} {venue}: {detail}")
                continue
            if verdict == "none":
                continue
            results, card = _scrape(report, plan.date, venue, past=past, db=db,
                                    session=session, expected=False)
            touched |= results
            if results:
                landed.append(plan.date)
            if results or card:
                cards.append(plan.date)
            break        # one meeting per date; the other venue is not racing

    if probes and probes == unparsed:
        # Every question asked came back as a page that would not parse. That
        # is what a layout change looks like from here, and it is also what a
        # week of no racing looks like — so it is a warning naming both, not a
        # silent nothing.
        report.errors.append(
            f"all {probes} probes returned a page that would not parse. Either "
            "HKJC changed the race card layout or the site is unreachable — "
            "check one date by hand before trusting an empty window.")

    # HKJC's standard times, which race pace is read against. One request a
    # week at most (`scrape_standards.refresh`); a failure is said, and the
    # pace step reads against the copy already stored.
    try:
        got = scrape_standards.refresh(db, session=session)
        if got:
            report.scraped.append(got.render().strip())
    except (FetchError, StandardsError) as exc:
        report.warnings.append(f"standard times — {exc}")

    if derive and touched:
        # Only when something landed, and only what that landing can move:
        # see `derive_all.run_landed`. The whole-archive rebuild this replaced
        # spent 87s of its ~100s rescoring SARR ratings that are walk-forward
        # and so could not have changed.
        out = derive_all.run_landed(db, dates=landed)
        report.derived = out.render()
        report.errors.extend(out.errors)
    elif derive and commented:
        # New comments change the tags and nothing else. The tags are what
        # every page reads -- Form Guide, Results, Race Day, Lookup, the
        # Blackbook -- so this is what makes the comments visible anywhere.
        out = derive_all.run(db, only=("tags",))
        report.derived = out.render()
        report.errors.extend(out.errors)

    if derive:
        # After the full derive, so a card is ranked against any results that
        # landed earlier in this same run.
        _score_cards(report, cards, db=db)
        _model(report, db=db, today=today.isoformat())
        _record_screen(report, db=db)
    return report


def _model(report: NightlyReport, *, db: Path | None, today: str) -> None:
    """The fundamental model. Refit once a meeting has settled since the live
    model was trained (jobs/fit_gbm, behind its gate; a fit it holds back is a
    normal night), then score every card still to run (jobs/score_gbm: a card
    whose declared facts have not changed costs one query)."""
    try:
        if fit_gbm.pending(db, today=today):
            fit = fit_gbm.run(db, today=today)
            # a database too young to fit is "not available", like a source
            (report.warnings if fit.skipped else report.model).append(fit.render())
            report.errors.extend(f"model fit: {e}" for e in fit.errors)
        got = score_gbm.score_pending(db, today=today)
    except Exception as exc:                       # noqa: BLE001 - recorded
        report.errors.append(f"model: {type(exc).__name__}: {exc}")
        return
    report.model += got.scored
    report.warnings += got.notes
    report.errors.extend(f"model score: {e}" for e in got.errors)


def _record_screen(report: NightlyReport, *, db: Path | None) -> None:
    """What the Screen said about each settled meeting it was not fitted on,
    kept for the sources' record. Asked of the database rather than of this
    run's landings, so results stored by hand are recorded too; a night with
    nothing outstanding costs one query."""
    try:
        got = record_screen.record(record_screen.pending(db=db), db=db)
    except Exception as exc:                       # noqa: BLE001 - recorded
        report.errors.append(f"screen record: {type(exc).__name__}: {exc}")
        return
    report.screened += [f"{d}: {n} runners" for d, n in got.recorded.items()]


def _comments(report: NightlyReport, date: str, *, db: Path | None,
              session) -> bool:
    """Ask for one meeting's comments on running. True if any landed.

    One request first: race 1 answers for the card, because HKJC writes a
    meeting up all at once (`scrape_corunning.published`). While it is still
    the placeholder that is the whole cost of the night for this meeting.
    """
    try:
        first = corunning.fetch(date, 1, session=session)
    except (FetchError, corunning.CoRunningError) as exc:
        # Transport or layout. Worth seeing, not worth failing the night over:
        # the comments are retried every run for three weeks.
        report.warnings.append(f"{date}: comments on running — {exc}")
        return False
    if not scrape_corunning.published(first):
        report.pending_comments.append(date)
        return False

    races = _race_count(db, date)
    got = scrape_corunning.scrape(date, db=db, max_races=races or 11,
                                  session=session)
    report.errors.extend(f"{date} comments on running: {e}" for e in got.errors)
    if got.comments:
        report.scraped.append(
            f"{date}: comments on running, {got.comments} runners, "
            f"{got.lane_tags} lane notes")
    if got.pending:
        report.pending_comments.append(f"{date} ({got.pending} races)")
    return got.comments > 0


def _race_count(db: Path | None, date: str) -> int:
    conn = get_conn(db if db is not None else db_path())
    try:
        return conn.execute("SELECT count(*) FROM races WHERE race_date = ?",
                            (date,)).fetchone()[0]
    finally:
        conn.close()


def _unrun(db: Path | None, date: str) -> bool:
    """Does this date have a race nobody has run yet?

    A race with NO placing on any runner, not a runner with no placing: every
    settled meeting carries scratched horses with a NULL there, and testing for
    those would rescore every recent meeting every night.

    `place`, not `finish_time`, because `_decide` above already defines a race
    as finished that way and one module must not hold two definitions of the
    same fact -- a card this called unrun and that called finished would be
    scraped as settled and scored as upcoming. On real data the two agree.
    """
    conn = get_conn(db if db is not None else db_path())
    try:
        return bool(conn.execute(
            "SELECT 1 FROM races ra WHERE ra.race_date = ? AND NOT EXISTS ("
            "  SELECT 1 FROM runners r WHERE r.race_date = ra.race_date"
            "     AND r.race_no = ra.race_no AND r.place IS NOT NULL) "
            "LIMIT 1", (date,)).fetchone())
    finally:
        conn.close()


def _score_cards(report: NightlyReport, dates: list[str], *,
                 db: Path | None) -> None:
    """SARR for every card this run fetched that still has races to run.

    THE DATELESS DERIVE ABOVE NEVER REACHES AN UPCOMING CARD. It rebuilds the
    races that have finishing times, which an unrun card has none of, so a card
    fetched here was ranked only if someone pressed Card in the header -- the
    one path that passed a date. 2026-09-13 had ranks on race day because the
    card was scored by hand three days earlier; left to this job it would have
    had none.

    RESCORED EVERY TIME THE CARD LANDS, not once. This job refetches a card
    through to race day, which is how scratchings and replacements arrive, and
    a card scored once is a card whose replacement runner shows a blank that
    looks exactly like a debutant's. The rebuild is walk-forward -- a profile
    reads only runs before the race -- so scoring it again is the same numbers
    for the same field, and new numbers only where the field or the history
    changed.

    One date at a time and each failure recorded against its date, so a card
    that will not score does not take the others down with it.
    """
    for date in dict.fromkeys(dates):          # de-duplicated, order kept
        if not _unrun(db, date):
            continue
        try:
            out = derive_all.run(db, date=date, only=("sarr",))
        except Exception as exc:                   # noqa: BLE001 - recorded
            report.errors.append(f"{date} SARR: {type(exc).__name__}: {exc}")
            continue
        report.errors.extend(f"{date} SARR: {e}" for e in out.errors)
        n = out.written.get("runner_sarr", 0)
        report.scored_cards.append(f"{date}: SARR {n} runners")


def _scrape(report: NightlyReport, date: str, venue: str, *, past: bool,
            db: Path | None, session, expected: bool) -> tuple[bool, bool]:
    """Fetch one meeting into the database and fold the counts into `report`.

    Returns (results landed, card landed). Results decide whether the full
    derive runs; a card decides whether that date is scored for SARR."""
    # A meeting in the future has no results yet; asking for them is not a
    # failure, so post_race is decided by the calendar and not by what comes
    # back.
    got = scrape_job.scrape_meeting(date, venue, post_race=past, db=db,
                                    session=session)
    if got.races:
        report.scraped.append(
            f"{date} {venue}: {got.races} races, {got.runners} runners, "
            f"{got.dividends} dividends")
        report.warnings.extend(f"{date} {venue}: {w}" for w in got.warnings)
        report.errors.extend(f"{date} {venue}: {e}" for e in got.errors)
        return True, bool(got.declared)
    if got.declared:
        # A DECLARED FIELD IS A RESULT. Before a meeting is run the scrape
        # stores the card and nothing else, so `races` is zero -- and this used
        # to fall through to the error below. Every refresh of an upcoming card
        # was logged as "the database has this meeting but the scrape returned
        # no races": seven in a row from 2026-09-11 to race morning on 09-13,
        # each one a successful fetch that picked up the scratchings.
        report.scraped.append(f"{date} {venue}: card, {got.declared} declared")
        report.warnings.extend(f"{date} {venue}: {w}" for w in got.warnings)
        report.errors.extend(f"{date} {venue}: {e}" for e in got.errors)
        return False, True
    if expected:
        # The database said there was a meeting here. Coming back with nothing
        # is a failure, not a quiet night.
        report.errors.append(
            f"{date} {venue}: the database has this meeting but the scrape "
            "returned no races — " +
            (got.errors[0] if got.errors else "no error given"))
    return False, False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=None)
    ap.add_argument("--back", type=int, default=DEFAULT_BACK)
    ap.add_argument("--ahead", type=int, default=DEFAULT_AHEAD)
    ap.add_argument("--comments-back", type=int, default=COMMENTS_BACK,
                    help="days back to keep asking for comments on running")
    ap.add_argument("--dry-run", action="store_true",
                    help="print the plan and make no requests")
    ap.add_argument("--no-derive", action="store_true")
    a = ap.parse_args(argv)

    if a.dry_run:
        report = run(a.db, back=a.back, ahead=a.ahead,
                     comments_back=a.comments_back, dry_run=True)
        print(report.render())
        return 0

    with job_log.running("nightly", a.db) as outcome:
        report = run(a.db, back=a.back, ahead=a.ahead,
                     comments_back=a.comments_back, derive=not a.no_derive)
        outcome["ok"] = report.ok
        outcome["detail"] = report.one_line()
    print(report.render())
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
