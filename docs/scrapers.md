# Where the scrapers are

Short answer: **`hkrd/ingest/` — one module per source, all of them, nowhere
else.** Nothing scrapes from anywhere but that folder, and a test enforces it.

The old repo had scraping spread across `scrape_hkjc_racecard.py`,
`scrape_hkjc_results.py`, `scrape_hkjc_dividends.py`, `scrape_hkjc_vet.py`,
`scrape_hkjc_trials.py`, `scrape_hkjc_live_odds.py`, `hkjc_client.py` and a
dozen scratch files at the repo root, plus `run_meeting.py` which wrote a fresh
Python file per meeting and executed it. Finding "the scraper" meant knowing
which of those was the real one. That is the thing this layout removes.

---

## The map

Every source, what fetches it, what runs that, and when.

| Source | Module | Job that runs it | Schedule |
|---|---|---|---|
| Race card | `ingest/racecard.py` | `jobs/scrape_meeting` | 5×/day via `nightly` |
| Results | `ingest/results.py` | `jobs/scrape_meeting` | 5×/day via `nightly` |
| Sectionals | `ingest/results.py` (own page) | `jobs/scrape_meeting` | with the results |
| Dividends | `ingest/dividends.py` | `jobs/scrape_meeting` (post-race) | 5×/day via `nightly` |
| Vet records | `ingest/vet.py` | `jobs/scrape_meeting` (post-race) | 5×/day via `nightly` |
| Comments on running | `ingest/corunning.py` | `jobs/scrape_corunning` | with the meeting |
| Barrier trials | `ingest/trials.py` | `jobs/scrape_trials` | 12:00 and 20:00 |
| Live odds (win, place, QIN, QPL) | `ingest/odds.py` | `jobs/scrape_odds` | every minute; the job decides. All four are kept on the shut |
| Doubles | `ingest/doubles.py` | `jobs/scrape_odds` | on the pair cadence |
| Pool turnover | `ingest/turnover.py` | `jobs/scrape_odds` | on the pair cadence |
| Track weather (anemometers, weather station) | `ingest/track_weather.py` | `jobs/scrape_track_weather` | every 5 min; the job decides |
| Going readings (penetrometer, Clegg hammer) | `ingest/going.py` | `jobs/scrape_track_weather --going` | 12:35, 19:35, 23:35 |
| Account statements | `ingest/statement.py` | `jobs/import_statement` | by hand — see below |

`ops/crontab` is the schedule; `docs/deploy.md` explains each line.

### Two things that are not scraped

**Bets.** HKJC does not know what anyone staked, so no scrape can recover them.
They arrive from account statements:

```powershell
.\.venv\Scripts\python -m hkrd.jobs.import_statement --src "C:\folder\statement.txt"
```

**Odds are a JSON source, not a page** (so is the track weather, below). They are rendered by JavaScript on
`bet.hkjc.com`, so no fetch of that HTML can see them — but the page is a
single-page app reading `info.cld.hkjc.com/graphql`, declared in the site's own
`/Config/GlobalConfig.js`, and `ingest/odds.py` reads the same endpoint. A whole
meeting is one request. It used to drive Chromium through Playwright, which is
why the deploy image (which carries no browser) could not run it and the cron
line spent a season commented out.

The endpoint whitelists queries: a syntactically valid one it has not seen is
refused with `WHITELIST_ERROR`. The queries in `ingest/odds.py` and
`ingest/turnover.py` are reproduced from the site's bundle character for
character, including fields nothing reads. Editing one to drop an unused field
does not make it smaller, it makes it fail.

Two error shapes, and they mean different things:

| Reply | Means |
|---|---|
| HTTP 400, "doesn't match the schema" | the field does not exist |
| HTTP 200, `WHITELIST_ERROR` | the field exists; this query text is not one the site sends |

Schema validation runs first, which makes the pair a usable probe for field
names without introspection — that is how `pmPools.investment` was found to be
HKJC's word for turnover.

### The three pools and what is different about each

**Win, place, QIN, QPL** — `odds.POOLS`, one request, every pool naming exactly
one race.

**Doubles** — a separate call, because `pools_to_payloads` requires every pool
to name one race and raises otherwise, which is right for the pools it serves
and the opposite of what a double is. Two traps, both silent if assumed:

* the combination separator is `/`, not `,` (`"02/04"`, not `"02,04"`). HKJC's
  own bundle says so: `"DBL" === o && (v = e.combString.split("/"))`.
  `odds._combination` splits on a comma and returns nothing for every node, so
  reusing it reports a quiet pool rather than an error.
* the pair is **ordered**. `odds.pair_rows` sorts a quinella smallest-first;
  doing that to a double collapses two different bets at two different prices.

**Turnover** — HKJC calls it `investment`, and it is not on the odds query, so
it is a second request with its own whitelisted text. `null` is not `0`: a pool
that has not opened reports null, one that is open and untouched reports 0, and
a series that conflates them shows the whole pool arriving the instant a card
opens. A cross-race pool is filed under the first race of its leg, which is
where HKJC's own turnover page shows it; race 0 holds the meeting total and is
not a race.

### Dividends

Read off the table under the result. The label is compared whole, once its number
("2ND DOUBLE") and its "(Consolation)" are off, and a row belongs to the label
whose cell spans it. Three things about the pools that span races:

* they are on the page of their LAST race and stored under it, where turnover is
  under the first. The two tables do not join on `race_no`.
