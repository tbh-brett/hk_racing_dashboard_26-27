"""Blackbook routes — the hypothesis tracker.

The route order matters: `/api/blackbook/tags`, `/summary`, `/backed-vs-missed`
and `/declared/{date}` are declared BEFORE `/{entry_id}`, or the path parameter
swallows them and `tags` is looked up as an entry id.
"""
from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException

from hkrd.query import bets as bets_q, blackbook as bb_q, book_state, book_tier, period

router = APIRouter()


@router.get("/api/blackbook")
def blackbook_list(status: str | None = None, tag: str | None = None) -> dict:
    """The list view. `runs_since` and `record since` are derived from the
    runners table, not from what anyone remembered to log."""
    entries = bb_q.list_entries(status=status, tag=tag)
    # Each live entry's state as it stands (`query/book_state`): it colours
    # the name. ASLEEP -- three starts since booked or renewed, never placed --
    # is muted on race day; the list offers RENEW beside CLOSE.
    states = book_tier.entry_states()
    asleep = 0
    for e in entries:
        s = states.get(e["id"])
        e["state"] = s
        e["asleep_starts"] = s["starts"] if s and s["state"] == "ASLEEP" else None
        asleep += e["asleep_starts"] is not None
    return {"entries": entries, "count": len(entries),
            "asleep": asleep, "asleep_after": book_tier.TESTED_STARTS,
            "filters": {"status": status, "tag": tag}}


def _window(period_name: str | None, since: str | None, until: str | None,
            anchor: str | None, season: int | None = None):
    """The same five windows the Bets page offers, resolved the same way.

    Two resolvers would be two calendars, and the season one is the trap: HK
    runs September to July, so a page inventing a calendar year cuts a season
    in half and mixes two together.
    """
    try:
        return period.resolve(period_name, anchor=anchor,
                              since=since, until=until, season=season)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.get("/api/blackbook/tags")
def blackbook_tags(period: str | None = None, since: str | None = None,
                   until: str | None = None, anchor: str | None = None,
        season: int | None = None, book: str = "owner") -> dict:
    """Per booking reason: strike, place, ROI and A/E with a 95% interval.

    A/E is the figure that says whether a tag beats the PRICE rather than
    merely wins sometimes, so `cleared` counts the tags whose interval excludes
    1.00 and `expected_by_chance` says how many would at 5%. Publishing both is
    what stops a tag that looks like it is working from reading as one.
    """
    win = _window(period, since, until, anchor, season)
    try:
        # Whose picks: `owner` (the default), `system` or `all` — see
        # `query/blackbook_origin`. The system's row beside the owner's is
        # the control the automatic blackbook exists to provide.
        tags = bb_q.tag_performance(window=win, book=book)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    scored = [t for t in tags if t["ae"] is not None]
    cleared = [t["tag"] for t in scored
               if t["ae_lo"] > 1.0 or t["ae_hi"] < 1.0]
    return {"tags": tags, "scored": len(scored), "cleared": cleared,
            "expected_by_chance": round(len(scored) * 0.05, 1),
            "book": book,
            # Named and bounded, so a figure copied off this page can be
            # checked later against the same dates.
            "window": win.as_dict()}


@router.get("/api/blackbook/summary")
def blackbook_summary(today: str | None = None, book: str = "owner") -> dict:
    """How big the book is, and whether it resolves."""
    try:
        return bb_q.book_summary(today=today, book=book)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/api/blackbook/{entry_id}/adopt")
def adopt_blackbook_entry(entry_id: str) -> dict:
    """Take a system entry into the owner's book. It keeps its origin — the
    system's record keeps every horse it booked — and from today it counts as
    the owner's too, and is no longer closed at the end of its test."""
    from hkrd.jobs import write_book

    try:
        return write_book.adopt(entry_id)
    except KeyError as exc:
        raise HTTPException(404, f"no blackbook entry {exc.args[0]}") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/api/blackbook/{entry_id}/renew")
def renew_blackbook_entry(entry_id: str) -> dict:
    """Wake an asleep entry: its starts are counted again from today.
    Nothing else about it changes."""
    from hkrd.jobs import write_book

    try:
        return write_book.renew(entry_id)
    except KeyError as exc:
        raise HTTPException(404, f"no blackbook entry {exc.args[0]}") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/api/blackbook/{entry_id}/status")
