"""What the messenger owes the days around a meeting (docs/proposal-messenger.md, phase 3).

Light, like `query/race_calls`: asked every minute, a few indexed reads.

    card_out      a stored card for a meeting up to four days ahead, 08:00-22:00,
                  until the eve briefing takes over
    eve           the night before, from 21:00 (after the PC's 20:30 tips run):
                  the overview, and one message per race
    morning       race day, from four hours before race 1: what changed overnight
    trials_book   a trial day in the last two days on which a book horse trialled,
                  or a horse won its batch (the only finish a STANDOUT comes from;
                  the message itself is skipped when no winner rated STANDOUT)
    comments_in   a meeting in the last six days whose comments on running are
                  in (HKJC posts them four to five days after) and on which a book
                  horse or a banker ran
    book_declared a book horse in a card AFTER the card was announced (booked
                  since, or added to the field)
    auto_added    the automatic book's picks of the last three days, to adopt or drop
    sweep         Monday 10:00: the horses gone asleep, to retire or keep
    picks         the owner's horses for the meeting, to say YES or NO to: from the
                  eve, once the model has rated the card, until race 1 is due. A
                  second copy on race morning only if he has answered nothing

Each is keyed by its date, so it is said once. Nothing here builds a message.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from typing import Any

from hkrd.store.connect import Connection

__all__ = ["due", "HK", "EVE_AT", "MORNING_LEAD", "rated", "picks_mark"]

HK = dt.timezone(dt.timedelta(hours=8))
AHEAD_DAYS = 4
CARD_HOURS = (dt.time(8, 0), dt.time(22, 0))
EVE_AT = dt.time(21, 0)
MORNING_LEAD = dt.timedelta(hours=4)
TRIAL_DAYS = 2
COMMENT_DAYS = 6
PLACEHOLDER = "No Comments on Running%"
AUTO_DAYS = 3                 # the automatic book's picks are offered for this long
SWEEP_DAY, SWEEP_AT = 0, dt.time(10, 0)      # Monday, 10:00: the asleep horses


def _iso(when: dt.datetime) -> str:
    return when.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat()


def _at(day: dt.date, t: dt.time) -> dt.datetime:
    return dt.datetime.combine(day, t, tzinfo=HK)


def _first_off(date: str, off: str | None) -> dt.datetime | None:
    try:
        hh, mm = (int(x) for x in str(off or "").split(":")[:2])
    except ValueError:
        return None
    return _at(dt.date.fromisoformat(date), dt.time(hh, mm))


def due(conn: Connection, *, now: dt.datetime) -> list[dict[str, Any]]:
    local = now.astimezone(HK)
    today = local.date()
    out: list[dict[str, Any]] = []
    meetings = conn.execute(
        "SELECT race_date, min(off_time) AS first_off, count(*) AS races FROM races"
        " WHERE race_date BETWEEN ? AND ? GROUP BY race_date ORDER BY race_date",
        (today.isoformat(), (today + dt.timedelta(days=AHEAD_DAYS)).isoformat())).fetchall()
    for m in meetings:
        d = m["race_date"]
        day = dt.date.fromisoformat(d)
        eve_at = _at(day - dt.timedelta(days=1), EVE_AT)
        if day > today and now < eve_at and CARD_HOURS[0] <= local.time() < CARD_HOURS[1]:
            out.append({"kind": "card_out", "key": f"card_out:{d}", "ping": True,
                        "race_date": d, "race_no": None, "expires_at": _iso(eve_at)})
        if day == today + dt.timedelta(days=1) and now >= eve_at:
            expires = _iso(_at(day, dt.time(9, 0)))
            out.append({"kind": "eve", "key": f"eve:{d}", "ping": True, "race_date": d,
                        "race_no": None, "expires_at": expires})
            for (n,) in conn.execute("SELECT race_no FROM races WHERE race_date = ?"
                                     " ORDER BY race_no", (d,)):
                out.append({"kind": "eve_race", "key": f"eve:{d}:R{n}", "ping": False,
                            "race_date": d, "race_no": n, "expires_at": expires})
        first = _first_off(d, m["first_off"])
        if day == today and first and first - MORNING_LEAD <= now < first:
            out.append({"kind": "morning", "key": f"morning:{d}", "ping": True,
                        "race_date": d, "race_no": None, "expires_at": _iso(first)})
        out += _picks(conn, d, now, eve_at, first)
    out += _book(conn, now, local, today, meetings)
    if local.time() >= CARD_HOURS[0]:
        since = (today - dt.timedelta(days=TRIAL_DAYS)).isoformat()
        for (td,) in conn.execute(
                "SELECT DISTINCT t.trial_date FROM trials t WHERE t.trial_date >= ?"
                " AND t.trial_date <= ? AND (t.place = 1 OR EXISTS (SELECT 1 FROM blackbook b"
                "  WHERE b.horse_name = t.horse_name AND b.status = 'active'))"
                " ORDER BY t.trial_date", (since, today.isoformat())):
            out.append({"kind": "trials_book", "key": f"trials_book:{td}", "ping": False,
                        "race_date": td, "race_no": None,
                        "expires_at": _iso(now + dt.timedelta(days=1))})
        since = (today - dt.timedelta(days=COMMENT_DAYS)).isoformat()
        for (d,) in conn.execute(
                "SELECT DISTINCT c.race_date FROM runner_comments c WHERE c.source = 'corunning'"
                " AND c.race_date >= ? AND c.race_date < ? AND c.comment_text NOT LIKE ?"
                " AND EXISTS (SELECT 1 FROM runners u JOIN blackbook b"
                "  ON b.horse_name = u.horse_name AND b.status = 'active'"
                "  WHERE u.race_date = c.race_date) ORDER BY c.race_date",
                (since, today.isoformat(), PLACEHOLDER)):
            out.append({"kind": "comments_in", "key": f"comments_in:{d}", "ping": False,
                        "race_date": d, "race_no": None,
                        "expires_at": _iso(now + dt.timedelta(days=1))})
    return out


def rated(conn: Connection, date: str) -> bool:
    """The model has given the card its chances: until then there is no list."""
    return conn.execute("SELECT 1 FROM runner_gbm WHERE race_date = ? AND stage = 'latest'"
                        " LIMIT 1", (date,)).fetchone() is not None


def _picks(conn: Connection, d: str, now: dt.datetime, eve_at: dt.datetime,
           first: dt.datetime | None) -> list[dict[str, Any]]:
    """The list of his horses (`jobs/notify_picks`), and its one reminder: race
    morning, when the list was sent and no horse on it has been answered."""
    if first is None or not eve_at <= now < first or not rated(conn, d):
        return []
    call = {"kind": "picks", "ping": True, "race_date": d, "race_no": None,
            "expires_at": _iso(first)}
    out = [{**call, "key": f"picks:{d}"}]
    morning = first - MORNING_LEAD
    if now >= morning and not conn.execute(
            "SELECT 1 FROM ticket_decision WHERE race_date = ?"
            " AND lower(coalesce(account, 'brett')) <> 'kelvin' LIMIT 1", (d,)).fetchone():
        sent = conn.execute("SELECT sent_at FROM notify_outbox WHERE key = ?"
                            " AND status = 'sent'", (f"picks:{d}",)).fetchone()
        if sent and sent[0] < _iso(morning):
            out.append({**call, "key": f"picks:{d}:again"})
    return out


# Everything the list shows, as one row: his answers, the model's rating, the card, his
# book and notes, how many are played, and whether race 1 has gone.
_PICKS_MARK = """
SELECT (SELECT group_concat(k, ';') FROM (SELECT race_no || ',' || banker_no || ',' || decision
          || ',' || coalesce(account, '') || ',' || decided_at AS k
          FROM ticket_decision WHERE race_date = :d ORDER BY race_no, banker_no)),
       (SELECT group_concat(k, ';') FROM (SELECT race_no || ',' || horse_no || ','
          || coalesce(confidence, '') AS k
          FROM banker_review WHERE race_date = :d ORDER BY race_no, horse_no)),
       (SELECT max(scored_at) FROM runner_gbm WHERE race_date = :d AND stage = 'latest'),
       (SELECT group_concat(k, ';') FROM (SELECT race_no || ',' || coalesce(off_time, '') || ','
          || coalesce(race_class, '') AS k FROM races WHERE race_date = :d ORDER BY race_no)),
       (SELECT group_concat(k, ';') FROM (SELECT race_no || ',' || horse_no || ',' || horse_name
          || ',' || coalesce(draw, '') || ',' || coalesce(jockey, '') || ',' || coalesce(gear, '')
          || ',' || coalesce(place_code, '') AS k
          FROM runners WHERE race_date = :d ORDER BY race_no, horse_no)),
       (SELECT count(*) || ',' || coalesce(max(added_date), '') || ',' || coalesce(max(closed_date), '')
          || ',' || coalesce(max(renewed_date), '') || ',' || count(adopted_date) || ','
          || total(status = 'active') || ',' || total(length(reasoning)) FROM blackbook),
       (SELECT count(*) || ',' || coalesce(max(written_at), '') || ',' || total(length(note))
          FROM run_notes),
       (SELECT count(*) || ',' || coalesce(max(written_at), '') || ',' || total(length(note))
          FROM trial_notes),
       (SELECT strikes FROM day_stake WHERE race_date <= :d ORDER BY race_date DESC LIMIT 1),
       EXISTS (SELECT 1 FROM market_close WHERE race_date = :d)
         OR EXISTS (SELECT 1 FROM runners WHERE race_date = :d AND place IS NOT NULL)
