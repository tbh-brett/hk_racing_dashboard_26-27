# Settled decisions

The handoff bundle's `pre_build_checklist.md` listed questions that blocked the build.
This records the ones now settled, and what settled them. Figures here were measured
against the legacy `hkjc.db` (21,423 rows, 2024-09-08 → 2026-07-15), not estimated.

---

## A2 — Which pace implementation is authoritative? **Settled**

The checklist called this "the single most important unresolved technical question" and
described four drifted copies. Measuring them against all 21,130 legacy runs with running
positions shows the framing was slightly off: the four candidates do not all compute the
same quantity, and two of them are identical.

| Implementation | Behaviour |
|---|---|
| `sarr_prototype.classify_style` | field-size scaled |
| `sarr_raceday.classify_style` | **byte-identical in behaviour to the above** |
| `race_day_analysis_v4.4._classify_running_style` | the same, plus a tactical-leader adjustment |
| `pace_utils.running_style_from_positions` | **fixed thresholds, no field-size scaling** |

So there are three distinct behaviours, not four, and they agree closely:

| Pair | Agreement |
|---|---|
| `pace_utils` vs `sarr_*` | 96.9% |
| `pace_utils` vs `v4.4` | 96.5% |
| `sarr_*` vs `v4.4` | 99.6% |

**Every one of the 663 disagreements between `pace_utils` and `sarr_*` is the same case:**
first-call position 8 in a 13- or 14-runner field. `pace_utils` calls it Closer (fixed
`> 7`); `sarr_*` calls it Midfield (cutoff scales to `max(8, field × 0.7)` = 9). Nothing
else differs. `v4.4` adds one refinement on top of `sarr_*`: a horse that leads at the first
call but drops back by the second is reclassified Leader → On-Pace (74 runs, 0.4%).

**Decision: the field-size-scaled version is canonical.**

- It is what SARR was built and backtested on, so adopting the other would silently change
  the model's own inputs.
- It is correct on the merits: position 8 of 14 is mid-division; position 8 of 9 is a closer.
- The cost is real and worth stating — `pace_utils` is what feeds the current dashboard and
  form guide (`dashboard.py`, `build_form_guide.py`, `build_pace_index.py`,
  `scrape_hkjc_results.py` all import it), so **3.1% of displayed styles will change**, and
  the legacy display over-calls Closer by 8% (9,155 vs 8,492).

`v4.4`'s tactical adjustment is a genuine refinement at low stakes. Adopt or drop on its
merits; it is not what A2 was asking about.

---

## A3 — Where does the database live? **Settled: SQLite on a persistent volume**

Superseded an earlier choice of Supabase Postgres, once the requirement was restated as
"accessible, faster, and newly scraped results integrated onto it."

Local SQLite wins on that phrasing. Measured on this data: a targeted query returns in
**0.000s**, a full-table read in 1.09s, the equivalent spreadsheet in 15.33s. A hosted
database would add a network round-trip to every one of those queries, against a rule that
no endpoint may exceed 500ms — for a single-user workload of 21,423 rows growing by roughly
650 twice a week. Postgres would have bought concurrency this project does not need.

Durability, which is the real argument for hosting, comes from **Litestream** instead: it
streams the WAL to S3-compatible storage continuously, so the recovery point is seconds.
It runs as a sidecar, not a dependency, and the application never knows about it.

Consequences:

- The schema in `REBUILD.md §2` is used **as written** — no DDL porting.
- `store/` is a thin `sqlite3` wrapper, as originally specified, and stays the only module
  that imports it.
- WAL mode is mandatory, not optional: the scraper writes while the API reads, and on race
  day they must not block each other.
- `jobs/migrate_legacy.py` becomes a SQLite→SQLite copy, which is markedly simpler than a
  cross-engine migration.

---

## A4 — Stack **Settled: FastAPI + the Design HTML**

Streamlit is not a requirement. The eleven design briefs specify, among other things:

- a flyout filter overlay that floats above the table while it live-updates underneath
  (brief 10)
- a viewport-fixed hover panel with collision detection and portal rendering, specified
  precisely because naive in-flow positioning caused a feedback loop that made the page
  vibrate (brief 09 §1)
- fixed row heights with popovers that must never reflow the row (brief 04 §1)
- expansion state persisting across race switches (brief 02)
- side-by-side scrolling All-Up panels (brief 08 §3)

These are DOM-level requirements. Streamlit's rerun-per-interaction model cannot express
them, so building there would mean shipping a materially reduced version of a design that
was deliberately drawn unconstrained.

FastAPI serves JSON; `web/` holds the Design output and talks to it over `fetch`. The
`RunnerLine` grammar becomes the serialisation format, which is what makes a run look
identical in Race Day, Form Guide, Lookup and Results — it is the same object.

This changes nothing in Phases 0–3. `ingest`, `store`, `derive` and `query` are identical
under either frontend; only the layer above `query/` differs.

---

## Legacy store reconciliation **Settled**

`extraction_map.md` flagged three stores of ostensibly the same results and asked for them
to be reconciled before migrating. Measured:

- `hkjc_24-26.db` — **does not exist**.
- `hkjc.db` and `hkjc_results_updated.xlsx` are **identical**: 21,423 rows, 57 columns, same
  date range, zero rows unique to either.

The spreadsheet is a pure duplicate that costs **13.8s** to read. `hkjc.db` is the source.
No reconciliation needed — just delete the `read_excel` paths, which the smoke test now
prevents from returning.

---

## Tote vs fixed odds **Settled: HKJC tote (pari-mutuel)**

`03_findings/00_synthesis.md §3` called this the question that decides whether odds movement
is the review's most important finding or an operational note. Three lines of evidence:

1. Every bet type in the 1,078-row log is an HKJC tote pool — QIN, QPL, QIN_BANKER,
   QPL_BANKER, QTT, ALLUP_QQP, PLACE. Fixed-odds books do not offer Quinella Place.
2. The account statements are HKJC's own "Account Records / Betting Account No." format.
3. Decisive: reconstructing returns from the recorded final dividends,
   **142 of 160 matched hit bets reproduce exactly** as
   `stake ÷ combinations ÷ 10 × final dividend`. (The 18 outliers are QPL multi-combo hits
   where the reconstruction under-counted winning pairs, not counter-evidence.)

**Consequence: you are paid the final dividend regardless of when you bet, so early-price
value is not capturable.** The A/E ≈ 1.00 column against the final price is reality. The
odds layer remains the highest-value thing to build, but as a *sizing input* — market
concentration from the latest snapshot — never as a timing edge. Do not build selection
rules on drift.

---

## A5 — Should SARR score the barrier draw? **Settled: yes, refitted**

SARR carried a `draw` component from the day it was written: the parameter, the
multiplier, the `runner_sarr_component` row and a column on the Model Analysis
page. Nothing ever supplied a value, so it contributed exactly 0.0 to all 17,262
scored runners. The old dashboard DID score it
(`sarr_raceday.py:598`, `get_draw_score(...) * 0.3`), so the rebuild dropped a
live term rather than declining to add one.

**Restoring it verbatim was rejected.** Measured walk-forward over 306 held-out
races after 29 Mar 2026, the legacy term made rank correlation WORSE — rho
0.3735 against 0.3786 with no draw term at all. Three reasons, all measured:

1. **A fixed mid-place.** Legacy scored `mean(place) - 6.5`. Gates 13 and 14
   only exist in 14-runner fields, so a neutral wide gate collected field-size
   artefact rather than effect. Normalising BOTH axes by field size is the whole
   correction.
2. **Venue-only keying.** The effect is strongly distance-specific, and at
   ST 1000 it **reverses** — fitted slope −0.093 raw against a +0.114 global. A
   venue-only table averages that away and penalises the gate it should reward.
3. **An unfitted multiplier.** `0.3` was hand-chosen, carried in a comment
   reading `# conservative draw weight`. Legacy's OLS ran on eight factors, none
   of them the draw.

**What replaced it.** One slope of normalised finishing position on normalised
draw per `(venue, distance)`, shrunk toward the global slope by `n/(n+200)`,
scored centred so the term reorders a field rather than shifting it:

```
npos  = (place - 1) / (field_size - 1)      ndraw = (draw - 1) / (field_size - 1)
slope = regress(npos ~ ndraw) per cell, shrunk to global
score = slope * (ndraw - 0.5)               contribution = score * 1.5
```

| variant | Spearman rho | vs none | t | p |
|---|---|---|---|---|
| none (what shipped) | 0.3786 | +0.0000 | — | — |
| legacy (venue, fixed 6.5, w=0.3) | 0.3735 | −0.0051 | −0.38 | 0.7018 |
| slope, w=1.0 | 0.3962 | +0.0176 | +2.89 | 0.0041 |
| **slope, w=1.5** | **0.4003** | **+0.0217** | **+2.77** | **0.0059** |
| slope, w=2.0 | 0.3956 | +0.0171 | +1.89 | 0.0603 |

The sweep turns over at 1.5 rather than running to the edge, so the optimum is
interior and not a boundary artefact. `DRAW_MULTIPLIER` is named apart from the
eight fitted `WEIGHTS` deliberately: those came from one OLS that never saw a
draw term, and folding a ninth in beside them would misrepresent how it was
obtained. Refitting all nine together is the cleaner design and a real piece of
work; it is not something to do by accident.

Post-rebuild, `draw` is the **third-largest term by realised influence** —
mean |contribution| 0.0464, behind `fmrp` (0.1033) and `wpr` (0.0689), range
±0.157. Components still sum to the score on all 17,376 rows.

**It creates no betting edge, and must not be framed as one.** This makes SARR a
better DESCRIPTIVE rating of who ran well relative to the field they met. The
corrected model still sits well short of the market, and `model/backtest.py`
documents why that road is closed.

---

## Corrections to the handoff figures

Verified against the data; the bundle's estimates were close but low in two places.

| Claim in bundle | Measured |
|---|---|
| `pd.to_numeric` drops 66% of `lbw` | **79.1%** (16,938 / 21,423). Excluding 1,482 legitimate `-` winners, 77.5% of real margins |
| `horse_id` 100% NULL "since July 2026" | July 0%, June 54.6%, May 99.4%, **April 90%** — degradation starts in April |
| 94 `except: pass` in `dashboard.py` | **66** (of 351 except clauses); zero bare `except:` |
| 8 backtesters | **15** |
| four pace implementations | **three** distinct behaviours (see A2) |
| ET module "39 tests" (`02_built_code/README.md`) | **42** pass |

One undocumented finding: the 2026 scraper regression is **two** separate failures, not one.
The Chinese/detail-page path died outright in May (taking `horsename_zh`, `positions` and
`lbws` to zero); `horse_id` degrades on its own curve to zero by July. `running_positions`
and `sectiontimes` survive intact throughout, so pace inputs are unaffected — what is
actually lost is `lbws` (per-section margins) from May.

---

## Still open

| Item | Why it matters |
|---|---|
| **A1 — security** | The My Bets password is live in `dashboard.py:17770` on a public repo, alongside two account statements and a 1,078-row bet log. Deferred by decision; still live. |
| **B2 — odds pruning** | `prune_old_snapshots` is still called at `scrape_hkjc_live_odds.py:500` in the old repo. Every meeting that passes loses data permanently. Independent of this rebuild. |
| **Repo hosting** | GitHub writes are refused for this account — the git proxy 403s and the app integration cannot create repos or push. Needs GitHub reconnected before any of this reaches a remote. |

---

## Settled since

**C1 — where does Lab go?** The Claude Design export answers it: Model Analysis
is its own artboard, so the nav is eight items and Lab has a home. Built.

**C2 — the Trials `RESULT` column.** Empty at source, not merely unwired in the
interface: the trials scrape's own `result` field is blank on every row across
159 files. Finishing position derives from the last running position instead.

---

## The seven legacy logic modules — **discarded**

`decision_engine.py`, `betting_strategy.py`, `form_screener.py`,
`horse_cycle.py`, `backtest_model.py`, `calibration_harness.py` and
`train_gbm.py` — 6,806 lines in the old repo — are **not** ported.

The owner's instruction, verbatim: "Disregard all seven logic completely, those
are all vibe-coded without thorough consideration, and plenty of newly
implemented functions and features replaces them."

What replaces each, so nothing is lost by accident:

| Legacy module | Replaced by |
|---|---|
| `backtest_model.py`, `calibration_harness.py` | `model/backtest.py` — walk-forward calibration and value, split by date |
| `train_gbm.py` | nothing, deliberately. See below. |
| `decision_engine.py`, `betting_strategy.py` | nothing, deliberately. See below. |
| `form_screener.py` | `query/formguide.py` + `query/slices.py` + the Form Guide and Lookup pages |
| `horse_cycle.py` | `derive/et.py` (figure vs par with an effective sample size) and `model/sarr.py` |

**Why the betting and training modules have no replacement.** `model/backtest`
measured the thing all three depend on: over 596 walk-forward races there is no
edge against the closing market at any blend weight, and the return gets worse
as more disagreement is required. A staking engine, a ticket builder and a
gradient-boosted head all exist to exploit an edge; the edge is not there. If a
future fundamental stream beats the price on this harness, they become worth
writing — and the harness will say so.


