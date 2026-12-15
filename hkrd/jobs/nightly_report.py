"""What one nightly run decided and did (jobs/nightly): the plan for each date and the report
that goes to the terminal, job_runs.detail and the page.

Kept apart from jobs/nightly so the run itself stays under the file-size cap; nightly imports both
back, so `nightly.Plan` and `nightly.NightlyReport` are unchanged for every caller.
"""
from __future__ import annotations

from dataclasses import dataclass, field

__all__ = ["Plan", "NightlyReport"]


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
    # Trips read again: their comments landed after them (derive_all.reread_trips).
    trips_read: list[str] = field(default_factory=list)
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
        lines += [f"  trips re-read      {t}" for t in self.trips_read]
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
        done = [*self.scraped, *self.trips_read, *self.scored_cards, *self.screened, *self.model]
        if done:
            return "; ".join(done)
        if self.pending_comments:
            return ("waiting on HKJC's comments on running for "
                    + ", ".join(self.pending_comments))
        return "nothing outstanding"