* `kind` tells the main dividend from the consolation and the Six Up's bonus.
* a comma in a double's leg is a withdrawn horse riding on the favourite, not a
  dead heat, which is a row of its own. `ingest/dividends` has the notation.

HKJC's all-results page carries every race's table in one request. The nightly
scrape reads the race pages; `jobs/repair_dividends` reads that one.

### Track weather and the going readings

The same endpoint again, with two more of the site's whitelisted queries, both
read from `racing.hkjc.com`'s "Weather and Track Condition" page and its
results pages rather than from the betting site.

**The wind is live only.** `query Weather` takes no date and answers with the
reading of the moment: four anemometers round each course and a weather
station, both courses on every reply. HKJC keeps no history of it, so a reading
not captured while a meeting is on is gone. `jobs/scrape_track_weather` runs
every five minutes and captures from an hour before race 1 to half an hour
after the last race; every other tick asks HKJC nothing.

**The going readings are kept about two months.** `query rw_Summary` carries
each meeting's penetrometer (turf) and Clegg hammer (all-weather) readings. It
answers with at most ten meetings, simulcasts counted, and drops the rest
silently, so it is asked one date at a time. `--going` asks about every stored
meeting from the last two months with no reading on record, which on a first
run is the backfill.

---

## The shape every scraper has

One module per source, and each one:

* **exposes `fetch_*` and `parse_*` separately.** Parsing is testable without a
  network, which is why the odds extraction is tested against recorded replies
  from the live endpoint rather than against a live one.
* **returns plain dicts and does not know the database exists.** Storing is
  `store/`'s job. This is what stops a scraper deciding what the interface may
  see — the old vet scraper scored records and dropped the low ones, so a
  record that existed on the page and failed that filter was simply not there,
  and nothing said so.
* **maps columns by HEADER TEXT and raises on a shape it does not recognise.**
  Never by position. A parser confident about positions it never verified put a
  trainer's name in the horse column and nothing looked wrong for three days.
  The odds capture's version of this is identity rather than headers: HKJC will
  answer about a *different meeting* than the one asked for and say nothing, so
  every pool is checked against the meeting id HKJC publishes for that date and
  venue, and a capture that does not match is refused whole.
* **never deletes.** `prune_old_snapshots` is why only 17 meetings of a full
  season of odds survived, and a test fails if anything like it comes back.

`ingest/_client.py` holds what they share: the session, the URL templates, and
a one-request-per-1.2-seconds throttle across all threads — `fetch_html` for
the pages, `fetch_json` for the odds endpoint, same policy for both. HKJC is a
public site run for punters, not an API with a quota; the courtesy is the point.
`fetch_json` raises on a GraphQL `errors` key as well as on a bad status, because
that endpoint answers 200 with `data: null` and a caller checking only the status
would store a successful capture of nothing.

---

## How you know it ran

Every job records what it wrote to `job_runs`, per source rather than per job —
so a vet scrape that failed while the card succeeded is visible as exactly
that. The freshness strip in the header reads it:

```
Card ✓2h   Odds ⚠47m   Results —   Trials ✓3d   Vet ✓2h
```

Each source is judged against what is normal **for that source**: odds go stale
in fifteen minutes, barrier trials are published weekly.

Race Day and Model Analysis do not wait for the strip. They poll their own
endpoint on an interval the server sets from the capture ladder, so a price
that lands is on screen within half a capture cycle — fifteen seconds inside
the last ten minutes before a race. A poll that finds nothing new is a 304 with
no body. See `hkrd/api/live.py`. Hovering a mark shows
what the last run actually wrote. A zero is visible immediately, because a
scrape that silently captured nothing must never look like one that worked.

---

## Running one by hand

```powershell
.\.venv\Scripts\python -m hkrd.jobs.nightly          # whatever is outstanding
.\.venv\Scripts\python -m hkrd.jobs.scrape_odds      # today's meeting, if any
.\.venv\Scripts\python -m hkrd.jobs.scrape_trials    # trial days not yet held
.\.venv\Scripts\python -m hkrd.jobs.scrape_track_weather --force   # the wind, now
.\.venv\Scripts\python -m hkrd.jobs.scrape_track_weather --going   # going readings outstanding
.\ops\catch-up.ps1 -ShowOnly                         # what the database is missing
```

Every one of them prints row counts. None of them prints "done".

**Trials before HKJC's list.** The trial page lists about thirteen months of days (back to
6 Oct 2025 on 9 Nov 2026), but it still serves any older day asked for by its date, and a date
with no trials answers with HKJC's "No information." panel (`ingest/trials` reads that as no
trial day, not as a broken page). So the archive goes back by asking for every date:

```bash
python -m hkrd.jobs.scrape_trials --backfill 2019-05-01            # from yesterday back
python -m hkrd.jobs.scrape_trials --backfill 2019-05-01 --to 2022-06-30   # resume a stopped run
```

It skips every date already held, stores each day exactly as the daily scrape does, prints a
line per trial day found and a count every fifty dates, and stops after ten failures in a row
with the `--to` to resume from. Measured 9 Nov 2026: May 2019 to Aug 2025 is ~2,300 dates and
~1,000 trial days (38,190 runs); HKJC serves old days slowly (2-4 s each), so allow two to
three hours at the scrapers' one request per 1.2 s. The model's fit refuses to train without
it (docs/gbm.md, "The model reads trials").