## Odds come from HKJC's JSON endpoint, not from a browser

**2026-09-05.** `ingest/odds.py` drove a real Chromium through Playwright,
because the odds on `bet.hkjc.com` are rendered by JavaScript and no fetch of
that HTML can see them. Both halves of that sentence are still true. What was
missed is that the page is a single-page app, and the thing it renders from is
`info.cld.hkjc.com/graphql` — declared in the site's own
`/Config/GlobalConfig.js`. Reading that directly is the same data one step
earlier.

What it removed, in order of how much it mattered:

* **The cron line could finally be armed.** The deploy image carries no browser
  and never did — Playwright wants a ~400MB Chromium and roughly 512MB of RAM
  while it runs — so `*/15 ... scrape_odds` stayed commented out for a season
  and the capture happened only when the owner ran it on their PC by hand.
  `odds_snapshots` therefore held 2,014 rows across nine meetings, all of them
  rescued by the legacy import. The endpoint needs nothing the image does not
  already have.
* **A meeting is one request and under a second**, against ~11 page loads and
  ~30 seconds. That is what makes a minute-by-minute ladder affordable at all.
* **The stale-DOM guard is gone**, because there is no DOM. So is the
  bounding-box reconstruction of the quinella matrix — a triangular grid packed
  into a square table, rebuilt from cell rectangles. Pairs now arrive as
  `{"combString": "02,04", "oddsValue": "7.9"}`.

**What replaced the stale-DOM guard.** `raceMeetings(date:, venueCode:)` does
not answer "no such meeting". Measured against the live endpoint on 2026-09-04:
asking for 2026-09-08 ST returned the 2026-09-05 S1 simulcast card, and asking
for 2026-09-06 HV returned the same, both with nothing to say the filter had
been ignored. Storing either would file one meeting's prices under another's
race numbers in the one table nothing prunes. So the job asks HKJC which
meeting id it files this date and venue under, and refuses the whole capture if
any pool does not carry that id as a prefix. Two id formats have been observed
— `20260905S1` and `MTG_20260906_0001` — and neither is parsed, because the
`MTG_` form carries no venue and appeared on a meeting whose market was open,
so any rule inferred from the shape would have been wrong.

**The parse half did not change.** `parse_snapshot`, `snapshot_rows` and
`pair_rows` take the same payload dict they always did, which is why
`jobs/import_legacy_odds` reads the old on-disk cache unchanged and the 17
rescued meetings stay readable.

## The capture cadence follows the money, not the clock

**2026-09-05.** The schedule was every 15 minutes, 12:00–23:59, pricing only
*today's* meeting. Two things were wrong with that.

**It missed the overnight market entirely.** HKJC opens a market at 13:00 the
day *before* racing. The first race-day tick at 12:00 found a price that had
already been moving for 23 hours, and race 1 goes off at 12:30. The job now
looks at today's meeting first and falls through to tomorrow's.

**It sampled the only interesting window three times.** The owner's
observation, and it is the right one: the late money does not show until the
final five to ten minutes; drift before that is comparatively flat. So the
schedule became the dumbest line in the crontab — every minute, no hour
restriction — and the decision moved into the job, where the database can
answer "how far is this race from its off". See `CADENCE_MINUTES`: hourly the
day before, 15 minutes from three hours out, 5 from thirty minutes, and every
minute through the last ten and past the scheduled off. Past the off because a
delayed start is real and the price that settles the bet is the one at the
actual off.

A tick with nothing due costs 0.3 seconds and no network. Simulated against a
real Sha Tin card, 1,103 of 1,501 ticks over a meeting's 25-hour cycle answer
from the database alone.

**Pair odds run on their own, coarser ladder, and the reason is arithmetic.** A
14-runner field has 14 win prices and 182 pair prices, so pairs are 88% of the
rows. Measured on disk at 106 bytes a row, pairs on the win ladder would be
0.93 GB a season against a 1 GB volume that nothing ever deletes from. The two
ladders differ where it costs least — overnight, every three hours instead of
hourly, which is where nearly half the saving comes from — and are identical
where the money is. A quinella box priced five minutes out is the same bet.

*(Not so. Measured 28 Dec 2026: see "The pair pools end on the shut as well" at the end
of this file. The ladder stands; the tick that sees the shut now keeps the pairs.)*

As built: ~63,000 rows and ~6.7 MB per meeting, ~0.6 GB a season. One season
fits the volume; two do not. `docs/deploy.md` carries the `fly volumes extend`
command.

## The Race Day card reads the capture, not the card

**2026-09-05.** `runners.win_odds` is written by the results scrape and by
nothing else, so it is the STARTING price and it does not exist until the race
has been run. Every runner of the 2026-09-06 Sha Tin card had it NULL — 120 of
120 — which meant the Race Day page showed an empty price column, no market
rank, no de-vigged win percentage, no overround and no sparkline at exactly the
moment brief 01 says the page is for: twenty minutes before the off, with money
about to go down. Market concentration was right all along, because it reads
`odds_snapshots`; nothing else on the card did.

`query/model.blend_breakdown` had the same fault and it cost more. With no
prices the market stream has nothing to normalise, so the blend degraded to
pure SARR — and the fitted weight on the fundamental stream is 0.00, so a blend
with no market term is not a weaker answer, it is a different model.

Both now fill gaps from `query/market.live_prices`. They FILL rather than
overwrite: where a starting price exists the race is over and that price is the
final one, later than any snapshot, and it is what the models were fitted and
backtested against. `get_race` is untouched, so the Form Guide, Results and
every backtest keep asking what a run actually paid.

Place is the exception that proves the rule: `runners` has no place-odds column
at all, only the settled `place_dividend`, so a place price on the card always
comes from a capture. That is why the measured place/win ratio read as absent
for every race until now.

## The two live pages poll; the server tells them how often

**2026-09-05.** Capturing a price every minute is only worth doing if
something reads it every minute. Race Day and Model Analysis were snapshots
from page load — a card opened twenty minutes before the off showed the price
from twenty minutes before the off, which is the window brief 01 says the page
exists for.

Both now poll, and three things stop that costing anything.

**The server owns the interval.** Every reply carries `X-Poll-After`, computed
from the same ladder in `query/market.CADENCE_MINUTES` that the capture runs
on — half the capture interval for that race. Overnight that is thirty
minutes; inside the last ten minutes before the off it is fifteen seconds. The
ladder moved out of `jobs/scrape_odds` and into `query/market` for exactly this
reason: two copies would drift, and the failure would be silent — a page asking
hourly questions every thirty seconds, or a minute-by-minute market read once
an hour.

**A poll that finds nothing new never builds an answer.** The Race Day card is
36 KB and ~220ms to assemble: form, veterinary history, head-to-head, blackbook,
one query per runner. The poll that discovers it has not changed answers from
two indexed `max()` lookups in under a millisecond and sends no body — measured
end to end from the browser at 5ms including the round trip. `api/live.py`
holds it; `build` is passed as a callable precisely so the unchanged path can
decline to call it.

The ETag covers the latest odds capture AND the latest job run, so a re-scraped
card — a scratching, a going change — invalidates it too. Blackbook edits are
deliberately outside it: they are made by the person looking at the page, which
has already re-rendered locally by the time any poll returns.

**A hidden tab does not poll.** A card left open on another desktop overnight
would otherwise ask a few hundred pointless questions. It polls immediately on
becoming visible instead, which is both cheaper and fresher.

The page also now says WHEN the price on screen was true (`PRICED 17:52` beside
the concentration chip), and says so differently if a poll has failed. Without
that there is no way to tell a market that has not moved from a page that has
stopped listening, and those need different reactions twenty minutes before the
off.

## One machine, a bigger volume

**2026-09-05.** With the capture armed, the measured growth is ~0.6 GB a
season against a 1 GB volume that nothing ever deletes from. The question asked
was whether to add a second Fly machine for scraping.

No — and the reason is the one `fly.toml` already gives. A Fly volume attaches
to exactly one machine and the database is a file on it, so a second machine
has either no data or a diverging copy of it. Two SQLite files both taking
writes are irreconcilable within one meeting: the scraper writing odds the
dashboard cannot see, the dashboard settling bets the scraper does not know
about.

It would also not buy anything. Splitting off a scraper is worth it when the
scraper is heavy; this one is one HTTP request and 0.6 seconds, and ~73% of its
one-minute ticks never leave the machine. The constraint was disk, and disk is
a volume setting.

So the volume went from 1 GB to **5 GB** — in place, no restart, no downtime,
US$0.75/month against US$0.15. About eight seasons.

**The replica needed the same arithmetic done to it.** Litestream retention was
30 days. Retention holds a snapshot plus its WAL for the whole window, and a
snapshot is a compressed copy of the whole database — measured on the live
replica, 32 MB compresses to 12.5 MB, about 2.6×. At a season-end database of
~1 GB, a 30-day window would hold roughly 30 snapshots of ~400 MB: 12 GB,
against R2's 10 GB free tier. Cutting it to 7 days is ~2.8 GB and still
generous for what that replica is for, which is "the machine died, restore the
latest" rather than archaeology. The volume is the primary copy and it now has
room.


## A Saturday meeting is scraped on Saturday

**2026-09-07.** 2026-09-06 ST ran on the Saturday. By Monday morning every
page still showed the meeting before it, and four faults had to line up for
that — each of which would have been survivable alone.

**The results were not fetched on the day.** `date >= _today()` called the
meeting "not published yet" at 19:00, 22:45 and 23:45, hours after a card
whose last race went off at 17:55. The guard it enforces is real: asked about
a meeting that has not run, HKJC serves a page rather than answering 404, and
`_store_race` stamps the date we asked for onto whatever came back. But the
defence against that is `_is_same_meeting`, which compares the runners that
came back against the field the card declared and is independent of any clock.
The date rule is now a race-clock rule using the same settling allowance the
odds capture uses, so the post-race scrape runs on the evening of the meeting.

**Then it crashed.** Race 5 carried a fifteenth row: STAR FIGURE, place `WV`,
no saddlecloth number — a horse withdrawn before the start never carried one —
and it was not on the declared card either, so there was no number to recover.
`runners` is keyed on (race_date, race_no, horse_no); it went in as NULL and
raised `NOT NULL constraint failed`.

**And the crash took the meeting with it**, because all ten races were stored
in one transaction. Race 5 rolled back races 1 to 4 and the card finished the
night with 0 of 120 results. One transaction per race now.

**And the derive would have failed anyway.** Race 7's INVINCIBLE SHIELD was
withdrawn at the start (`WV-A`), so its running positions came back as `---`
and `parse_running_positions` raised — taking pace, ET, SARR and tags down for
the whole archive over one horse that did not run. A run of dashes is HKJC's
"not applicable", which the gear parser three functions below already knew.

## Sectionals moved and nothing said so

**2026-09-07.** Section times used to be a table inside the results page, and
`parse_sectional_table` read it from there. HKJC stopped putting them there.
Coverage: 151 of 151 runners on 2026-06-27, 152 of 153 on 2026-07-12 — then
**0 of 107 on 2026-07-15 and 0 of 120 on 2026-09-06**. Nothing raised and
nothing was logged. The parser looked for a header saying "sectional", did not
find one, and returned `{}`; every meeting for two months had no sectionals and
the only trace was a column quietly full of nulls.

They are still published, at `displaysectionaltime`, which wants the date the
other way round — `racedate=06/09/2026` where the results page wants
`racedate=2026/09/06`. Same site, same meeting, two formats.

A section time is the first time-shaped token in its cell. The cell reads
`7 3 22.33 11.15 11.18`: position, margin behind the leader, the section time,
then the 100m splits inside it. Reading it positionally would take the margin,
and margins are lengths — `2-3/4`, `N`, `SH` — that sometimes look like small
numbers. The check that says the right column was read is that the winner's
sections sum to the winning time: 24.13 + 22.33 + 22.13 = 68.59, and R1 was won
in 1:08.59. That is a test.

The results page is still tried first, so a meeting whose page still carries
the table costs no extra request.

## A card that is gone is not a card that failed

**2026-09-07.** HKJC takes the race card down once a meeting has been run. So
every post-race scrape warned about the racecard, that warning logged
`scrape_meeting:card` with `ok=0`, and the freshness strip showed `Card —` for
a meeting whose full field had been stored days earlier — a success displayed
permanently as a failure, which is the rule this project is built on read
backwards.

Nothing is claimed either way now when the card is gone and nothing was
declared. That leaves the last run which DID fetch a card standing, and "when
did the card last land" is what the strip is asking.

## A model with an opinion about most of the field has an opinion

**2026-09-13.** `blend_breakdown` blanked the FUND PROB column unless every
runner in the race was scored, so the blended column was the de-vigged market
at every weight and the page's one control did nothing. The reasoning was
sound — a softmax over part of a field is normalised against a denominator
missing terms — and the remedy was not, because the case is not an edge case.
SARR rates nothing with fewer than `sarr.MIN_PRIOR` (two) prior runs and a
card always carries debutants: **1,116 of the archive's 1,712 races, 65.2%,
hold at least one runner it will not score.** The page built to put a model
beside the market showed no model on two races in three, and said so in a
footer nobody had reason to read as "this is normal".