"""


def picks_mark(conn: Connection, date: str) -> str:
    """A fingerprint of what the list was built from. The same mark, the same list."""
    row = conn.execute(_PICKS_MARK, {"d": date}).fetchone()
    return hashlib.sha1(repr(tuple(row)).encode("utf-8")).hexdigest()[:16]


def _book(conn: Connection, now: dt.datetime, local: dt.datetime, today: dt.date,
          meetings: list) -> list[dict[str, Any]]:
    """The book's own messages: a book horse declared after its card was announced,
    the automatic book's new picks to adopt or drop, and Monday's sweep."""
    out: list[dict[str, Any]] = []
    for m in meetings:
        d = m["race_date"]
        row = conn.execute("SELECT l.context_json FROM notify_live l JOIN notify_outbox o"
                           " ON o.key = l.key WHERE l.key = ? AND o.status = 'sent'",
                           (f"card_out:{d}",)).fetchone()
        if row is None:
            continue                      # announced before names were kept: nothing to diff
        shown = set(json.loads(row[0]).get("book_names") or [])
        day = dt.date.fromisoformat(d)
        eve_at = _at(day - dt.timedelta(days=1), EVE_AT)
        for (name,) in conn.execute(
                "SELECT DISTINCT u.horse_name FROM runners u JOIN blackbook b"
                " ON b.horse_name = u.horse_name AND b.status = 'active'"
                " WHERE u.race_date = ? AND coalesce(u.place_code, '') NOT LIKE 'W%'"
                # Still to run: a horse booked from a result has already run today.
                " AND u.place IS NULL AND NOT EXISTS (SELECT 1 FROM market_close m"
                "  WHERE m.race_date = u.race_date AND m.race_no = u.race_no)", (d,)):
            if name not in shown:
                out.append({"kind": "book_declared", "key": f"book_declared:{d}:{name}",
                            "ping": True, "race_date": d, "race_no": None,
                            "horse_name": name, "expires_at": _iso(max(eve_at, now))})
    if local.time() >= CARD_HOURS[0]:
        since = (today - dt.timedelta(days=AUTO_DAYS)).isoformat()
        for (d,) in conn.execute(
                "SELECT DISTINCT source_date FROM blackbook WHERE origin = 'system'"
                " AND status = 'active' AND adopted_date IS NULL AND added_date >= ?"
                " AND source_date IS NOT NULL ORDER BY source_date", (since,)):
            out.append({"kind": "auto_added", "key": f"auto_added:{d}", "ping": False,
                        "race_date": d, "race_no": None,
                        "expires_at": _iso(now + dt.timedelta(days=1))})
    if local.weekday() == SWEEP_DAY and local.time() >= SWEEP_AT:
        year, week, _ = local.isocalendar()
        out.append({"kind": "sweep", "key": f"sweep:{year}-W{week:02d}", "ping": False,
                    "race_date": today.isoformat(), "race_no": None,
                    "expires_at": _iso(now + dt.timedelta(days=1))})
    return out
