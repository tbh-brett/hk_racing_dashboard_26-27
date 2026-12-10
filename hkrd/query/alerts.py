"""What is broken right now, for the race messenger (docs/notify.md, phase 0).

The Freshness strip answers this on a page, which only helps while someone is
looking at it. On a box that scrapes while nobody is looking, the failures that
matter are the ones nobody sees: the 4 Nov and 11 Nov nightly runs both stopped
on a CoerceError, and nothing said so until a page looked thin. Each check here
returns ALERTS: data, not wording (`notify/compose` words them). Each alert has
a key that names the episode rather than the minute, because `jobs/notify` asks
every minute and must say each thing once:

  job_failed      a run of failures of one job since its last success, keyed
                  by the first failure (one message however long it lasts)
  job_recovered   that run ended in a success; sent only if the failure was
  job_killed      a run opened and never closed, three hours on, with no good
                  run of the same job since
  odds_silent     the next race is within the hour and its capture is late
                  against its OWN cadence (`market.interval_for`), keyed by the
                  last capture seen, so a dead capture is one message
  odds_back       a capture landed after an odds_silent; sent only if that was
  results_owed    the strip's own rule: a meeting run with no results
  card_stale      the scheduled run has not looked for a card in twelve hours
  tips_missing    18:00 the day before a meeting, and nothing from the PC
  raceday_check   three hours before race 1: one line per source, and it
                  buzzes only if something above is open. Sent every race day
                  whether or not anything is wrong, so silence means "the
                  messenger is dead" and never "all is well"

Nothing older than a day is reported. A messenger switched on for the first
time must not announce the season's history.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from hkrd.query import freshness, market
from hkrd.store.connect import Connection

__all__ = ["current", "HK", "PC_SOURCES", "MINOR_JOBS"]

HK = dt.timezone(dt.timedelta(hours=8))     # no daylight saving
LOOKBACK = dt.timedelta(hours=24)
KILLED_AFTER = dt.timedelta(hours=3)        # fit_shape takes minutes; nothing takes hours
ODDS_WINDOW_MIN = 60                        # watch the next race from an hour out...
ODDS_PAST_OFF_MIN = 10                      # ...until ten minutes past a late off
ODDS_GRACE_MIN = 3                          # a tick is a minute; allow three
TIPS_DUE = dt.time(18, 0)                   # the day before; the PC pushes at 17:30
RACEDAY_LEAD = dt.timedelta(hours=3)

# What the PC pushes (ops/tips.ps1). Racing & Sports is read by the server, so
# its rows arriving say nothing about whether the PC is awake.
PC_SOURCES = ("factcheck", "rtw_interview", "rtw_preview", "threads")

# Jobs whose failure is worth knowing and not worth a buzz: none of them stops
# the card, the odds, the results or the model. They arrive silently.
MINOR_JOBS = frozenset({"scrape_fixed_odds", "scrape_background",
                        "sync_horse_names", "scrape_track_weather",
                        "scrape_track_weather:going", "fit_day_bias"})

# A job that runs every minute can fail one minute and succeed the next: HKJC
# answered slowly. Three in a row is a capture that has stopped. The messenger's
# own sends are retried each minute too: two failing minutes is a real outage.
STREAK_MIN = {"scrape_odds": 3, "notify": 2}


def _utc(stamp: str) -> dt.datetime:
    """A job_runs time: UTC, with or without its offset."""
    when = dt.datetime.fromisoformat(stamp)
    return when if when.tzinfo else when.replace(tzinfo=dt.timezone.utc)


def _hk(stamp: str) -> dt.datetime:
    """A capture or close time: Hong Kong wall clock, written without an offset."""
    when = dt.datetime.fromisoformat(stamp)
    return when if when.tzinfo else when.replace(tzinfo=HK)


def _hk_naive(when: dt.datetime) -> str:
    """`when` as the capture and close tables write it: Hong Kong, no offset.
    Every read is bounded by it, so a check asked "as at" a past moment (a
    replay, a test) never sees a row written after that moment."""
    return when.astimezone(HK).replace(tzinfo=None, microsecond=0).isoformat()


def _iso(when: dt.datetime) -> str:
    return when.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat()


def _off(date: str, off_time: str | None) -> dt.datetime | None:
    try:
        hh, mm = (int(x) for x in str(off_time or "").split(":")[:2])
        return dt.datetime.combine(dt.date.fromisoformat(date), dt.time(hh, mm), tzinfo=HK)
    except ValueError:
        return None


# ── jobs ─────────────────────────────────────────────────────────────────────
def _jobs(conn: Connection, now: dt.datetime) -> list[dict[str, Any]]:
    """Failure runs per job, and the ones a success has since closed."""
    since = now - 2 * LOOKBACK      # a streak that began yesterday is still one streak
    rows = conn.execute(
        "SELECT job, started_at, ok, detail FROM job_runs"
        " WHERE started_at >= ? AND started_at <= ? AND ok IS NOT NULL"
        " ORDER BY job, started_at", (_iso(since), _iso(now))).fetchall()
    out: list[dict[str, Any]] = []
    by_job: dict[str, list] = {}
    for r in rows:
        by_job.setdefault(r["job"], []).append(r)
    for job, runs in by_job.items():
        streak: list = []
        for r in runs:
            if not r["ok"]:
                streak.append(r)
                continue
            if streak and _utc(r["started_at"]) >= now - LOOKBACK:
                first = _streak_start(conn, job, streak[0]["started_at"])
                out.append(_job_alert("job_recovered", job, streak, first, ended=r))
            streak = []
        if (streak and len(streak) >= STREAK_MIN.get(job, 1)
                and _utc(streak[-1]["started_at"]) >= now - LOOKBACK):
            first = _streak_start(conn, job, streak[0]["started_at"])
            out.append(_job_alert("job_failed", job, streak, first, now=now))
    return out


def _streak_start(conn: Connection, job: str, seen_first: str) -> str:
    """The first failure since the last success, which may predate the window.

    The key must not move while one outage lasts: keyed on the earliest
    failure INSIDE the window, a job failing for three days would get a new
    key, and so a new message, every minute as old rows slid out of view.
    """
    row = conn.execute(
        "SELECT min(started_at) FROM job_runs WHERE job = ? AND ok = 0"
        " AND started_at <= ? AND started_at > coalesce((SELECT max(started_at)"
        "   FROM job_runs WHERE job = ? AND ok = 1 AND started_at < ?), '')",
        (job, seen_first, job, seen_first)).fetchone()
    return row[0] or seen_first


def _job_alert(kind: str, job: str, streak: list, first: str, *, ended=None,
               now: dt.datetime | None = None) -> dict[str, Any]:
    failed_key = f"job_failed:{job}:{first}"
    alert: dict[str, Any] = {
        "kind": kind, "key": failed_key if kind == "job_failed" else f"job_recovered:{job}:{first}",
        "ping": kind == "job_failed" and job not in MINOR_JOBS,
        "facts": {"job": job, "failures": len(streak), "first": first,
                  "last": streak[-1]["started_at"],
                  "detail": streak[-1]["detail"] or ""}}
    if kind == "job_recovered":
        alert["after_key"] = failed_key         # only if the failure was told
        alert["facts"]["recovered_at"] = ended["started_at"]
        alert["expires_at"] = _iso(_utc(ended["started_at"]) + LOOKBACK)
    else:
        alert["expires_at"] = _iso((now or dt.datetime.now(dt.timezone.utc)) + LOOKBACK)
    return alert


def _killed(conn: Connection, now: dt.datetime) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT r.job, r.started_at FROM job_runs r WHERE r.ok IS NULL"
        " AND r.started_at >= ? AND r.started_at <= ?"
        # A run cut off by a restart (a deploy) and followed by a good one is
        # history, not news: on 9 Dec the race-day check buzzed for the 19:00
        # nightly a deploy had killed, when the 22:45 one had run fine.
        " AND NOT EXISTS (SELECT 1 FROM job_runs l WHERE l.job = r.job AND l.ok = 1"
        "   AND l.started_at > r.started_at AND l.started_at <= ?)"
        " ORDER BY r.started_at",
        (_iso(now - LOOKBACK), _iso(now - KILLED_AFTER), _iso(now))).fetchall()
    return [{"kind": "job_killed", "key": f"job_killed:{r['job']}:{r['started_at']}",
             "ping": r["job"] not in MINOR_JOBS,
             "expires_at": _iso(now + LOOKBACK),
             "facts": {"job": r["job"], "started": r["started_at"]}} for r in rows]


# ── the odds capture ─────────────────────────────────────────────────────────
def _next_race(conn: Connection, today: str, now: dt.datetime) -> dict[str, Any] | None:
    """The race nearest its off that is still open: no close seen, no result."""
    rows = conn.execute(
        "SELECT r.race_no, r.off_time FROM races r WHERE r.race_date = ?"
        " AND NOT EXISTS (SELECT 1 FROM market_close m WHERE m.race_date = r.race_date"
        "                  AND m.race_no = r.race_no AND m.closed_at <= ?)"
        " AND NOT EXISTS (SELECT 1 FROM runners x WHERE x.race_date = r.race_date"
        "                  AND x.race_no = r.race_no AND x.place IS NOT NULL)"
        " ORDER BY r.race_no", (today, _hk_naive(now))).fetchall()
    for r in rows:
        off = _off(today, r["off_time"])
        if off is None:
            continue
        to_off = (off - now).total_seconds() / 60.0
        if to_off > -ODDS_PAST_OFF_MIN:
            return {"race_no": r["race_no"], "off": off, "to_off": to_off}
    return None


def _odds(conn: Connection, today: str, now: dt.datetime) -> list[dict[str, Any]]:
    race = _next_race(conn, today, now)
    if race is None or race["to_off"] > ODDS_WINDOW_MIN:
        return []
    row = conn.execute(
        "SELECT max(captured_at) v FROM odds_snapshots WHERE race_date = ? AND race_no = ?"
        " AND captured_at <= ?", (today, race["race_no"], _hk_naive(now))).fetchone()
    last = row["v"] if row else None
    # The cadence that applied WHEN the last capture was taken decides when the
    # next one is due. Judged by the cadence now, every race read as late for a
    # minute at T-30, where the ladder steps from 15 minutes to 5: the capture
    # at T-45 is on time and the next is due at T-30, not at T-40.
    at_last = None if last is None else (race["off"] - _hk(last)).total_seconds() / 60.0
    expected = max(market.interval_for(race["to_off"]),
                   market.interval_for(at_last) if at_last is not None else 0)
    age = None if last is None else (now - _hk(last)).total_seconds() / 60.0
    facts = {"race_date": today, "race_no": race["race_no"],
             "off": race["off"].strftime("%H:%M"), "to_off": round(race["to_off"]),
             "last_capture": last, "age_min": None if age is None else round(age),
             "expected_min": expected}
    stamp = last or "none"
    if age is None or age > expected + ODDS_GRACE_MIN:
        return [{"kind": "odds_silent", "key": f"odds_silent:{today}:{stamp}",
                 "ping": True, "race_date": today, "race_no": race["race_no"],
                 "expires_at": _iso(race["off"] + dt.timedelta(minutes=ODDS_PAST_OFF_MIN)),
                 "facts": facts}]
    # Current again. Only worth saying if the outage was said: the job checks.
    prior = conn.execute(
        "SELECT max(captured_at) v FROM odds_snapshots WHERE race_date = ?"
        " AND race_no = ? AND captured_at < ?", (today, race["race_no"], last)).fetchone()
    before = (prior["v"] if prior else None) or "none"
    return [{"kind": "odds_back", "key": f"odds_back:{today}:{before}",
             "after_key": f"odds_silent:{today}:{before}", "ping": False,
             "race_date": today, "race_no": race["race_no"],
             "expires_at": _iso(race["off"] + dt.timedelta(minutes=ODDS_PAST_OFF_MIN)),
             "facts": facts}]


# ── the strip, the PC, the race-day check ────────────────────────────────────
def _strip(conn: Connection, now: dt.datetime) -> tuple[list[dict[str, Any]], dict]:
    strip = freshness.strip(conn=conn, now=now)
    by_key = {s["key"]: s for s in strip["sources"]}
    out = []
    res = by_key.get("results")
    if res and res["stale"]:
        owed = res["note"].split("\n")[0].removeprefix("owed: ")
        out.append({"kind": "results_owed", "key": f"results_owed:{owed}", "ping": True,
                    "expires_at": _iso(now + LOOKBACK),
                    "facts": {"owed": owed, "age": res["age"], "detail": res["detail"]}})
    card = by_key.get("card")
    if card and card["stale"]:
        day = now.astimezone(HK).date().isoformat()
        out.append({"kind": "card_stale", "key": f"card_stale:{day}", "ping": True,
                    "expires_at": _iso(now + LOOKBACK),
                    "facts": {"age": card["age"], "detail": card["detail"]}})
    return out, strip


def pc_rows(conn: Connection, date: str) -> int:
    """How many quotes and picks the PC has pushed for one meeting."""
    marks = ",".join("?" * len(PC_SOURCES))
    n = 0
    for table in ("connections_quote", "tipster_selection"):
        n += conn.execute(f"SELECT count(*) FROM {table} WHERE race_date = ?"
                          f" AND source IN ({marks})", (date, *PC_SOURCES)).fetchone()[0]
    return n


def last_pc_push(conn: Connection) -> str | None:
    marks = ",".join("?" * len(PC_SOURCES))
    stamps = [conn.execute(f"SELECT max(fetched_at) FROM {t} WHERE source IN ({marks})",
                           PC_SOURCES).fetchone()[0]
              for t in ("connections_quote", "tipster_selection")]
    stamps = [s for s in stamps if s]
    return max(stamps) if stamps else None


def _meeting(conn: Connection, date: str) -> dict[str, Any] | None:
    rows = conn.execute("SELECT race_no, venue, off_time FROM races WHERE race_date = ?"
                        " ORDER BY race_no", (date,)).fetchall()
    if not rows:
        return None
    offs = [o for o in (_off(date, r["off_time"]) for r in rows) if o]
    return {"date": date, "venue": rows[0]["venue"] or "", "races": len(rows),
            "first_off": min(offs) if offs else None}


def _tips(conn: Connection, now: dt.datetime) -> list[dict[str, Any]]:
    local = now.astimezone(HK)
    if local.time() < TIPS_DUE:
        return []
    tomorrow = (local.date() + dt.timedelta(days=1)).isoformat()
    meet = _meeting(conn, tomorrow)
    if meet is None or pc_rows(conn, tomorrow):
        return []
    noon = dt.datetime.combine(local.date() + dt.timedelta(days=1), dt.time(12), tzinfo=HK)
    return [{"kind": "tips_missing", "key": f"tips_missing:{tomorrow}", "ping": True,
             "race_date": tomorrow, "expires_at": _iso(noon),
             "facts": {"race_date": tomorrow, "venue": meet["venue"],
                       "last_pc_push": last_pc_push(conn)}}]


def _raceday(conn: Connection, now: dt.datetime, strip: dict,
             problems: list[dict[str, Any]]) -> list[dict[str, Any]]:
    today = now.astimezone(HK).date().isoformat()
    meet = _meeting(conn, today)
    if meet is None or meet["first_off"] is None:
        return []
    if not (meet["first_off"] - RACEDAY_LEAD <= now < meet["first_off"]):
        return []
    sims = conn.execute("SELECT count(DISTINCT race_no) FROM race_sim WHERE race_date = ?",
                        (today,)).fetchone()[0]
    scored = conn.execute("SELECT count(DISTINCT race_no) FROM runner_gbm"
                          " WHERE race_date = ? AND stage = 'latest'", (today,)).fetchone()[0]
    return [{"kind": "raceday_check", "key": f"raceday_check:{today}",
             "ping": bool(problems), "race_date": today,
             "expires_at": _iso(meet["first_off"]),
             "facts": {"race_date": today, "venue": meet["venue"], "races": meet["races"],
                       "first_off": meet["first_off"].strftime("%H:%M"),
                       "sources": [{"name": s["name"], "mark": s["mark"], "age": s["age"]}
                                   for s in strip["sources"]],
                       "pc_rows": pc_rows(conn, today), "last_pc_push": last_pc_push(conn),
                       "simulated": sims, "scored": scored,
                       "problems": [p["kind"] for p in problems]}}]


def current(conn: Connection, *, now: dt.datetime | None = None) -> list[dict[str, Any]]:
    """Every alert true at `now`. The same answer on every tick until its cause
    changes; `jobs/notify` and the outbox decide what is new."""
    now = now or dt.datetime.now(dt.timezone.utc)
    today = now.astimezone(HK).date().isoformat()
    alerts = _jobs(conn, now) + _killed(conn, now) + _odds(conn, today, now)
    from_strip, strip = _strip(conn, now)
    alerts += from_strip + _tips(conn, now)
    open_now = [a for a in alerts if a["kind"] not in ("job_recovered", "odds_back")]
    alerts += _raceday(conn, now, strip, open_now)
    return alerts