The denominator was the fixable part. The rated runners now share the market's
OWN total on that group rather than the whole 1.0 — `fundamental_probability`
takes a `mass` — and a runner SARR cannot rate falls through to its market
price, because `w·m + (1−w)·m` is `m` at every weight. The column sums to that
share, not to 100%, and the footer names the runners it does not cover —
without a reason, because a blank rank is either too little history or a card
nobody scored, and Race Day is the page that tells those apart. An unrated
runner is not a horse with no chance, which is what dropping it said, and not
the field average, which is a number nobody measured.

The de-vig still needs the whole book and still blanks without it: the
overround IS the gap between the book and 100%, so a book missing a runner has
a gap that is partly the missing runner. One of the two shortfalls was real.

**What this changed about the published figures.** The same requirement had
been silently selecting the fitting population — `fit_blend` could only use
races with a fully rated field, so the weight was chosen on 660 races and
applied to all of them. It now fits on all 1,617 races with a complete book
and reports both. THE ANSWER DOES NOT MOVE: the fitted weight is 0.00 on
either population, and on the wider one every positive weight is still worse
(2.0155 at w=0.00, 2.0242 at 0.10, 2.0543 at 0.32, 2.2482 at 1.00, over 535
test races). Tripling the evidence did not rescue the fundamental stream,
which is a stronger statement of the finding than the page could make before.

One number moved for a reason worth recording: `_log_loss` took the first row
with `place = 1`, and a dead heat has two. Reading the archive through
`runners` rather than through `runner_sarr` therefore moved the market's test
loss from 2.0466 to 2.0545 with no model change at all — a published constant
that depended on a join order. A dead heat now contributes the mean of its
winners' log likelihoods. Three of 1,712 races are dead heats and two fall
after the split, which is enough to move the fourth decimal.

## The speed map explained a blank with its own number

**2026-09-15.** `sarr.MIN_PRIOR` exists because three places each carried a
literal 2 and a page explaining a blank with a different threshold from the one
that caused it explains nothing. `3b67054` moved the rebuild, the evaluator and
the Race Day card onto the constant. It did not reach the speed map, which
carried the literal twice more — once in `jobs/project_card`, which decides who
gets a projection, and once in `query/speedmap`, which writes the sentence
saying why a horse did not.

Those two are not two statements of one rule; they are a rule and a claim about
it, in different files, agreeing only by coincidence. Moving the model's minimum
to three demonstrates what that bought: `project_card` would still have built a
profile from two runs and drawn the horse a bar, while SARR refused to rate the
same horse on Race Day — and `query/speedmap`, asked why a horse HAD no
projection, would have fallen through to `"no early-sectional history"`, naming
a scrape gap for a horse whose history is simply short. Two wrong answers and
neither visible.

Both now read `sarr.MIN_PRIOR`, so the reason on the page is generated from the
number that caused it: `f"fewer than {sarr.MIN_PRIOR} prior runs"`. Changing the
constant in `model/sarr.py` alone now moves the rebuild, the evaluator, the
projection job, its CLI default and both pages together — verified by changing
it to 3 and reading all five back.

The test that was supposed to catch this already named the speed map in its own
docstring and did not check it, which is how the literals survived the commit
that removed the others. It checks both now, including the CLI default, which is
the value that actually runs: `ops/crontab` calls `project_card --pending` and
never passes the flag.

## "Is the model behind?" is a question about the database, so `coverage` answers it

**2026-09-15.** A derived table survives a deploy. The volume is not rebuilt, so
shipping a changed model leaves every existing row written by the old one, and
every page goes on showing them without a word. Rebuilding one archive's
`runner_sarr` from `sarr-1.0` to `sarr-1.1` moved **99.8% of scores, 39.5% of
ranks and the top-rated horse in 19.5% of races** — and the only symptom was the
owner reporting that the ratings still looked wrong while every fix was
committed.

`derive_version` was already the cheap tell and nothing read it. The handover
carried the check as a command instead:

```
fly ssh console -a hkrd -C "python -c \"import sqlite3;print(sqlite3.connect('/data/hkrd.db')...\""
```

which is three levels of quoting, answers one table, and is exactly the shape of
instruction this project has learned not to hand the owner. It is now a section
of `jobs/coverage`, whose stated question — "is the dashboard missing data, or
is it broken?" — this is the third version of. One command, no nested quotes,
the same on the machine, the first PC and a laptop:

```
python -m hkrd.jobs.coverage --db /data/hkrd.db
```

Four decisions inside it:

- **The wanted version is imported, never copied.** `current_versions()` reads
  `DERIVE_VERSION` off the module that stamps the table. A constant duplicated
  into the survey would report every fresh row as stale the day a model moved.
- **Every generation present is listed, not the newest.** A table rebuilt for two
  meetings under a changed model and left alone for the rest is the case the
  column exists to make visible, and a "latest version" row would hide precisely
  that: the new rows read current and the archive is never mentioned.
- **Empty is not stale.** Nothing derived yet needs a first run; a generation
  behind needs a rebuild. Different remedies, so different words.
- **The rebuild command it prints carries the `--db` it was given.** A report read
  off the production machine and pasted back would otherwise rebuild whatever
  `HKRD_DB` points at wherever it was pasted, which is not the database the
  report described.

A stale table is also a gap in `gaps()`, because the rows are there and the
figures they carry are not the ones the code would produce.

## The reason a runner has no rating belongs to the rating, not to a page

**2026-09-15.** Model Analysis named the runners the blend could not rate and
said nothing about why, on the argument that a blank is two different things —
too little history, a RULE that fires on 65.2% of cards, or a card nobody
scored, a FAULT — and that a footer explaining every blank as the two-run rule
would be wrong on exactly the day the fault recurs. That argument was right
about the danger and wrong about the remedy. The fix is to say which of the two
it is, not to say neither.

It could not say which, because the rule lived in `query/raceday._unrated` and
the count it needs was eleven lines of SQL inside `build_card`. A page reaching
into another page's module for a fact is how two pages start disagreeing about
the same horse on the same day, and `query/raceday.py` was 568 of a 600-line cap
so neither piece could grow there. Options A and C of
`docs/proposal-raceday-split.md` were taken.

**`query/rating.py` owns one question:** what does the model know about this
runner, and if nothing, why. `unrated_reason` is the rule, moved unchanged.
`prior_run_counts` is one grouped query for the whole field — per runner it is a
scan apiece, which is the performance rule this project already wrote down.
Race Day, the blend footer and the SARR panel all read it.

**Two panels on one page were answering differently.** `model._unscored` feeds
the SARR panel's NOT SCORED line a few inches above the blend footer, and it
returned bare names. With the footer distinguishing the two kinds and the panel
not, the page called the same debutant "NOT SCORED" and "DEBUT" at once. Both
read `query/rating` now and the panel's line reads NOT RATED, which is what it
means.

**A runner the rebuild did not score has no `runner_sarr` row at all**, so the
LEFT JOIN both pages already do carries a NULL `n_prior` in exactly the case the
footer needs it. That is why the count is a query and not a column, and it is
the thing option B would fix.

**`query/meeting.py`** took `meeting_blackbook` and `meeting_summary` — 93 lines
that touch nothing `build_card` uses. The four helpers below them did not go
with them: `_days_between`, `_place_ratio_range`, `_pairs_meeting_again` and
`_swing_favours` are all called from `build_card` and belong to the card, so the
seam is narrower than the file's shape suggests. `query/raceday.py` is **447**.

**What was NOT done, deliberately.** `jobs/rebuild_sarr` counts prior runs at
`(race_date, race_no) < (today, this_race)` — an earlier race on the SAME day
counts — where the pages count `race_date < today`. No horse runs twice on one
card, so they agree on every row in the archive, and they are still two rules.
Reconciling them changes who the model scores, which is a model change and needs
a walk-forward check of its own; folding it into a page fix is how a rating
silently moves. `rating.PRIOR_RUN_RULE` records the page-side rule and the
discrepancy.

Checked in the browser on a nine-runner card carrying both kinds of blank: the
SARR panel reads `NOT RATED: GOLDEN SIXTY (NOT SCORED), FIRST TIMER (DEBUT)`,
the blend footer names the same two the same way, and a separate line says
`1 OF THOSE HAS 2 OR MORE PRIOR RUNS AND NO RATING — A FAULT RATHER THAN A RULE`.
Race Day shows NOT SCORED in red against that horse and DEBUT in grey against
the other, which is what it showed before and now what the other page shows too.

## `runner_sarr` records what the model declined, not only what it rated

**2026-09-15.** The table held a row per RATED runner, so "no row" meant four
different things: the runner had too little history, the model could not build
a profile, the card had not been scored, or the horse was scratched after it
was. A page reading it could not tell them apart, and one of the four is a fault
somebody can fix.

`rebuild_sarr` now writes a row for every runner it looked at. A runner it
declined gets `sarr` and `sarr_rank` NULL and `n_prior` filled, so the table is
a complete statement of what the model did with a card.

**NOTHING ABOUT THE RATINGS MOVED, and that was checked rather than asserted.**
One synthetic archive, rebuilt twice — once with the job as it was, once with
the job as it is, `model/sarr` identical in both arms so only the change under
test differs. **960 rated rows either way; the same keys; not one score, rank or
`n_prior` different.** 28 unrated rows were added. Races with no row at all went
**2 → 0**, which is the distinction the change exists to create.

**SIX READERS TOOK "THERE IS A ROW" FOR "IT WAS RATED", not the four the audit
in `docs/proposal-raceday-split.md` found.** A LEFT JOIN is safe either way — a
missing row and a NULL column read the same through `s.sarr` — so the exposure
is the inner joins and the non-SQL readers:

- `model/power.py` inner-joined to count the population a variant is measured
  over; without a guard it becomes the whole declared field.
- `query/model.py:sarr_breakdown` inner-joins and orders by `sarr_rank`, and
  **NULL sorts FIRST in SQLite** — unrated runners would have headed a table
  ordered by merit.
- `query/model.py:model_status` prints row counts on the freshness strip. It
  reports `rated` beside `rows` now, or the figure jumps 23% overnight and reads
  as 23% more model.
- `jobs/rebuild_sarr`'s own `skipped_*` counters stopped meaning skipped.
- **`model/evaluate.score`** — missed by a grep for `runner_sarr`, because it
  reads `score_runners`' return rather than the table. A NaN score there would
  have widened the population every variant is measured over, inside the one
  module built to detect that kind of drift. `score_runners` returns the
  declined runners as a third value, so the unpack fails loudly rather than
  quietly carrying them.
- **`jobs/derive_all`** sums the skip counters into the freshness strip.

`tests/test_sarr.py` fails if an inner join on `runner_sarr` is added without
`sarr IS NOT NULL` nearby. Verified by removing the guard from `model/power.py`
and watching it fail.

**WHAT THIS BOUGHT ON THE PAGE.** A race with no rows at all now means one
thing: nothing has scored this card. It used to also mean "the card was scored
and nothing in it could be rated", which is ordinary — a maiden field of
first-starters is exactly that. `rating.race_was_scored` reads it, and
`unrated_reason` takes `card_scored`, which outranks the runner's own history: a
debutant on an unscored card used to read DEBUT in grey, telling the reader
nothing was wrong on a card the model had never looked at. It reads CARD NOT
SCORED in red now, on Race Day and on Model Analysis.

**WHAT IT DID NOT BUY, against the proposal's own prediction.** The proposal
said B would leave one definition of the prior-run count. It leaves two.

- The fault the whole thread is about — a card nobody scored — is defined by the
  job's output being ABSENT, so there is no stored `n_prior` in precisely the
  case the count is needed. `rating.prior_run_counts` stays.
- `rebuild_sarr` counts prior runs at `(race_date, race_no) < (today,
  this_race)`, where an earlier race on the same day counts; the pages count
  `race_date < today`. Reading the stored count on one page and the computed one
  on another mixes two rules instead of removing one. Reconciling them changes
  who the model scores, which is still a model change and still wants its own
  walk-forward check.

One piece of dead code went with it: `rebuild_sarr` stamped
`sarr.DERIVE_VERSION if hasattr(...) else "sarr-1.0"`. The fallback has been
unreachable since `model/sarr` defined the constant, and a version stamp that
can silently be wrong is the thing `jobs/coverage` was just taught to check.

## The table asking whether the model beats the price was answering about a third of races

**2026-09-15.** `races_for_backtest` required a complete book, a recorded
winner, AND every runner rated. The first two are real requirements. The third
was not, and it had already been removed from `fit_blend` on 2026-09-13 for
exactly the reason it should have been removed here.

**"Every runner rated" means "no debutant declared".** SARR rates nothing with
fewer than `sarr.MIN_PRIOR` prior runs, so the condition is a property of the
CARD and not of the model — and **65.2% of the archive's 1,712 races fail it**.
The page built to answer whether the model beats the price was answering on the
third of races that happen to carry no newcomer, and presenting that as the
archive. The same selection, in `fit_blend`, had chosen the published weight on
660 races of 1,712.