def set_blackbook_status(entry_id: str, body: dict = Body(...)) -> dict:
    """Close an entry, or reopen it. One call, because a book that only grows
    is unusable.

    `reason` is why the decision was taken, either way. `reasoning` is the NEW
    thesis and only means anything when reopening — the old one is kept on the
    entry's history rather than typed over.
    """
    from hkrd.jobs import write_book

    try:
        return write_book.set_status(entry_id, body.get("status", ""),
                                     reason=body.get("reason"),
                                     reasoning=body.get("reasoning"))
    except KeyError as exc:
        raise HTTPException(404, f"no blackbook entry {exc.args[0]}") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/api/blackbook/conditions")
def blackbook_condition_vocabulary() -> dict:
    """What a condition can be about, and how it can be compared.

    Served rather than hard-coded into the page, because the page building a
    second copy of this list is how a form comes to offer a condition the band
    cannot evaluate — which never matches, so the horse silently stops
    appearing.
    """
    from hkrd.query import triggers as trig_q

    return {"kinds": list(trig_q.KINDS),
            "numeric": sorted(trig_q.NUMERIC_KINDS),
            "ops": list(trig_q.OPS)}


@router.post("/api/blackbook/{entry_id}/conditions")
def set_blackbook_conditions(entry_id: str, body: dict = Body(...)) -> dict:
    """Replace the circumstances this thesis depends on.

    Replace, not append: editing "1200m" to "1200-1400m" must leave one
    condition, not two that contradict each other. An empty list clears them,
    which says the claim is about the horse rather than about a race.
    """
    from hkrd.jobs import write_book

    try:
        return write_book.set_triggers(entry_id, body.get("conditions") or [])
    except KeyError as exc:
        raise HTTPException(404, f"no blackbook entry {exc.args[0]}") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/api/blackbook/backed-vs-missed")
def blackbook_backed_vs_missed(entry_id: str | None = None,
                               account: str | None = None,
                               period: str | None = None,
                               since: str | None = None,
                               until: str | None = None,
                               anchor: str | None = None,
        season: int | None = None) -> dict:
    """What was backed, what was not, and how each did.

    Design brief 06 calls this "the single most important feature on the page":
    without it only the hits are visible. It is a join over the bets ledger, so
    nothing has to be logged by hand.
    """
    return bets_q.backed_and_missed(
        entry_id=entry_id, account=account,
        window=_window(period, since, until, anchor, season))


@router.get("/api/blackbook/by-account")
def blackbook_by_account(entry_id: str | None = None,
                         period: str | None = None,
                         since: str | None = None, until: str | None = None,
                         anchor: str | None = None,
        season: int | None = None) -> dict:
    """The same comparison per account, and combined.

    One book, two ledgers. The blackbook is shared — a horse is followed for
    what it did, not for whose money is on it — but "was this run backed" has a
    different answer per account, and the difference between them is a finding
    about each book's own discipline rather than about the horses.
    """
    return bets_q.backed_by_account(
        entry_id=entry_id, window=_window(period, since, until, anchor, season))


@router.get("/api/blackbook/tags/backed-vs-missed")
def blackbook_tags_backed_vs_missed(
        account: str | None = None, period: str | None = None,
        since: str | None = None, until: str | None = None,
        anchor: str | None = None,
        season: int | None = None) -> dict:
    """BACKED vs MISSED for each booking reason.

    The artboard puts it beside every tag, and that is where the comparison is
    sharpest: "runs I booked for trip trouble and then did not back" names the
    reason the entry was made, which the whole-book number cannot.
    """
    return {"tags": bets_q.backed_and_missed_by_tag(
        account=account, window=_window(period, since, until, anchor, season))}


@router.get("/api/blackbook/declared/{date}")
def blackbook_declared(date: str) -> dict:
    """Booked horses declared across one meeting."""
    rows = bb_q.declared_on(date)
    return {"race_date": date, "entries": rows, "count": len(rows)}


@router.get("/api/blackbook/{entry_id}")
def blackbook_entry(entry_id: str) -> dict:
    entry = bb_q.entry_detail(entry_id)
    if entry is None:
        raise HTTPException(404, f"no blackbook entry {entry_id}")
    entry.update(bb_q.entry_bets(entry_id))
    # What it has done since it was booked, and its record by class on the
    # ET figure (`query/book_state`).
    entry.update(book_state.for_entry(entry))
    return entry