**The complete book stays required.** The overround IS the gap between the book
and 100%, so a book missing a runner has a gap that is partly the missing
runner; the de-vig cannot be done without every price. Nothing equivalent is
true of the model. It has an opinion about the runners it rated and none about
the rest, and `blend` already carries that: `w·m + (1−w)·m` is `m`, so an
unrated runner falls through to its market price at every weight. Two rated
runners is the floor, because a softmax over one is 1.0 whatever the score —
`fit_blend` draws the line in the same place.

**THREE PLACES BUILT THE SAME STREAM AND THE ONE THAT BUILT IT DIFFERENTLY WAS
THE ONE THAT DROPPED THE RACES.** The Model Analysis footer, the weight fit and
the backtest each needed "the softmax, scaled to the market's own share of the
runners it rated". Two worked it out; `backtest._probabilities` called the plain
softmax and then required a full field so the scale would be right. It is
`blend.fundamental_for_race` now, called by all three, and a test asserts each
module uses it. On a fully rated field the share is 1.0 and the call is the
plain softmax, which is why every constant fitted before this survives.

**Measured on a synthetic archive seeded to the real debutant rate** — a
newcomer in about two races in three. The selection went from **60 races to
178, 2.97x**, and **66.3% of the widened set carries a runner SARR did not
rate** against the archive's own 65.2%. Every figure moved with it. The
absolute brier and log-loss figures from that run are not transferable — the
finishing order is random — so they are not recorded here; what transfers is
that the population roughly triples and that the arithmetic holds: an unrated
runner's blended probability equals its market price at every weight, and the
column still sums to 1.

**`MEASURED` was NOT guessed at.** Every figure in it was produced under the old
selection and can only be recomputed against the real archive. It carries a
`population` key saying so, `jobs/fit_backtest` regenerates the whole block
ready to paste, and the page prints the population in red above the published
value table — which sits directly under a live calibration computed on a
different set of races, and read as one table before.

---

## Blackbook — an entry ends when it is retired, and only then. **Settled**

The page carried two words for one outcome. `RETIRE` sat on every row, and
beside it `EXPIRED` appeared on rows nobody had touched, because
`promote_to_blackbook` stamped `expiry_date = today + 90 days` on every entry
it created. The Blackbook's own artboard — `web/design-source/Blackbook.dc.html`,
which the rebuild was ported from — has no expiry in it at all: four statuses,
`ALL / ACTIVE / WON OUT / RETIRED`. The concept was introduced by the rebuild
and never went back to the design.

The two were not merely redundant. They said different things about who
decided:

- **RETIRE** is a judgement. The thesis was tested and it failed, or the horse
  left, or the reason it was written no longer applies.
- **EXPIRED** is a clock. Ninety days after an entry was written it closed
  itself, whatever had or had not happened in between.

And the flag was a cache of a date nothing recomputed, so `query/blackbook`
derived `expired` on every read to stop the row disagreeing with the file —
which meant the derivation existed only in the one place that ran it. Race Day
and the Form Guide never did. **Both pages lit a horse's name in the book
colour on the mere existence of an entry**, so a horse booked in March, retired
in June, went on reading as a live thesis on every card after it. That is the
one thing the colour is supposed to mean.

**Decision: `expiry_date` becomes `closed_date`, and closing is always a
decision.**

`closed_date` is the day the decision was taken. It is what an archived card
needs to answer "was I watching this horse THAT day", which is a different
question from "am I watching it now" and the one real job the expiry date was
doing — without it, retiring a horse in December would rewrite every September
card to say the thesis had never been standing.

One rule, `_LIVE_AT_RACE_SQL`, now answers it for both bands and both pages:

```sql
b.added_date <= r.race_date
AND (b.status = 'active'
     OR coalesce(b.closed_date, date('now')) > r.race_date)
```

An entry closed on a day nobody recorded reads as closed **today**. That is the
only reading that satisfies both halves at once: it is certainly not live over
a card being looked at now, and over an archived card it does not erase a
thesis that was, as far as anything knows, standing at the time. Every close
from here on carries its date, so the fallback only ever covers entries retired
before there was a column to record it in.

**The migration drops the column and decides nothing on its way past**
(`store/connect._migrate_blackbook_close`):

| was | becomes |
|---|---|
| `active`, expiry passed | `active`. The clock is being removed; it does not get a last decision |
| `active`, expiry ahead | `active`, unchanged |
| `expired` | `active` — the clock was the only thing that ever wrote it |
| `retired` / `won_out` | **untouched.** Somebody decided these |

An earlier version of this migration read the lapsed dates one final time and
retired the entries behind them. Measured against the owner's book that was
**147 of 179 entries, 16 of them declared to run that evening** — a migration
taking a hundred and forty-seven decisions on behalf of the person whose book
it is, which is a larger version of the fault the change exists to fix. The
dates are not preserved because nothing is lost with them: an expiry was
`added_date` plus ninety days, and it is recomputable from a column that stays.

**Reopening takes a new thesis, and keeps the old one.** `REOPEN` already
existed and set the status back to `active`; what it had no way to record was
that the horse is worth following again *for a different reason*. Writing the
new reason into `blackbook.reasoning` types over the reason the horse was
booked for in the first place — which is the record of a thesis that failed,
and the most useful thing in the book. `blackbook_status_log` holds every
transition with the thesis as it stood at the time; `reasoning` is the head of
that list rather than a substitute for it. A new thesis is refused on a
*closure*, because that would be rewriting history rather than recording it.

The log is keyed on its own autoincrement id, like `bet_edits`, and not on
`(id, changed_at)`: retiring an entry and reopening it in the same second are
two decisions, and a composite key on a second-resolution timestamp silently
kept only the first.

---

## Blackbook — a thesis is a condition, not just a sentence. **Settled**

`docs/proposal-blackbook.md` §2.1, built. The complaint it answers: the module
*"really only functions as a reminder module for myself when manually screening
through races."*

It read that way because it was one. An entry said a horse would run better than
its form suggested, and almost always that claim came with circumstances — at a
trip, on a surface, from a draw. The prose said so and nothing could read it, so
**every run counted equally against the thesis**. A horse booked for 1200m and
beaten four times at 1650m looked like a failed idea. It is an untested one, and
those are different facts.

**The first attempt at this was already in the schema and was write-only.**
`pref_distance`, `pref_surface` and `pref_jockey` were filled by the legacy
import and read by nothing — the only two lines in the codebase that named them
were the two that wrote them. They migrate into `blackbook_trigger`, which is
read by the record, both bands and the Form Guide.

**No new data.** Every `kind` in `query/triggers.KINDS` is a column the archive
already holds and `query/slices.DIMENSIONS` already groups by, so a condition
means the same thing here as it does on Lookup, and nothing has to be derived,
scraped or guessed to check one.

**The record is reported both ways.** `runs_since` over every run, and
`runs_on_conditions` over the runs that asked the question. The difference
between them is itself the finding: a thesis that never gets its race is a
different problem from one that gets it and loses. An entry stating no
conditions is met by every run, which is what the whole book was before this,
and is the right default — a claim with no stated circumstances is a claim about
the horse.

**Three rules worth naming, each with a test that fails without it:**

- **NULL is a failure, not a pass.** A race whose distance was never scraped
  cannot be shown to be the 1200m the entry asked for. `query/gear` draws the
  same line: a NULL column is "this scrape did not carry it", never "there was
  none". Crediting an unknown would quietly hand a thesis runs it never had.
- **A list is comma-wrapped on both sides.** `',11,12,' LIKE '%,1,%'` is false;
  `'11,12' LIKE '%1%'` is true. Without the wrapping a horse drawn 1 satisfies
  "drawn 11 or 12", and every list condition silently widens to anything whose
  text appears inside it. Caught by mutating the SQL and watching the test go
  red — the first version of that test passed against the broken code.
- **Text compares case-folded and trimmed.** "Turf" typed into a form and
  "TURF" off the scrape are one condition. A trigger failing on capitalisation
  would be the worst kind of bug available here: silent, and the horse simply
  stops appearing.

**A condition nothing can evaluate is refused at the point it is written**
(`query/triggers.validate`), and the vocabulary is served from
`/api/blackbook/conditions` rather than copied into the page — a form offering
something the band cannot check would never match, and the book would look empty
rather than broken.

**Cost, measured** on a synthetic archive at the real one's size (1,712 races,
20,544 runners, 196 entries, two thirds of them carrying two conditions each):

| | |
|---|---|
| `list_entries` | 36.7 ms |
| `book_summary` | 23.6 ms |
| `tag_performance` | 24.0 ms |
| `declared_on` / `for_race` | 0.1 ms |

Against a 500 ms budget. The shape is pinned in `tests/test_performance.py`:
one `NOT EXISTS` per run whatever the number of conditions, one query for the
whole book's conditions rather than one per entry, and an index on
`blackbook_trigger(id)`.

**`query/blackbook.py` was split at 628 of the 600-line cap.** `for_race` and
`declared_on` moved to `query/blackbook_band.py` — the same seam `query/meeting`
was carved on. They are the only two functions in the module that take a DATE
rather than an entry, and the only ones that answer "as at that race" rather
than "as it stands". Both are re-exported from `query/blackbook`, because they
ARE the blackbook to every caller outside it and a split in that module is not a
reason for `query/raceday` to learn a second import path.

---

## The figure is lengths against the field, not time against par (et-v6.0). **Settled**

23 Nov 2026, at the owner's request after a review of the ET figure. Measured on
the production copy of 19 Nov (72,867 timed runs, Sep 2019 to Nov 2026), with
every par rebuilt walk-forward from the 24 months before each month.

**What the par figure was.** Within a race it ordered runners exactly by
finishing time, because every runner shares one par. Everything else it said was
one number per race — how fast that race was against par — and that number
carried the day's track speed (about a quarter of all figure variance was the
meeting alone, ±3 points from the 10th to the 90th percentile), the pace
(winners of Very Slow races averaged 100.9, of Neutral or Fast 105–106), the
going (yielding read about 4 points low, soft about 9), the rail (Happy Valley's
A course 2.5 below C+3) and class, which the par normalised away (a horse going
up one class lost 3.2 points for a raw time 0.4 slower).

**What each reading predicts.** Last three runs per horse, 4,032 races, how
often the measure ranks the winner above a beaten horse from the same race:

| | win | place |
|---|---|---|
| market, final odds | 76.5% | 74.7% |
| SARR | 69.6% | 68.9% |
| finishing position | 67.7% | 66.9% |
| lengths against the field | 67.5% | 66.8% |
| par figure + the day's track variant | 65.6% | 64.9% |
| **par figure, as shown** | **64.2%** | **63.9%** |
| the par figure's race-speed part alone | 51.1% | 51.2% |

The order held in every class, venue, surface and experience slice. Added to the
final odds in a conditional logit (train Sep 2021–Jul 2024, test Sep 2024–Nov
2026, 1,903 races) none of them adds anything, SARR included: |z| ≤ 1.1, test
log-likelihood unchanged within noise. The figure is for reading, as it always
was.

**The change.** `figure` = 100 + lengths ahead of the middle of the field
(`len_vs_race`), one point a length out to six either side and bending smoothly
toward 90 and 110 beyond, strictly increasing so a faster time never rates
worse. Every cap from six to fifteen lengths and no cap at all scored within
0.003 of one another, so the bend was chosen for reading. The par reading is
kept, unchanged, as `time_figure`; its confidence word describes the par and is
no longer printed against `figure`. `figure_display` reads
`104.0 (+4.0L vs mid-field of 12 · time +2.1L vs par, n=41)`.

**The Form Guide trend tint is gone.** Over 37,059 six-run windows a tint held to
the next start 45% of the time; a horse tinted up gave back 3.0 points next start
and one tinted down recovered 4.5; win rates against the odds were 1.06, 0.99 and
1.06. The sequence's shading now follows the new scale: 102 and over is a run
like a placed horse's (a third-placed horse's median is 102.3), under 98 is two
lengths or more behind the middle.

**After deploying**, run REBUILD ET once (Lab page, or `python -m
hkrd.jobs.rebuild_et`): until then the table holds et-v5.0 rows, whose `figure`
is the par reading, and `derive_version` says which a row is.

## The race messenger is a second presentation layer, beside `web/`

Asked for on 7 Dec 2026 (concept: `Claude outputs/2026-12-07-race-messenger-concept.md`
in the main checkout; setup and state: `docs/notify.md`). The dashboard sends the owner
messages on Telegram, and the question was where that sits in
`ingest → store → derive → query → api → web`.

**`notify/` is to a phone what `web/` is to a browser.** It reads what `query/` returns
and words it; it has no SQL and never imports `store/`. `notify/telegram` and
`notify/ntfy` are its transports, one HTTPS POST each through `requests`, which is
already a dependency. What is
worth saying is a question about the database, so the checks live in `query/alerts`.
`jobs/notify` is the only thing that joins them: it asks `query/`, has `notify/` word
the answer, and records each message in an outbox through `store/notify`, the only
writer.

**The outbox is what makes a minute-by-minute job safe.** Every message has a key and
goes out once (`INSERT ... ON CONFLICT DO NOTHING`), so a restart or a deploy mid-meeting
cannot send a burst. Every message also has an `expires_at`, so a message that could
not be sent in time is marked `expired` rather than sent late. A send that fails is
kept as `failed` with Telegram's answer and tried again on the next tick until it
expires: never silent.

**Telegram, not the tipping comp's WhatsApp bot.** That bot runs on an unofficial
client that can be banned, and a ban would take the comp's group posts down with it.
Your own WhatsApp number never notifies you of your own messages. Telegram is
official, free, and can deliver silently and edit in place, which the race-day
messages planned for later depend on.

**ntfy stands in when Telegram cannot be used** (7 Dec 2026: Telegram would not send
its sign-up SMS to the owner's mainland number). ntfy is a push-notification app
that needs no account and no phone number: the phone subscribes to a long random
topic, and the topic is the secret. It has no edits and no replies, which the later
race-day phases want, so Telegram stays the target and is used whenever both are
set. Only `notify/ntfy.py` and `notify/transport.py` know there are two channels.

**Phase 0 says only what is broken.** It checks for:
- a job that failed, or was killed mid-run;
- odds capture gone quiet near an off;
- results owed, or the card not looked for, as the Freshness strip reads them;
- no tips from the PC by 18:00 the day before.

On a race day it also sends one silent all-clear three hours before race 1, so that
hearing nothing means "all fine" and not "the messenger is dead".

**One bot in a group with topics, not a second bot** (10 Dec 2026). Asked for as "one
for updates, another for my inputs". A Telegram button answers only the bot that sent
it, so an inputs bot could never take the Banker, verdict, ✎ or 📓 taps, which are
most of what is sent back. A private group with Topics splits the streams instead,
each topic muted or loud on its own, with the same bot behind every button. It is
optional: `/setup` in the group turns it on, and `/setup private` turns it off.
`notify/topics` decides where a message kind goes; the group and its thread ids are
kept in `notify_prefs`. Two things change underneath:
- **The owner is known by who sent a message,** not by the chat it came from.
- **A sent message is named with its chat once it is not the private one.** The
  private chat keeps the bare numbers every earlier row was written with.

**Replays are links, not videos.** HKJC streams them, and Telegram plays only files
sent to it, so a ▶ opens HKJC's player. The addresses are the pages' own (`vocab.js`),
rebuilt in `query/replays`: nothing is fetched, stored or scraped.

**A replay link shows its address, through one open route** (11 Dec 2026). Telegram
asked "Open link?" on every hidden ▶. That prompt is its guard against a link's text
hiding where it goes, and no bot setting removes it. A link whose text is its address
opens at once, and HKJC's address is 250 characters, so `GET /v/<code>`
(`api/routes/replay`) forwards a short dashboard address to HKJC. It is the one route
that answers with a redirect rather than JSON, and the one prefix open past the site
password (`auth._OPEN_PREFIXES`). It reads nothing from the database and can reach only
an HKJC replay built from a validated date and number.

**Questions are parsed, not interpreted by a model** (11 Dec 2026). "Replay X vs Y",
"stats X" and "last run X on ST turf" are three shapes, a few dozen words of
conditions, and names matched against every horse on record. Reading any phrasing
would take a language model, and the owner had declined that spend for the tips
extractor, so it was not added unasked. A line counts as a question only if it reads
as one and names a horse, so a note typed without pressing reply is never answered as
a query.

## The day's track is not one number for the whole race (tempo-2.0). **Settled**

10 Dec 2026. `race_tempo` read every race against HKJC's standard for its course, trip and
class, scaled by the day's track speed: the median, over the day's races on the surface, of
winning time against standard. That one figure was applied to every section.

**It is not one number.** On 5,748 races (Sep 2019 to Dec 2026), each race's early time (to the
800m) and its last 400m were regressed on its day's speed read from the day's other races:

| Part of the race | Share of the day it carries |
|---|---|
| Early, to the 800m | 0.43 (se 0.05) |
| Last 400m | 1.53 (se 0.08) |

Going bites in a tiring finish. The courses were measured apart (HV 0.53, Sha Tin turf 0.38,
all-weather 0.35 early) and differ by no more than their noise, so one figure serves.

**What the single figure did.** Allowed the whole day, the early standard was over-allowed more
than twice over:
- On rain-affected ground 53% of races read Fast or Very Fast, against 29% on dry days.
  Yielding read 0.25 s/400 fast. Now it is 37% against 30%, and Yielding reads +0.01.
- Happy Valley this season (winning times +0.49% on standard, mostly in the finish) read 36%
  Fast or Very Fast, against 29% once corrected.

**Two more changes went in with it:**
- **A race no longer reads its own day.** Its winner was evidence about its own reading, and
  on a three-race all-weather afternoon a third of it.
- **A thin day reads the surface's last three meetings.** Before, a day needed three races on
  the surface, and 175 of 623 all-weather races had no correction at all.

`variant_source` and `early_allow` on the row say which was used and how much the early pace
was given. The bands are re-cut at the same percentiles as before (11.5 / 31 / 69 / 88.5), so a
band is as rare as it was.

**The cost.** After the change, the front/back split in the slowest-run fifth (habitual
front-runners against back-markers, win against price) is 1.46 rather than 1.55: inside the
noise.

**Deploy.** The release adds two columns. `rebuild_tempo` must run once over every date before
the readings change. The sim tables and shape fits read `race_tempo` and pick it up on their
next fit.

The study: `Claude outputs/2026-12-10-race-pace.md`, scripts in `claude/tools/pace-lab/`.

## The Form Guide reads the pace beside the form, and the reader chooses the pace

10 Dec 2026. Asked for the pace and the speed ladder on the Form Guide, so the form and the pace
are read together, framed so a reader can presume a pace and see which kind of horse it suits.

**Three claims, shown side by side and never merged:**
- **Where each runner should settle.** The shape model's prediction (`runner_shape`), its own
  habit where the model has no score. On 1,479 live runners the shape model named the third a
  horse settled in 59% of the time, the habit 52%, and the Speed Map ladder's first-call position
  was off by 2.39 places against the shape model's 2.25.
- **How likely each pace is.** From the field on paper, as the chance of Fast, Even or Slow.
  Tested walk-forward from 2021-22 on 4,404 races: right 42% of the time against 34% by chance,
  and each pace's average chance within 2.5 points of how often it came. A fast call of 45%+
  came true 47% of 628 times and a slow one 49% of 672 (base rates 32% and 30%); Even is never
  called that strongly. The page prints that record beside it.
- **What each third of the field has done under each pace.** Measured AFTER the fact on every
  race since 2019, at the final price, in both halves of the archive. In a slow race the front
  third placed 1.09× its price and the back third 0.91×. In a fast one it is 0.92× against 1.03×.

**The reader chooses the lens, race by race:**
- PROJECTED (the default before a race is run) weighs the three paces by the field's odds. It
  seldom marks anyone, because the odds are seldom far from the base rates.
- FAST, EVEN and SLOW presume a pace.
- AS RUN (the default once a race has a measured pace) reads it at the pace it was run at.

A choice holds for its race only: presuming a slow pace in race 7 does not carry it into race 8.

A third that placed 5% or more above or below its price under the lens is marked ▲ or ▼, on the
map and in the horse's STYLE cell.
A horse with no run on record can still be placed by the shape model, but no figures are read
onto it: the cells were measured on horses with a running habit to rank by.

**Measured and not built:**
- Whether a run the pace went against predicts the next start beyond the price. It does not:
  −0.0000 ± 0.0004 a race. The market already reads past pace.
- So a past run's pace luck is not drawn as a signal.

**Pieces:**
- `derive/pace_profile` (one definition of a horse's early and finishing habit);
- `model/pace_view` (pure);
- `store/pace_view` and table `pace_view_record`;
- `jobs/fit_pace_view` (04:30, after a meeting settles);
- `query/pace_view`, `GET /api/pacemap/{date}/{race}`;
- `web/assets/form-guide-pace.js` and `.css`.

The Form Guide header's projected band now comes from the same odds. Results keeps the old
leader count until it is retired.

**Deploy:** `rebuild_tempo` (all dates), then `fit_pace_view`, before the map has figures. Until
then it shows positions and says no record is fitted.

## The pace map draws the field bird's-eye: settled and at the home turn

11 Dec 2026. Brett found the thirds "quite 2 dimensional" and showed a sheet a racing contact
keeps for Happy Valley: each horse placed by where it settles and its lane. He drew 9 Dec races
1 and 2 from the race video to show how they actually ran.

**The picture replaces the thirds columns.** Two frames: SETTLED, the first timed mark at least
350 m from the start, and the HOME TURN, the mark 400 m from home. Across: lengths behind the
leader, the leader on the right. Up: rail, one off, wide. The pace odds, the lens and the
place-price marks stay as they were. A course the simulation has no tables for keeps the thirds.

**Each piece is the one the lane check chose** (`claude/tools/race-shape-lab`, 138 races scored
before the off, 25 Oct to 9 Dec, against 646 lanes HKJC's comments state):

| Settle lane method | Right row | Two rows off |
|---|---|---|
| Shape model's expected lane, rounded | 53% | 1% |
| Packed in threes: rail, one off, wide | 46% | 11% |
| Rounded, neighbours stepped out | 55% | 8% |
| Rounded, predicted leader on the rail | 51% | - |

- **Order:** the pace map's own settle order (shape model, else habit). Not a second ranking.
- **Lane:** the expected lane rounded. Packing draws more like a race and is wrong more often.
- **Spacing:** the median lengths behind the leader by rank in the real races the simulation
  already borrows its clocks from, for the course and trip under the lens's pace. Pace changes
  the spacing, not the order. HV 1200 at the first call: 9.1 / 8.3 / 7.4 L fast / even / slow.
- **Home turn order:** keeps the settled order and re-spaces it. The actual first call carried
  forward names the order 400 m out at 0.88 a race. A horse's habitual mid-race move adds nothing
  (-0.005 +/- 0.010), and over 73,484 archive runs the pace does not change how the order moves
  between the calls.
- **Home turn lanes:** Brett: horses from the back with energy save ground on the rail or go
  round for room. The archive agrees: of last-quarter settlers with a stated turn lane, 43% were
  on the rail and 35% wide, only 23% one off. The sim's steered races already choose round or
  through for each horse (AUC 0.66 / 0.64 against HKJC's comments on 255 live runs). A back-half
  horse the sim sends round by 0.10 more than through is drawn wide, and one sent through by 0.10
  more is drawn on the rail. Results on 695 stated turn lanes:

  | Turn lane rule | Right row | Rows off | Two rows off |
  |---|---|---|---|
  | Sim's choice, margin 0.10 | 55.5% | 0.508 | 6.3% |
  | Settled lane carried | 50.1% | 0.518 | 1.9% |

  Four margins were tried on those same lanes, so the gain is a little flattering.
- **AS RUN:** the race at its own gaps from each runner's sectional times. The templates use the
  same measure: their field lengths agree with it to 0.7% on 120 HV races. The official call is
  used where a time is missing. A faint ring marks where each horse was expected, and the lane is
  HKJC's where its comments state one, dashed where not. Drawing the calls on the average spacing
  made a tight race look spread: 9 Dec R1 was 6.7 L at 400 m, the 13th percentile of even-run
  HV 1200 races, whose median is 8.3 L.
- **The open rail:** each horse is drawn at its own most likely lane, so the picture is not one
  formation. When the horses expected in front all come from middle and wide draws, each is
  expected one off and the rail beside them is empty, which looked like a mistake on 13 Dec R2.
  Filling the rail (a horse drops a lane when nobody is level inside it) was tested:

  | Lane rule | Right row | Two rows off |
  |---|---|---|
  | Fill the rail (within 1.5 L) | 48% | 10% |
  | Rounded per horse | 53% | 1% |

  Filling the rail sends horses really caught wide to the rail, and on Brett's two drawn races the
  two rules tie (9 of 24). So the empty rail at the front is drawn and labelled OPEN: one of the
  leaders has to cross, or a horse drawn low holds it. Brett's whole-meeting reads, which HKJC's
  selection of notable lanes cannot bias, are what can settle it.
- **Blackbook colours:** a booked horse's chip is filled in its book's colour (the owner's teal
  and its states, the system's, both) through the same classes its name wears in the grid. The
  pace marks stay on the outline.

**Found on the way:** production's `runner_trip` holds no parsed lane after 19 Oct 2026, though
3,588 comments have arrived since. The fix that re-reads a meeting's trips when its comments land
late is `000f3b1` on `fix/trip-after-late-comments`, never merged. Until it is merged and
`rebuild_trip` runs, AS RUN shows no stated lanes for recent meetings. The shape model's lane and
cover habits, and the sim's tables, have read nothing since 19 Oct either.

**Pieces:**
- `model/race_shape` (pure);
- `store/pace_view.tables_as_of`, `course_templates` and `sim_runs`, which only read the sim's
  tables and runs;
- the `shape` block of `query/pace_view` and `/api/pacemap`;
- `web/assets/form-guide-shape.js`.

No new table and no job. The first request after a new set of tables unpacks them (133 ms); after
that a race takes 5 ms.

## HKJC's aerial stills are read for every horse's lane

11 Dec 2026. Brett found that since 2026/27 the results page carries an "Aerial Virtual Image"
for every race. It is one 800 x 1800 still of four bird's-eye panels: about 800 m out, 400 m
out, 210 m out and the finish, every horse a numbered blue disc. It is published about a week
after the meeting. The Aerial Virtual Replay beside it is a rendered MP4, not data. HKJC calls
the positions a third party's and warns that phones at the course can disturb them. Brett asked
for them to be read; Pillow was added to read the JPEG (pyproject, asked for).

**How a still is read** (`ingest/aerial`): blue discs found and touching ones split by k-means;
each panel's inner rail found as a thin bright line and fitted, so a bend measures like a
straight; a disc's distance to that curve; its saddle number read by pattern
(`ingest/aerial_digits`). Half-size stills (18 of 256) are scaled up first.

**How a disc is named** (`derive/aerial`): one assignment per panel on two costs, the disc's place
in the field against the runner's place by its sectional times at that point, and a clearly read
number. Order alone agrees with a clearly read number on only 54% of discs, because sectional
times do not separate horses running level, so the numbers matter most exactly where lanes do.

**Lanes:** counted out from the rail: on the rail at 32 px from the rail line, each lane out
36 px at Happy Valley and 32 px at Sha Tin. Measured from horses running level, the commonest
gap between them.

**Checks:**

| Check | Result |
|---|---|
| Numbers read, patterns learned before 1 Nov | 91% of 124 held-out discs right, 94 of 98 when the match is clear |
| Two 400 m panels read by eye (6 Dec ST R3, 2 Dec HV R1) | 24 of 24 horses on the right disc |
| Whole season backfilled on a copy | 256 of 257 stills (14 Nov R6 never published), 12,153 discs |
| HKJC's comment lanes against the aerial | 78% same row settled, 64% at the turn |

**What the aerial lanes settled about the race shape** (every horse, races scored before the off):

| Frame | Rule | Right row |
|---|---|---|
| Settled (800 m out, 1200 m races, 619 horses) | Rounded expected lane | 48.5% |
| | Packed in threes | 44.6% |
| | Fill the rail | 37.6% |
| Home turn (400 m out, 1,508 horses) | Turn rule | 44.8% |
| | Rounded | 39.0% |
| | Fill the rail | 34.8% |

So the open-rail marker stands. At 400 m out half the field is three wide or wider (rail 24%,
one off 24%, wide 52%), so the turn now reads the expected lane with cut-points learned on the
stills (1.57 and 2.0) before the round/through rule:

| Turn lane rule (583 horses after 22 Nov, cut-points learned before) | Right row | Two rows off |
|---|---|---|
| Recalibrated, then round/through | 53.5% | 19.6% |
| Turn rule as before | 46.7% | 12.7% |

Rows off is the same, 0.660. Where the field settles the same recalibration gained nothing, so
that frame keeps rounding. AS RUN takes the aerial lane wherever a panel is within 60 m of the
frame's mark (the 800 m panel for a 1200's settled frame, the 400/410 m panel for the turn), and
the comment's elsewhere.

**Pieces:**
- `ingest/aerial`, `ingest/aerial_digits` (patterns from `claude/tools/aerial-lab/build_digits.py`);
- `store/aerial` with tables `aerial_read` and `aerial_disc` (raw) and `aerial_position` (derived);
- `derive/aerial`;
- `jobs/scrape_aerial`, 04:40 nightly, with `--rederive` to rebuild positions from the stored discs;
- the AS RUN lanes in `query/pace_view`.

**Deploy:** the first nightly run reads the whole season, about 260 stills a second apart, so
run it once by hand after the deploy rather than wait.

## The race shape's lanes are learned from HKJC's aerial stills, five of them

11 Dec 2026. Brett asked for the lane model to learn from the aerial lanes, and for more lanes on
the map.

**Why.** The shape model's expected lane learns from the Comments on Running, which state a lane
when it was notable. It bunches near one off: at 400 m out, where half the field is three wide
or wider on the stills, it is 1.29 lanes off a runner.

**What.** `model/aerial_lane` has two small LightGBM models, one for the settled mark (the
800 m-out panel) and one for the home turn (400 m out). They learn from the stills' lane for
every runner. They read what every card already has before the off: the shape model's scores,
the draw as a share of the field, field size, venue and trip. The horse's own lane habits added
nothing (0.772 lanes off without, 0.774 with).

**Walk-forward by meeting** (`claude/tools/aerial-lab/lane_walkforward.py`, 2026/27, each meeting
from the eighth predicted from the meetings before it):

| Frame | Lanes off: comment-trained | Lanes off: aerial-trained | Right row: comment | Right row: aerial |
|---|---|---|---|---|
| Settled | 0.848 | 0.772 | 49.2% | 51.7% |
| Home turn | 1.294 | 0.939 | 49.8% | 59.7% |

A straight-line correction of the old lane did almost as well at the turn (0.964) and nothing
where the field settles (0.832).

**In production:**
- `jobs/scrape_aerial` fits both on every lane read so far, after any night that read a still
  (or with `--fit`), from the scores each runner had before its off.
- It needs eight meetings and 600 runners. Each fit stores its own walk-forward record
  (`aerial_lane_model`).
- `jobs/score_lanes`, called by `score_shape` every ten minutes, stores both lanes for every
  unrun scored runner in `runner_lane`, keyed on the fit and the scores it read. A refit or a
  re-score reaches the card at the next tick. No page loads LightGBM (gbm-SPEC section 6):
  `query/pace_view` reads the stored lanes, and the comment-trained lane and the round/through
  rule stand in where none is stored.
- The Sha Tin straight keeps the old lanes: there is no rail to count from.
- On a copy of the 10 Dec pull (live scores since 25 Oct, six meetings tested):

| Frame | Aerial-trained | Comment-trained |
|---|---|---|
| Settled | 0.78 lanes off, 52.7% right row | 0.86, 48.8% |
| Home turn | 0.86 lanes off, 59.1% right row | 1.20, 41.9% |

**Five lanes.** The map draws rail, one off, 3 wide, 4 wide and 5+ wide, 16 px a row: 134 px for
both frames side by side at 1,900 px. Rows are the rounded learned lane, and AS RUN draws the
stills' own lanes on the same five.

## A horse at the turn is drawn from where it settled (aerial-lane-2.0)

11 Dec 2026. Brett, on the five-lane map: horses at the back do not all go wide to finish. One
that settled on the rail looks to improve from within, usually with no choice, because it cannot
get out while the lane outside it has horses in it.

**Why.** The aerial-lane-1.0 turn model predicted the home turn on its own, from the card. It never
saw where the horse had settled, and it drew a lane as the median of its guesses. On 13 Dec race 6
it took the three horses drawn on the rail once settled (3, 10, 12) and moved all three out at the
turn, to one off or three wide. Across the season it drew 7% of runners on the rail at 400 m out, where the stills
have 23%.

**What the stills say** (2,009 runners with a lane at both 800 m and 400 m out):

| Third of the field at 800 m | Still on the rail at 400 m, if on it at 800 m |
|---|---|
| Front | 81% |
| Middle | 54% |
| Back | 43% |

- A back-third horse on the rail is within one lane of it at 400 m 72% of the time.
- A back-half horse on the rail with two horses alongside and wider stayed there 52% of the time
  (255 runs). With nobody outside it, 24% (33 runs). That is Brett's mechanism, measured.

**What changed.** `model/aerial_lane` (2.0) has two classifiers, each giving the chance of each of
the five lanes:

- `settle`: the lane at 800 m out, from the card.
- `move`: the lane at 400 m out, given the lane and place at 800 m out, venue, trip and field
  size. It is learned on the stills' own pairs.

The turn is the settled lane drawn, carried through the moves. The map draws each frame's most
likely lane, not the median. The median of a horse that either stays in or swings wide is one
off, where it seldom is.

**Walk-forward by meeting** (`claude/tools/aerial-lab`, 2026/27, from the eighth meeting):

| Frame | Right lane | Lanes off | Drawn rail/one off/3/4/5+ | Actual |
|---|---|---|---|---|
| Settled: most likely (2.0) | 44.0% | 0.81 | 31/43/18/3/6 | 31/34/21/8/7 |
| Settled: median (1.0) | 43.9% | 0.77 | 15/65/17/3/0 | |
| Turn: from the settled lane (2.0) | 36.6% | 1.10 | 25/26/20/8/20 | 23/23/21/13/19 |
| Turn: on its own (1.0) | 34.7% | 0.96 | 7/37/23/26/7 | |

- Back-half horses drawn settled on the rail stay on it at the turn 59% of the time, and one off
  35%.
- The chain is right more often and further out when wrong. It commits inside or out where the
  old model split the difference.

**Tried and not used:**
- Weighting every possible settled lane by its chance. It spreads the settled lane's doubt into
  the turn and sends back-markers wide again: the inside lanes split the inside chance, so the
  single likeliest lane lands outside.
- "Horses alongside and wider" as an input. It is real on the stills, but counted from the card's
  predicted lanes and places it added nothing (35.6% against 36.6%): who will be alongside whom is
  not known before the off.

**Where it is weaker.** Happy Valley 1000 m, whose settled frame is the turn: 47.9% right against
51.3% for 1.0, on 117 runners in six meetings. That is about three runners, inside the noise, so
every trip uses the one chain. Watch it as HV sprints accumulate.

**In production:**
- `runner_lane` gains `settle_probs` and `turn_probs`, the chance of each lane. The hover reads
  them as "if it settles on the rail: rail 31%, one off 33%, ...".
- `score_lanes` will not score from a fit of another version. It says so in the report, and the
  card keeps its lanes until `scrape_aerial --fit` stores a 2.0 fit.

---

## The draw at Happy Valley doubles a horse's chance, and the market already knows

First re-measurement from the owner's 25-26 Roster Audit Vault, per
`docs/vault-inventory.md` §3.3. The gate block was chosen first because gate is
assigned by random ballot: a deviation is track and pace bias, not horse
quality, which makes it the only block in the vault where a finding is close to
causal.

**The vault's arithmetic is right.** Re-run against `hkrd.db` over the vault's
own window (2025-09-07 → 2026-07-15), de-vigged per race, with the vault's own
definitions (place = finishing 1/2/3; ST/HV/ST AWT as separate courses):

| cell | vault Win A/E / IV | archive Win A/E / IV | n |
|---|---|---|---|
| HV gate 1 | 1.25 / 2.01 | 1.26 / 2.02 | 318 (vault 319) |
| HV gate 8 | 0.78 / 0.62 | 0.78 / 0.62 | 319 |
| HV gate 11 | 0.77 / 0.50 | 0.77 / 0.50 | 303 (vault 304) |
| HV gate 12 | 0.91 / 0.56 | 0.91 / 0.56 | 290 |
| ST gate 2 | 1.09 / 1.37 | 1.09 / 1.36 | 457 |
| ST gate 3 | 1.17 / 1.34 | 1.17 / 1.33 | 457 |
| ST gate 5 | 0.76 / 0.83 | 0.76 / 0.82 | 456 |
| ST gate 9 | 1.31 / 1.11 | 1.31 / 1.11 | 443 |
| ST AWT gate 3 | 1.89 / 2.24 | 1.89 / 2.23 | 84 |

Two independent pipelines over two databases agree to two decimals. Course
aggregates land at A/E 1.00 / 1.01 / 1.00, which is the de-vig working.

**The conclusion those figures support is much weaker than the figures look.**
Testing all 40 gate cells, three ways:

| what is being asked | cells clearing at 95% | expected by chance |
|---|---|---|
| Does this gate win at a different **rate** than its course? (IV, Wilson) | **8 of 40** | 2.0 |
| Does this gate beat the **price** to win? (A/E, Poisson) | 2 of 40 | 2.0 |
| Does this gate beat the **price** to place? (A/E) | **0 of 40** | 2.0 |

The frequency effect is real and large — eight cells at four times the chance
rate. The pricing effect is indistinguishable from noise on the win and absent
on the place. The gate matters enormously to who wins and not at all to whether
the bet is good.

HV gate 1 is the whole story in one row. It wins **17.3% [13.5%, 21.8%]**
against an HV baseline of 8.6% — an interval nowhere near baseline, on 318
runs. Its A/E is 1.26 **[0.93, 1.59]**, which contains 1.00. The rail at Happy
Valley roughly doubles a horse's chance of winning, and the market has that
priced. The same holds inverted at HV gates 8, 11 and 12 (IV 0.62, 0.50, 0.56,
every one clearing; A/E 0.78, 0.77, 0.91, not one of them clearing).

The two A/E cells that do clear are ST AWT gate 8 (0.34, n=84) and gate 12
(0.20, n=79) — the smallest samples on the board, both saying a gate loses
rather than that one wins. Against 2.0 expected by chance from 40 cells, they
are what chance looks like.

This is exactly the reading rule the vault's own methodology note writes down:
*high IV with A/E near 1 means a real effect the market has already priced in.*
The framework was right. What does not survive is reading the A/E column as an
edge.

**Decisions.**

- **Nothing is built for this.** `slices.DIMENSIONS` already has `draw`, and
  `pivot("draw", "venue")` reproduces the entire block. The honest outcome is a
  saved Lookup view, per the brief's §2.2.
- **No staking rule, and HV gate 1 in particular is not one.** `docs/start-here.md`
  §8 and the Model Analysis page already say the model does not beat the market;
  a gate that wins twice as often at a correct price does not change that. The
  temptation here is unusually strong because the IV is so large and so real.
- **Gate belongs on a page as a handicapping fact, not a value signal.** If it
  surfaces anywhere it should carry the IV, because that is the column with
  something in it, and its A/E beside it saying the price is fair.
- **Season phase is not needed to answer this**, so the phase dimension
  (`vault-inventory.md` M6) is not blocked behind it.

**One schema trap, found the hard way.** `races.course` is the *rail position*
(A, A+3, B, B+2, C, C+3, AWT), which is what the vault calls "rail" and what
`DIMENSIONS["course"]` exposes. Aliasing a computed venue/surface label as
`course` in a query silently binds `GROUP BY course` to the real column, so the
rows come back grouped by rail with a plausible-looking label attached, and
Happy Valley disappears into Sha Tin. Name the alias anything else.

## The race shape is drawn at HKJC's 780 m view, as a field, with the break in the early order

14 Dec 2026. Brett, on the 16 Dec Happy Valley card: the settled frame showed a line of horses one
off. Jockeys put a horse on the rail when it's free, a quick beginner gets in front of a rival
that usually settles in the same place, and the 780 m view shows the race best.

**Why the line.** The map drew each horse's single likeliest lane. Nothing in the model knew
whether the rail beside a horse was free. One off is the commonest lane at 780 m (Happy Valley
1650–1800: about 42% rail, 42% one off), and the model can't tell which mid-field horse finds the
rail. So each got a 25–33% chance of the rail, and none was drawn there.

The chances added up right: 4.0 on the rail per Happy Valley race, against 4.0 on the stills. The
picture didn't. Four or more horses in a row off the rail appeared in 83% of drawn races, against
24% on the stills.

What the stills show:
- A horse with the rail free beside it is on it 69% of the time at Happy Valley and 82% at Sha Tin.
- A one-off horse has a horse on the rail beside it 81% / 91% of the time.

**What changed.**

1. **All-weather stills (aerial-1.1).** HKJC draws the all-weather rail as a thick band. The 1.0
   reader skipped it and measured all 31 all-weather races from the next rail out, so every
   runner read three wide or wider. The band is now read as the rail. The nightly job re-reads an
   all-weather still read by 1.0. Turf reads are unchanged.
2. **The settled frame is 800 m from home** (`race_shape.marks`), where HKJC's first aerial view
   is and where the lane model learns. It used to be 1200 m out for 1600–1800 m races and 1600 m
   out for 2000–2200 m. 1000 m keeps the turn's mark.
3. **The field is drawn as a field (aerial-lane-3.0).** Front to back, in the expected order,
   each horse sits in its own likeliest lane, with two exceptions:
   - a horse drawn one off with neither of the two horses ahead on the rail takes the rail if its
     own chance of the rail is 20% or more;
   - the horse expected in front takes the rail whenever it's drawn one off. On the stills the
     horse in front is on the rail 64% of the time.

   The hover keeps each horse's own chances.
4. **Lane inputs** are draw, expected settle rank, field size, venue, trip and surface. The
   comment-trained scores made the settled lane worse (log loss 1.138 with them, 1.117 without).
5. **Break speed (shape-1.2).** The early model reads `derive/features`' esz5, its rank and gap
   in today's field, and how many quicker beginners are drawn inside.

**Measured, walk-forward.**

Rail-if-free (`claude/tools/aerial-lab/fill_lab.py`, every 2026/27 race with a still):

| | Right lane | Rail / one off / 3+ per race | 4+ off the rail in a row |
|---|---|---|---|
| HV stills | | 4.0 / 4.7 / 2.7 | 24% |
| HV, own likeliest lane | 50.3% | 3.5 / 5.7 / 2.2 | 83% |
| HV, rail if free | 49.0% | 4.8 / 4.4 / 2.2 | 25% |
| ST stills | | 4.2 / 4.3 / 2.9 | 25% |
| ST, own likeliest lane | 49.2% | 3.7 / 5.4 / 2.4 | 70% |
| ST, rail if free | 47.8% | 4.9 / 4.2 / 2.4 | 25% |

On the 603 runners scored live before the off, rail if free gets 47.3% right against 48.6% for each
horse's own lane, and 50.4% for the old comment-trained lane. The comment-trained lane is right more
often because it puts almost everyone on the rail or one off, which is where most horses are; it
draws no field. Four or more off the rail in a row: 36% of races, against 62% for each horse's own
lane (stills 21%).

Tried and not used: a learned formation, each lane given the two horses ahead and drawn as the
most likely sequence for the race. It matched the stills' shape on the larger sample (46.8%
right). On the data production holds it got only 39.0% right and could run away wide: one 13 Dec
race had five back-markers in a row five wide.

Break speed (fresh check fits for shape-1.1 and shape-1.2 on the same copy, trained to 2025 and
scored on 2026/27):
- First call off by 2.148 → 2.124 places on 3,275 runners: a 0.024 ± 0.008 gain per race (t 3.0),
  better in 60% of races.
- The lead model's log loss fell from 0.2121 to 0.2103.
- By 780 m out it no longer matters: rank correlation with the stills' order is 0.615 → 0.616.

Of two horses expected to settle together, the quicker beginner was in front at 780 m 61% of the
time. Who took the rail followed the gate: the inside-drawn horse in 76–79% of such pairs.

**In production.**
- `fit_shape` fits shape-1.2's check and card models at its next run (a new version means a new
  check fit, about 3.5 min here) and re-scores every card.
- `scrape_aerial` re-reads the all-weather stills and refits the lane models.
- `score_lanes` draws each field at the next tick.

## Horses run in rows, and a field drawn off the rail is read from its innermost horse

14 Dec 2026. Brett, with 9 Dec Happy Valley race 6's photo beside its aerial still: the map put
twelve horses at twelve places along the track, where a real field runs side by side. Kingdom
led on the rail with Happy Brethren alongside one out, then Navas G and Cloud Nine, and so on.

**Spacing.** Each predicted horse was placed at the average race's lengths for its rank, so no
two were level. The stills' along-track distance agrees with the sectional times (correlation
0.99 at Happy Valley, 45 px a length; 0.96 at Sha Tin, 31 px).

Gap to the horse directly ahead:
- In the same lane: a median 1.3 lengths, and alongside it 8% of the time.
- A lane in or out: 0.65 lengths, and within half a length 41% of the time.

A Happy Valley field of 11–12 runs in about 7.6 rows.

The map now builds rows front to back in the expected order. A horse joins the row of the horse
ahead when its lane is free in that row, and starts the next row when it isn't. Horses in a row
are 0.30 lengths apart and rows 1.59 lengths apart, and the field is stretched to the course and
trip's spread under the pace read.

Measured where horses run genuinely alongside (within a length of the row's front), the second
horse is 0.41 lengths back. At the map's scale a chip is a quarter of a length long, so 0.41
reads as a separate place; 0.30 reads as alongside.

On the stills' own order and lanes, horses land 0.38 lengths from where they were at Happy Valley
(0.40 when spaced by rank) and 0.51 at Sha Tin (0.67). `claude/tools/aerial-lab/rows_*.py`.

**Reader offset (aerial-1.1 derive).** On 9 Dec race 6 the 780 m panel drew the whole field 15 px
off the rail. The rail row sat 43–52 px from the rail line, so the fixed RAIL_PX read Kingdom and
Bullish Nova one off and Happy Brethren three wide.

On the packed panels (780 and 410 m out) the innermost disc is within 40 px of the rail line on
93% / 89% of stills. Where it is further out but short of a lane, the panel is now measured from
it. Re-derived across the season, the rail share at 780 m goes from 35.4% to 36.0% and at 410 m
from 27.2% to 28.4%. 9 Dec race 6 reads as the photo does.

The lane models refitted on the re-derived stills: settled 47.9% right (49.0% for each horse's own
lane), turn 40.2% against 38.4% for the comment-trained lane. Production re-derives with
`scrape_aerial --rederive`.

## A pool that spans races is stored as itself, under the race it ended on

25 Dec 2026. `ingest/dividends` matched a pool's label from its start. HKJC numbers a pool that
spans races ("2ND DOUBLE", "1ST TREBLE", "3RD DOUBLE TRIO", "1ST SIX UP"), so none of those was a
label it knew. The labelled row, the main dividend, was skipped, and the rows under it went to the
pool above.

**What that left**, on that day's copy of production:
- 4,971 of the 9,897 `QTT` rows were not Quartets, 272 of the 915 `TBL` rows were not trebles, and
  6 `TRIO` rows were doubles.
- No double had its main dividend: 4,368 races over 510 meetings.
- Five Quartets were missing altogether. HKJC declares to the part of a $10 unit that was held and
  prints "226,778.10/$1.0", which the amount pattern refused.

**What is stored now.** `DBL`, `TBL`, `DT`, `TT` and `SIXUP`, each under the race it ended on, with
`kind` saying `main`, `consolation` or `bonus`. A column and not a second code, because it is one
pool: a ticket is settled by looking its combination up, and either kind pays it. HKJC's own feed
has it the same way (Winning, Consolation, 6WinBonus). Amounts are per $10 whatever HKJC declared.

**Main or consolation is read from the race, not the row's place in the table.** The consolation of
a double or treble has the second horse in the last leg. A dead heat for first in any leg makes two
main dividends, and 24 of the misfiled rows were those. In a Six Up the row under the label is the
main dividend, a first or second in every leg, and the rows after it are the bonus.

**A label it does not know** closes the pool above, and the scrape's warnings name it.

**A void race** still settles the pools that end on it: 14 Nov 2026 race 6 paid `12/F`. So `nightly`
counts a race as paid by its WIN dividend and not by any row, or an abandoned race would look like
one waiting for its result.

**Checked** against HKJC's feed for five meetings, 827 dividends, and against every row production
held for 24 meetings from 2019 to 2026, 2,572 of them. No difference in pool, kind or amount.

**Deploy.** The release adds `dividends.kind`. Nothing stored moves until `jobs/repair_dividends` is
run, once, by hand and away from race time:

```bash
python -m hkrd.jobs.repair_dividends --db /data/hkrd.db                  # what is wrong
python -m hkrd.jobs.repair_dividends --db /data/hkrd.db --fix            # refile: no requests
python -m hkrd.jobs.repair_dividends --db /data/hkrd.db --fix --fetch    # read what never was
```

The refiling is under a second. The fetch is one request a meeting, 636 for the whole archive, and
can be stopped and run again. It brings the 126 meetings with no dividends at all along with the
main ones.

## The pair pools end on the shut as well

28 Dec 2026. Quinella and quinella-place prices were kept every five minutes near the off, against
every minute for win and place. The tick that saw HKJC shut a pool kept the win and place prices, and
since 17 Dec the settled turnover. It threw the pair prices away unless it happened to be a pair tick.

**What that cost**, on production's copy of 28 Dec:
- On 26 Dec the last pair price was one to four minutes older than the shut in ten races of eleven.
  On average 35% of the quinella-place pool and 41% of the quinella pool came in after it.
- Over the season, the last price held for the pair that won was a median 23% away from the quinella
  dividend (285 races) and 18% away for quinella place (852 pairs).
- In the 22 races where a pair tick did fall on the shut it was 1.3% and 0.9% away, which is HKJC's
  own rounding. So the price on the shut is the one a ticket is paid at.

The ladder was set on 5 Sep on the view that "a quinella box priced five minutes out is the same bet".
It is not: nearly half the pool can arrive in that time.

**What changed.** The tick that records a close keeps the pair prices from the same reply, in the same
transaction as the close. The ladder itself has not moved.

- **No new request.** The reply always carried them. Replayed a minute at a time over 26 Dec, old code
  and new make the same 219 price requests. The old code gives back that day's real gaps; the new one
  has pair prices on the shut in all eleven races.
- **4% more pair rows,** 1,668 for that meeting, or about 16 MB a season.
- **A blank matrix is not kept.** `pools.latest_pair_odds` reads the last capture alone, so a blank one
  kept last would hide every real price before it. The run says so in its notes instead.
- **If the pair prices cannot be written the close is not recorded,** and the next tick tries both again.

**Not changed:** the last price somebody could still have bet on is up to five minutes old, as before.
`query/suggest` reads five minutes out on purpose. A pair price every minute of the last five would add
about 18% more pair rows.

## Halfway between the model and the price, on Race Day

28 Dec 2026, asked for by the owner. He decides before the late money and uses the price to check
whether his own view is on point or far off. The final price is the best forecast there is and does
not exist yet at that hour: half an hour out about a seventh of the win pool is in.

**What was measured** (`python -m hkrd.jobs.fit_halfway`, 254 races, 1 Oct to 26 Dec). Win log loss
and the places' Brier score, lower is better:

| Before the off | Win: price | model | mixed | Places: pool | model | mixed |
|---|--:|--:|--:|--:|--:|--:|
| 12 hours | 2.266 | 2.261 | **2.235** | 0.1646 | 0.1628 | **0.1609** |
| 1 hour | 2.243 | 2.261 | **2.222** | 0.1621 | 0.1628 | **0.1602** |
| 30 minutes | 2.244 | 2.261 | **2.223** | 0.1620 | 0.1628 | **0.1601** |
| 10 minutes | 2.229 | 2.261 | **2.210** | 0.1625 | 0.1628 | **0.1601** |
| 3 minutes | 2.226 | 2.261 | **2.210** | 0.1607 | 0.1628 | **0.1593** |

The places are firm, the win less so. In the study before this (259 races, the model's first scores)
the win gain over the price alone was t -2.1 at twelve hours and -1.4 at one hour, the places' t -3.5
and -2.0, and in November the win went the other way. It is one season. Score it again on races from
29 Dec (`--since 2026-12-29`) before leaning on it harder.

**What the page shows.** Two columns and a section in the detail panel.
- **HALFWAY**: MODEL% and WIN% averaged, with the place chance (the place pool and the model) under
  it. Inside the last ten minutes the model's share drops to a third, which is what the season says.
- **LIKELY**: where the price tends to finish, and the range eight in ten ended inside. Its median
  miss is 31%, against 49% for the price on the board.

**This does not reopen `model/blend.py`.** That fits a rating against the CLOSING price and gives it no
weight. The model gets none there either: mixed into the last price before the shut it adds nothing.

**Choices worth knowing.**
- **The price's own capture time sets the rule, not the clock on the wall**, so a stale price is never
  read as a late one and the page's ETag stays honest.
- **After the off the check keeps what it said before the late money**, dimmed and stamped with its
  time. It is the one figure on the card that does not read the latest capture, on purpose: rewritten
  by the final price it could never be held against the result.
- **An empty pool is refused.** Under $50,000 nothing is shown. Under $175,000, thinner than any race
  measured, it is shown and marked THIN.
- **A horse whose only wins are on the all-weather is marked on turf**, because there the model is
  known to be too high and the price is right (21 Dec study: 136 expected to place, 90 did).
- **Never coloured, and neither column is a tip.** Everybody is paid the final dividend, so knowing
  where a price is going is not an edge.

**The evening before** the page has no price, because unattended capture still starts at midnight. The
card says to click ODDS, which reads that meeting on demand.

## The place half of the halfway check reads the win price too

29 Dec 2026, on the morning of the check's first race day. COUNTRY PRIDE (Happy Valley race 5) went from
1.4 to 1.0 in the place pool between 08:00 and 09:00 with its win price still 4.1. The pool had grown from
$270,149 at 06:00 to $374,860. HALFWAY's place figure followed it from 56% to 71%, while the win price and
the model both said about 52%.

**It has happened before, and it does not last.** Over the 254 races, 28 horses had an early place pool 25
points or more above what their win price implied. The pool gave them 69% and the check 54%, and 12 placed
(43%). By three minutes out the pool itself was back to 46%.

**What changed.** The market's half for a place is the place pool's chance and the one the win price implies
(Harville-Henery), averaged. The model's half is as it was, and nothing is fitted. The same 28 horses would
have been given 46%. The places' Brier score, lower is better:

| Before the off | Place pool | Win price | Model | Mixed, 28 Dec | Mixed now |
|---|--:|--:|--:|--:|--:|
| 12 hours | 0.1646 | 0.1632 | 0.1628 | 0.1609 | **0.1606** |
| 1 hour | 0.1621 | 0.1616 | 0.1628 | 0.1602 | **0.1600** |
| 30 minutes | 0.1620 | 0.1615 | 0.1628 | 0.1601 | **0.1599** |
| 10 minutes | 0.1625 | 0.1613 | 0.1628 | 0.1601 | **0.1591** |
| 3 minutes | 0.1607 | 0.1608 | 0.1628 | 0.1593 | **0.1590** |

It is better at all eight moments and in all three months, and by very little: t -0.9 to -1.9 by race. The
reason for it is the horses above, not the average.

- **The house rule still stands: read the pool that pays the bet.** `query/pools`, the bet entry and the
  tickets are unchanged. This check is for the hours when that pool is small enough for one bet to turn over.
- **Where the two are 12 points or more apart, the detail panel names both.** Until half an
  hour out 42 to 105 of the 254 races had such a runner, depending on the hour; at ten minutes out 216 did.
  Why the pools part then has not been looked into.
  - The 265 runners whose place pool stood above their win price were given 41%, and 42% placed (the pool
    said 54%, the win price 32%).
  - The 99 whose place pool stood below it placed 59%, which is what the win price said. The check gave
    them 49%, so it is still too low on a short-priced horse whose place price is long.
- **Where no place price was captured, the place is read from the win price and says so.** It was blank.

## The desk is for a few strikes a day, and the ticket moves behind a click

30 Dec 2026. The desk's first box was the multi and every horse opened onto a quinella ticket with four
partners. The owner asked for one place bet a day, then for a few strikes with win, place and quinella place in
portions, and that evening, with the season replayed, for "three yeses, no roll". `docs/strikes.md` has the
measurements and the rule.

- **A strike needs the owner's note, the model's top three and the owner's yes.** Main horses with the note placed 80
  times where the price expected 58.5, the ones without 75 against 80, and noted horses that were passed over ran to
  their price. The model's cut makes it steadier and not richer.
- **The note is asked for by name, never by tier.** A fresh trial note outranks the entry under it in `book_tier`, so
  the tier hides one; `evidence()` says `noted`: in the book, off a race or a trial, or a run note.
- **Everything closes with the first race.** `day_list` and `day_stake` keep it, so a later score, a change of mind or a
  winner cannot move a strike except by the rule.
- **The roll is there and starts off.** Every share of the last strike's profit came out behind the same stake each
  time, and a running total gave the gain back.
- **Dividends come in during the meeting,** four pools of them, because the roll needs them. `jobs/nightly` now
  tells those from the full table.
- **The record starts on 1 Jan 2027.** The 57 strikes the rule was tried on are quoted beside it, not counted.
- **Kelvin's book keeps the multi and the open ticket.**

## The horses to decide on are the top of the Briefing, and the Desk is built around them

30 Dec 2026. The owner found the Desk unintuitive and asked for it on the Briefing, "so I can go through them as soon as
analysis has been made". Before a horse was reached the Desk showed two paragraphs, twelve loose chips and a settings bar;
the note a bet rests on was two taps away; and the bets appeared at the top while the deciding went on at the bottom.

- **One section, two pages.** `picks.js` draws the list and the bets on the Briefing and on the Desk from one answer
  (`/api/tickets/{date}/day`), so they cannot disagree. The Briefing shows six and folds; the Desk shows all.
- **The note is on the row and the answer is beside it.** YES and NO where TAKE and PASS were; how sure on the row once it
  is a yes; the reason, the taps, the ticket and the record one tap down.
- **Likeliest winner first,** the order the bets are picked in, so the two highest yeses are the bets.
- **An answer does not move the list,** and a no given on an earlier visit is one line.
- **After race 1 the bets are what is left:** across the page with what they paid, the list folded and without buttons.
- **It stays behind the Bets password.** The Briefing does not, and other people read it: without the password it shows
  one line with a way in. It is a read of its own, so the Briefing never waits for it.
- **The bankers' record by fact is folded.** Its marks could not be told from noise (20 Nov).

## The gate this season stands beside the usual, and moves nothing

31 Dec 2026. The owner thought the gate had stopped deciding races this season. Measured on 6,108 races he was right about
Happy Valley and nowhere else, so every race's Race Shape panel now shows its track's season beside its usual.

- **The measure is head to head, not winners.** Of two horses drawn six or more gates apart, how often the inside one
  finished in front. Gates are drawn by lot, so it needs no allowance for ability, and it reads every finisher: winners alone
  need 2.8 times the races at Happy Valley, and 5.5 times on Sha Tin's turf, to show the same effect.
- **By track, not by trip.** A season holds 140 races at Happy Valley by the new year and 43 at its 1650 m. The trip's own
  share is quoted once it has 40.
- **The words were set before they were shown.** Six past seasons replayed: a gap of three standard errors never came up by
  chance and is said plainly; two came up in 5 of 24 track-seasons and is a "maybe"; under 40 races nothing is said.
- **It is not a weight.** v2 is unchanged. Seven ways of learning the gate's weight from earlier races predicted the next ones no
  better, so the table is context for a reader and the panel says so.
- **The straight is kept apart,** and says low and high rather than inside and wide: its low gates are the far side.
- **A past season's race shows no table.** The record is one season to date; on an older race "this season" would be wrong.

## The phone asks once, the evening before

31 Dec 2026. The rule of 8 December was that every race is answered before the off, Banker or Pass, and a race that was not
was asked about at T-15. It asked 68 times and got 5 answers, on evenings with 45 messages and 34 buzzes, while the strikes
count only a YES given before race 1. Asked which of nine jobs to build first, the owner chose this one.

- **One list, not a question a race.** His horses in the model's top three, YES and NO on each: 5 to 13 a meeting since
  October, about 9 on average.
- **Nine o'clock the night before, because the list is settled by then.** The horses in the model's top three when the card
  was first rated were still there at the off 96 times in 100.
- **It is the Briefing's list and the Briefing's write.** A second list or a second way to save an answer would one day
  disagree with the first.
- **One buzz at nine.** The eve overview gives up its own.
- **The keyboard never moves.** How sure he is was asked under each YES in the first version; the row that came and went
  moved the next horse's button from under the thumb, so it stays on the page.
- **A banker is offered on a race call and never asked for.** `notify_race_answer` keeps its five rows and is not written.
- **One reminder, on race morning, only when nothing at all was answered.** A NO to one horse is an answer.

## Five faults from the audit

31 Dec 2026. Each was a figure or a button that was wrong while everything around it looked right.

- **A row asks how wide its pane is, not its window.** The Form Guide's pen and replay were pushed off every run by a panel that
  took 296 pixels the row did not know about. What gives way, and in what order, is written down: the gear, then the trip tags,
  the first tag last of all, and never the two things you press.
- **One rule for which runs count for an entry,** `blackbook_origin.RUNS_SINCE`. There were three copies, and the one that was put
  right in September was not the one the money read.
- **New words on a note are still a new date, and the old words are kept.** The alternative, keeping the first date whatever is
  written over it, would let a note rewritten after a race stand as if it had been written before. Each race reads the version that
  stood at its own off.
- **A trial batch is a date, a course and a number, in the table's key.** Most readers already asked for the course; the ones that
  forgot were wrong in silence. In the key, there is nothing to forget.
- **HKJC's word for a race it called off is stored, not inferred.** Three places already guessed it from what was missing, each its
  own way and none at the time. Race 6 of 14 November was abandoned, not void as the audit read it; the page it came from says so.

## One answer to who leads

31 Dec 2026. The audit counted "who leads" answered four ways. The owner had not known there was more than one, asked what
they were, and chose one answer. There were three: a habit label (August), the Speed Map's fixed formula (September) and the
pace model (October), which the race simulation runs on. The pace model beat the formula the day it was built, and replacing
the ladder was left as "a separate decision" (racesim-SPEC §13.10) that no record shows was ever put to him.

- **The pace model is the answer, read in one place** (`query/lead`): the Speed Map, the Briefing and Telegram's evening
  message now read what the Form Guide, the Desk and the simulation already did. Over 148 races to 29 December its first
  choice led 41% of the time and the formula's 28%; they named different horses in 61% of them, and in 7 of the next card's 11.
- **The likeliest leader settles first.** The pace model fits who leads and where each horse sits apart, and in 52 of 209
  races they had different horses in front, which would have been two answers again. The leader goes first and the rest by
  position, on the Speed Map and the Form Guide, as the simulation already did: 16 led against 10 where they differed.
- **The simulation's own LEADS column is gone.** It counted the runs each horse led, after slow starts, and named another
  horse than the pace model in 1 race in 20.
- **It leaves nobody out.** The formula had no answer for 385 of 2,732 runners since 21 October, a horse with fewer than two
  runs among them; the pace model reads its trial and its gate.
- **A leader is called clear at an even chance or better.** Those were rated 63% on average and led 61% of the time, 41 races
  of 197. Below that the page says "likeliest" and prints the chance. It takes the place of "the only habitual leader" as a reason to read a
  race, and is not a reason to back anything: they won 8 where the price expected 5.0, which 41 races cannot tell from luck.
- **The habit stays, as history.** The style chips are how a horse has run before, the ladder's column is headed USUALLY, and
  the model's flag reads "only usual leader".
- **An older card is not given the formula's answer.** Before 25 October the ladder shows the gate, the habit and the early
  speed, and says the pace model had not started.
- **The formula is still written** (`derive/settle`, `runner_projection.settle`), because the pace model's nightly record is
  kept against it. Model Analysis calls it the old formula. No page shows it.
