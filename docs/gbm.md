# The fundamental model (gbm) — what was built, what differs from the spec, and why

Phase 1 of `claude/handover/gbm-SPEC.md`, built on branch `gbm` from 29 Sep 2026. The spec
and the lab (`claude/tools/model-lab/`) are the reference; this file records only where the
build departs from them or had to decide something they left open.

## Where it lives

| Step | Code | Checked by |
|---|---|---|
| Inputs | `derive/features.py`, `store/gbm.load_runs`, `store/asof.cut_copy` | equal to the lab bit for bit (given its row order); §14.2 audit: 6 meetings, 691 runners, 85/85 |
| Model | `model/gbm.py`, `model/gbm_record.py` | the lab's predictions bit for bit on the lab's inputs |
| Fit | `jobs/fit_gbm.py` → `gbm_models` | §8 on the PC archive: pooled R² 0.1255 (0.126), every season within 0.0016 |
| Replay | `jobs/replay_gbm.py` | §14.2 on Fly's copy: 0.1417 / 0.1404 (0.145 / 0.143), top three 29 (29), top pick 14 (16) |
| Scoring | `jobs/score_gbm.py` → `runner_gbm`; hooks in `jobs/nightly`, `jobs/project_card`, `jobs/raceday_card` | tests/test_gbm.py, tests/test_raceday_card.py |

Re-run the replay after any change to the inputs or the model:
`python -m hkrd.jobs.replay_gbm --db <a copy of Fly's database>`. Never run `fit_gbm` against a
database you want to keep unchanged: it writes `gbm_models`.

## Decisions and departures

**Tied prices rank in key order.** The lab read runners in storage order — finishing order for
a results-scraped race, saddlecloth order for a card-scraped one — and broke ties in the market
rank by it. A VACUUM or a delete-and-reinsert repair would move that. The build reads key order.
It changes the three `beat_mkt` inputs on about 5% of runs and costs 0.0007 R² on §8.

**The tree count moves.** Early stopping picks 355 trees on Fly's copy of 29 Sep where the lab
picked 412: the validation curve is flat from about 350 to 420, and the tie order alone moves it
from 408 to 355 on the same data. With 412 forced the replay gives 0.1439 / 0.1418. Kept as the
rule (early stopping), not a constant.

**The gate.** §5's calibration rule ("every band below 35% within ±3 points") failed an honest
out-of-sample model in 65% of 426 eight-meeting windows; "3 points and 2 standard errors" in 8%,
and neighbouring nights share seven of their eight meetings, so each failure would freeze the
model for a week. Calibration is a sanity check at 3 points AND 3 SE (0%). The protection is the
race-by-race log loss, one-sided at 10%, of the new recipe fitted before the last eight meetings
against what the page showed for them — or, until the page has shown eight, the live recipe
fitted the same way. A fit whose inputs or library differ from the live one and has nothing
shown to compare against waits for `fit_gbm --promote VERSION` by hand. (Brett, 29 Sep: "decide
for me".)

**Two scores a runner.** `runner_gbm.stage`: `card` is the first score, when the card lands —
written once, never rewritten, the night-before read on the record before any price. `latest` is
rewritten whenever the card's declared facts or the live model change, and stops when HKJC shuts
the race's pool (`market_close`) or its result is stored, so at the off it is what the page
showed. §3's primary key had one row a runner; §14.3 asked to keep both. (Until 8 Oct it stopped
only at the result, which arrives at 19:00; see "Race day" below.)

**Card riders.** A card names an apprentice with the claim — "H Y Yuen (-7)" at 122 lb — where a
result names the rider and the weight carried, 115. The model learned the second, and the replay
could not see the difference because it rebuilt cards from results rows. Read the first way,
every apprentice on a card looked like a rider with no record: VOYAGE BOSS on 1 Oct read 19.3%
against the lab's 29.3%. `derive/features` now reads the card as a result would (23.3%; the rest
is the tree count and the July 2026 ratings hole).

**The Screen on the model** (§6). The Briefing's payload keeps its shape; its engine is
`runner_gbm`. For and against are the factor groups at ×1.05 / ×0.95 and beyond (smaller pushes
are bookkeeping), not the rider (its own line) or the race (the same for every runner). The
set-up verdict reads the groups that describe today rather than the horse -- draw, weight,
campaign, trip & track, pace & sectionals -- plus the rider against the field, at the old
thresholds. `leader_x`, the old engine's lone-leader multiplier, is gone: the model learns that
interaction itself, and the Briefing's lone-leader line now quotes the flag's measured record
("price A/E 1.17 over 1,594 runs: a lead, not an edge"). The "trialled well" line stays, said
as what the model cannot see. A card the model has not scored shows no chances rather than an
old engine's. `record_screen` records only meetings the scoring model was not trained on, stamped
with that model's version.

**Two definitions of a leader.** The Race Day flag "lone leader" is the spec's (§14.4): mean
first-call position in the front 15% over the last three runs, the only one in the field -- the
definition its five-season record measures. The Briefing's "only habitual leader" line reads the
dashboard's running style (derive/pace, field-scaled). The two usually agree; the Briefing quotes
the flag's record only where they do, and names no figure where they do not.

**Flags read stored facts.** `runner_gbm.facts_json` carries what the five flags read, so
`query/gbm` applies the rules (`model/gbm_record.FLAGS`) without rebuilding inputs in a request.

**Retraining after every meeting, measured (6 Oct 2026).** §14.8 put the gain over a model frozen
in July at 0.031 ± 0.014 a race, on 46 replay races. Over the five walk-forward seasons (4,148
races, each meeting predicted only by trees grown before it, on Fly's copy of 4 Oct) it is
+0.0053 ± 0.0024 a race (R² 0.1254 → 0.1276), against +0.0062 ± 0.0023 for a refit every eighth
meeting; every meeting against monthly is −0.0009 ± 0.0015. The direction holds and the size is a
sixth of §14.8's. Extra history stops paying after about three seasons (trained on 1 → 2 → 3 → 4
→ 5 seasons before 2025-26: +0.029, +0.009, −0.005, +0.005 a race), so what a retrain adds is this
season's runs, not more data. The nightly retrain stays: it costs 30 s and is no worse than any
other cadence. A retrain moves a card's chances about 0.5 points a runner, less than a change of
LightGBM seed on the same data (0.7–0.8).

**Race day (8 Oct 2026).** On 4 Oct the 13:01 nightly rescored race 1, off at 12:30, because a race
counted as run only once its result was stored; and nothing re-read the card between 13:00 and
19:00, so race 8 was shown for the rider the card named at 13:01 (FOREVER FOLKS, 6.7%; under
A Atzeni, who rode it, 7.6%). Now: a race whose pool has shut is never scored again
(`store/gbm._UNRUN`, the tips layer's rule); `jobs/raceday_card` re-reads the card for the races
still to run every 20 minutes from 10:00 to 22:40 and re-scores what changed; and the card scrape
stores a runner the card marks withdrawn as `WX`, so it leaves the field before the off rather
than at the result. A placing clears a `WX` (`store/upsert.upsert_runners`).

## Not done in phase 1

- **Lane notes arrive late** (§13.2). HKJC writes the comments on running 5–8 days after a
  meeting; until then a horse's last-run "wide" count reads low rather than unknown. The group
  is about 1% of the model's push.
- **The card's own rating change** (§13.2) is not stored by the card scraper, so the July 2026
  ratings hole leaves `rating_change` unknown for horses whose last run was in July.
- **§13.5 data fixes** (July ratings, missing classes, three stewards' phrases) are their own
  ticket.

## Cost

On this PC: inputs 5 s and 286 MB; a fit with the record built 32 s, carried 15 s; peak 365 MB
(the lab's walk-forward alone: 564 MB); a card 5 s, unchanged 0.01 s. The Fly machine had
~590 MB free at idle with no swap; Brett approved `shared-cpu-2x` with 4 GB (§13.1) on 29 Sep.

## The research copy (§14.9)

Fly's database is the research copy. `.\ops\pull-db.ps1` pulls it to `hkrd-fly.db`
(git-ignored) and keeps the previous pull as `hkrd-fly.prev.db`: SQLite's online backup at
nice 19 into `/tmp` on the machine -- a reader, consistent at one moment -- then only the
16 KB blocks that differ from the copy already here, in small checked pieces, then the machine's
copy deleted (`ops/pull_db.py`, 31 Dec 2026: 29 MB travelled for a 962 MB file). No data is
ever sent up, only the script and the list of blocks held. A Litestream restore would do the same without
touching the machine, but needs the R2 keys on this PC; say so if that is wanted.

Checked 29 Sep 2026 against HKJC's own list of trial days (`ingest/trials.list_days`): every
trial day since 2 September is on Fly -- 16 days, 3-29 Sep; 29 Sep arrived with the 20:00
scrape. The PC's `hkrd.db` stops at 2 September for trials and 9 September for results.

## What the model cannot see, beside it (30 Sep 2026)

Brett asked whether the old Screen's qualitative side -- trials, vet findings, a new stable,
the stewards' tags -- should come back now the model is the engine. Tested on Fly's copy of
29 Sep over 3,365 races, 2022-23 to 26/27, every season scored by engines that had never
seen it:

| | old Screen (screen-1.0) | model | closing price |
|---|---|---|---|
| R² | 0.112 | 0.129 | 0.194 |
| top pick won | 24.8% | 26.3% | 30.9% |
| winner in the top 4 | 62.4% | 63.6% | 70.9% |

- **Standalone** the model is ahead in every season.
- **Mixed** into one number (a stacked logit, weights fitted on earlier seasons) the old
  Screen adds nothing: +0.0006 a race, se 0.0036. The model plus the old Screen's named facts
  as an offset: the same.
- **Side by side** they share a top pick 61% of the time, and where they differ the model's
  won 20.3% against 16.6%. But the horses in the Screen's four and not the model's won 1.22x
  what the model gave -- and that is a handful of facts, not the Screen as a whole. Against the
  model: a STANDOUT trial since the last run 2.0x, POSITIVE 1.31x, NEGATIVE 0.63x (2025-26
  on, the only trials the archive holds); a new stable 1.36x; second-up after a bad first-up
  0.73x and the lone leader 1.20x (already the model's flags). Everything else -- first-up,
  debut, beaten, wide, an excuse, draw moves, rating moves, class, first-time gear, the card's
  vet notes -- came out at about 1.00: the model carries it. Against the price, all of them sit
  near 1.00.
- Trials on held-out meetings (2025-26 split into alternate meetings): +0.0087 a race, t 1.5 --
  promising, not proven, and flattered: `derive/trial_quality`'s phrases were chosen on the
  same season's results.

So the facts are said beside the number and never added to it. `model/gbm_unseen` defines
them (a trial since the last run within 60 days, the old Screen's window; a different trainer
from the last start), `jobs/fit_gbm` measures each against the walk-forward chances into the
record's `unseen` table, and the Briefing shows them under NOT IN THE MODEL with that figure,
its range and the price's -- or "not measured yet" until a record holds the table. A record
built before `unseen` existed is rebuilt at the next fit, not carried. The model's flags join
the same block (the Briefing never drew them before), and a good trial is a Briefing reason
at any rank, because the rank cannot see it. Trials go into the model itself only when the
archive holds two seasons of them -- done in gbm-1.1, below.

The VET and NEW TR chips had stopped appearing when the model replaced the Screen: they were
keyed on the old factor names. They read the Screen's own `vet` and `unseen` fields now.

## Speed (30 Sep 2026)

Measured on the machine after v50: the Briefing's API 220-300 ms, 95% of it rebuilding the
Screen on every read (every minute on race day); Race Day ~45 ms a race; the Model Analysis
backtest ~1 s. CPU steal over the first 42 minutes: 1.6 s -- Fly was not throttling. From
Brett's PC a round trip to Singapore is ~45 ms, and the Briefing waited on seven in series.

- `query/screen.meeting` keeps the finished Screen per database and date until a fingerprint
  of what it reads changes (the card, its results and scores, the model, the history's new
  rows, trials, notes, the blackbook), and ten minutes at most. The fingerprint costs ~2 ms.
- `query/gbm.scores` reads plain rows (the pandas row loops were 40% of the Screen), and the
  live model's record is parsed once per model.
- A trial's rating is remembered (`query/trials.rate`): the same comments were matched against
  the same phrases on every read.
- Every page names its modules up front (`<link rel="modulepreload">`, kept true by
  `tests/test_web_preload.py`); the page context asks for the named date's card beside the
  meeting list; the Briefing asks for its own data at once and for its two records together.
- Model Analysis opens on MODEL and reads each other view the first time it is shown.

On this PC, same data: the Screen 121 ms to 2 ms when nothing has changed (~100 ms when it has),
the Briefing 125 ms to 6 ms; the Briefing's load went from seven waves of requests to three.

## The model reads trials: gbm-1.1 (Nov 2026)

Brett asked on 9 Nov 2026 what trials say about the next race. HKJC's trial page lists only
about thirteen months of days, but serves any older day by its date, so the archive was
fetched back to May 2019 (48,120 trial runs, 25,381 starts with a trial since their last run)
and every trial fact measured against the price, the model and all four pools, holding only
what held in both 2019-22 and 2023-26:

- The closing price already knows what a trial says about who went well: trial winners win
  at 1.00x it, fast times 1.02x, the dashboard's STANDOUT band 0.93x on 2019-22 trials it was
  never fitted to. All the trial facts together do not beat it out of sample.
- The model, which read none, missed by a lot: trial winners won 1.34x what it gave, slow
  trialists 0.86x, debutants most of all. So trials belong in the model, where they make
  the number truer; they are not a bet on their own.

**What it reads** (`derive/trial_inputs`, the `trials` group): the latest trial since the
previous start and within 120 days, run on an earlier day than the race -- days since it, how
many trials, first-call and finishing share of the batch, places made late, seconds behind the
batch's fastest, seconds against that morning's median runner over the same course and trip,
whether HKJC's comment says it was asked (0 / 1 / 2 hard ridden) and how it finished (0 weak /
1 fair / 2 strong), and whether it trialled at Conghua or Happy Valley. Eleven inputs after
the lab's 85, so the lab's columns keep their places (`features.LAB_FEATURES`); feature
version feat-1.1, recipe gbm-1.1.

**Measured with this code** on a scratch copy of production (29 Oct, results to 28 Oct) with
the backfilled trials loaded, by `jobs/fit_gbm` itself:

| walk-forward | 2021-22 | 2022-23 | 2023-24 | 2024-25 | 2025-26 | pooled |
|---|---|---|---|---|---|---|
| gbm-1.0 R2 | 0.110 | 0.139 | 0.118 | 0.128 | 0.135 | 0.126 |
| gbm-1.1 R2 | 0.114 | 0.144 | 0.126 | 0.135 | 0.145 | 0.133 |
| closing price R2 | 0.179 | 0.206 | 0.179 | 0.201 | 0.191 | 0.192 |

+0.017 a race pooled (4,148 races); top pick 25.8% to 26.2%, winner in the top four 64.0% to
64.5%. The gate, against what the page showed for the eight meetings 4-28 Oct: -0.043 a race
(t -2.18), promoted. The research version of the same eleven inputs scored +0.0167.

The leak test (`jobs/replay_gbm`, the six 26/27 meetings, each rebuilt from a copy cut at
that morning, trials included): 0 inputs differ from the full archive's at every meeting. R2
0.149 on race morning and 0.149 the night before, 16 top picks won and 32 winners in the top
three -- against gbm-1.0's last recorded replay (29 Sep pull) of 0.142, 0.140, 14 and 29.

**The switch-over.** Nothing the page shows changes until a gbm-1.1 fit passes the gate:
- `model/gbm.predict` and `contributions` read the inputs off the booster, so the live
  gbm-1.0 model goes on scoring cards on its own 85 under the new code, with no trials group.
- The Briefing names a STANDOUT / POSITIVE / NEGATIVE trial as something the model cannot see
  only while the live model's feature version is feat-1.0 (`features.reads_trials`). From
  gbm-1.1 the trial is in the number and shows as its own FOR or AGAINST line ("Trials x1.2"),
  and the record's `unseen` table keeps only the new stable.
- The MODEL view lists the live model's groups (`query/gbm.groups_of`): twelve for gbm-1.0,
  thirteen for gbm-1.1.
- A card is rescored when one of its runners gets a new trial: the latest trial date is in
  the scoring key (`store/gbm.card_facts`).

**The guard.** A fit needs trials for every season it trains on (2019-20 on, for 2020-21's
first starts), or it would learn that every horse before Aug 2025 never trialled.
`jobs/fit_gbm` refuses, as an error naming the short seasons and the command, while any of
them holds fewer than 100 trial days (a season holds ~150-163); the live model stays. So on
production the order is: deploy, `scrape_trials --backfill 2019-05-01` (two to three hours),
then the fit -- the next nightly after a meeting settles, or `fit_gbm` by hand. Its record is
rebuilt because the feature version changed.

## The Sha Tin straight's draw: tested, not adopted (19 Nov 2026)

On the 1000 m straight the gates run the other way: the stall unit sits against the stands'
rail and fills outward, so the TOP gate is on the rail whatever the field (the comments on
running put it on the stands' side 99-100% of the time, in fields of 13-14 and of 11 or fewer)
and gate 1 is the one furthest out. The model reads the gate as at a turning track: on the same
horse, gate 1 is x1.22 against gate 6 and gate 12 x0.83 (Sha Tin 1200: x1.29, x0.80). Over the
five test seasons gates 1-3 won 34 where it expected 56.5, overrated in every season, and the
horse on the rail won 21 where it expected 12. That is the race-level note Race Day prints on every
straight race (`query/gbm._draw_note`).

Three fixes, fixed before any result, walk-forward against gbm-1.1 on the same frame (Fly's
copy of 19 Nov; the recipe itself reproduced at R2 0.1326 against the record's 0.1330), at
seeds 7 and 8:

| Tried | Straight, 196 races | Other races, 3,952 | Straight 2026-27, 11 races |
|---|---|---|---|
| A: generic draw inputs blank on the straight; gate counted from the stands' rail as its own input | +0.017 ± 0.015 a race (t 1.16), 4 of 5 seasons | +0.002 ± 0.0015 | -0.035 ± 0.074 |
| B: the gate mirrored on the straight, so "inside" is the rail side, plus a straight flag | +0.015 ± 0.018 (t 0.83), 2 of 5 | -0.001 ± 0.0015 | -0.026 ± 0.080 |
| C: A's straight-only inputs added, generic inputs untouched | -0.004 ± 0.011, 1 of 5 | +0.0025 ± 0.0014 | +0.003 ± 0.072 |

The bar, set beforehand, was the gate's: better on the straight with t > 1.28 and no worse
elsewhere. None passed. Two seeds of the unchanged recipe differ by 0.004 a race on the other
races, so their small gains are seed noise. A moves the straight's calibration the right way
(gates 1-3 expected 56.5 -> 46.9, gates 11-14 34.2 -> 40.1 against 40 won) but what it learns
there is mostly the absence of the turning-track curve: the new inputs take 0.2% of the split
gain, because the straight is 5% of races and a leaf needs 200 runners. And the straight is
moving: A's gain by season is +0.026, +0.018, +0.053, -0.022, +0.012 and -0.035 so far in
2026-27; the rail horse won 21 v 10 expected from 2021-22 to 2024-25 and 1 v 3.2 since; in 2026-27 gates 1-3
placed 11 times where the price expected 6.7, the widest low-high gap of any 11-race stretch
since 2019. A fix measured on the stands' rail years would be shipped into a season that runs
the other way.

Re-test after 2026-27 (about 40 more straight races) with it as a sixth test season: the
same three, the same rule. §14.6's course draw bias from earlier meetings (one linear slope per
course) is the fourth thing tried; it fixed the calibration and not the score either.

## A standby on a scored number (20 Nov 2026)

HKJC gives a standby the number, and the gate, of the horse it replaces, and a score was keyed
by number alone. On 20 Nov at 17:11 the Card button stored CURLING SWEET at 22 Nov race 2
number 8, where S AND S GLORY had been scored on 19 Nov at 12:20; the button re-scrapes but may
not load LightGBM (§6), so nothing re-scored the race until `project_card` at 18:20, and every
page read S AND S GLORY's 18.7% under CURLING SWEET's name. The simulation re-ran the race at
17:22 on the same chance. The first read, written once, would have kept it for good: 8 first
reads from 1 Oct to 18 Nov were another horse's (WOLF COMING, SPEEDY TRIDENT, HOLMES A COURT,
TYCOON EXPRESS, PASS LINE, THAT'S GOLD, QUICK MONEY, HAPPY UNITED). What was shown at the off
was right every time: the race-day re-score had caught it.

Now `runner_gbm.horse_name` says which horse each score was made for, and:
- a race whose runners are not the horses its scores were made for shows no chances, on Race
  Day, the Briefing, the Banker Desk and the ticket desk, until it is scored again, and says
  who is new (`query/gbm.changed`); the simulation waits for it (`store/sim.card`);
- a first read made for another horse is replaced by the new horse's first score
  (`store/gbm.write_scores`); a horse's own first read is still written once;
- the record pairs a result only with a score made for the horse that ran (`store/gbm.shown`);
- `score_gbm --pending` and `score_shape --pending` run every ten minutes (`ops/crontab`), so a
  card refreshed by hand is scored within ten minutes; an unchanged card is one query.

The migration names every stored score for the runner at its number, and gives a first read
three or more starts from its read at the off the replacement's own score at the off: the
eight above, and three horses withdrawn by the vet that never reach the record. A horse's own
first read moves by 0 or 1 when the archive is repaired in between (WINDLORD 19 Oct,
ALMIGHTY LIGHTNING 4 Oct) and stays. Two debutants cannot be told apart this way; CURLING
SWEET's is set by hand after the deploy.

## A place model beside the win model: gbm-1.2 (10 Dec 2026)

Race Day's place % was Harville-Henery (lambda 0.81, fitted on market prices) from the model's win
chances. Tested walk-forward on Fly's 7 Dec copy, each season by models that never saw it, against
a rule fixed beforehand (better on four seasons pooled with t > 1.28, in 3 of 4, and not worse on
2026-27 by more than one SE):

| Place chances from | Place log loss gain a race, 2022-23 to 2025-26 (3,321 races) | Seasons better | 2026-27 to 6 Dec |
|---|---|---|---|
| Harville, no correction | -0.013 +/- 0.003 | 0 of 4 | -0.022 |
| Henery refitted on the model's own chances (0.68 to 0.80 by season) | -0.004 +/- 0.001 | 1 of 4 | +0.000 |
| the same with a lambda for second and another for third | -0.004 +/- 0.001 | 1 of 4 | +0.000 |
| **a model trained on placing itself** | **+0.047 +/- 0.008 (t 6.3)** | **4 of 4** | **+0.048 +/- 0.029** |

0.81 is already right for the model's chances; what Harville cannot see is the horse that places
more or less often than its chance of winning says. Where the two differ by 10 points or more (6% of
runners), the place model was closer both ways: rated higher, they placed 35.9% (Harville 27.5%,
place model 40.1%); rated lower, 44.2% (53.2%, 39.8%). Its top place pick placed 56.5% against
55.4%. It is slightly cautious at the top (the 60-80% band placed 68.6% where it said 66.3%) where
Harville was too bold (62.7% where it said 67.3%), and closer on longshots.

THE MODEL (`model/gbm.fit_place`, `predict_place`): the win model's 96 inputs and settings with
LightGBM's binary objective on `features.placed` (three places, two in a field of six or fewer),
its trees chosen by early stopping on the latest complete season x1.1 like the win model's (734 on
the 7 Dec copy). `fit_gbm` fits it beside the win model every night and stores it in
`gbm_models.place_model_text`; the fit took 53 s with the record rebuilt. Its chances are made to fit
the field by `probability.scale_place`: scaled to add to the places paid, none above 1 and none
below the runner's own win chance (4 of 43,000 walk-forward runners needed the floor). The win
model, its chances, the gate and the record are unchanged; the gate still judges the win model.

THE SWITCH-OVER. `RECIPE` is gbm-1.2, so the first nightly fit after the deploy rebuilds the record
and, its win model being the same, passes the gate; `score_gbm` (every ten minutes) then re-scores
every card still to run. A fit without a place model (every one before gbm-1.2, or one promoted
back by hand) scores places by Harville-Henery as before. Only the live fit keeps its place model:
1.3 MB each, and only it scores cards. When a horse comes out after the score, the place chances
are scaled again over the runners left (`query/gbm.scores`) rather than rebuilt from the win.

**The mix (10 Dec 2026, the same day).** The first card scored by the place model (13 Dec) moved
KA YING LIGHTNING (3 from 3, all on the straight, first time at 1200m) from 81.0% to 59.7% to place
on a 43.8% win chance. Checked against the six walk-forward seasons: horses the model gives 35-45% to
win placed 66.1% (416), where Harville said 75.7% and the place model 65.9%, and 35-55% winners the
place model put 20+ points below Harville placed 55.6% (45) where it said 54.1% and Harville 77.8%.
So the drop is the method, not this week's results, and it has been right for horses like this. But
the place model under-calls favourites above 45% to win (they placed 86.1%, it said 73.6%; Harville
84.8%) and goes a little too far where it disagrees most. Two fixes tested against rules fixed
beforehand, same measure and seasons:
- the field fitted by one shift in log-odds rather than one multiplier: -0.002 +/- 0.001 a race,
  0 of 4 seasons, no better on favourites. Not adopted: the under-call is the model's, not the scaling.
- a mix of the place model and Harville, the weight fitted on earlier seasons only (0.79, 0.83, 0.84,
  0.79, 0.78 by season): +0.004 +/- 0.001 a race over the place model alone (t 2.7), 3 of 4 seasons,
  +0.004 on 2026-27. Adopted at 0.8 (`gbm.PLACE_BLEND`), a scoring rule, not part of the fit; it is in
  the scoring fingerprint, so a change to it re-scores every card. KA YING LIGHTNING reads 64.0%.
Favourites above 45% to win stay about ten points under-called by the mix (75.8% against 86.1%,
150 runners in five seasons): read the place % of a very short favourite with that in mind.

## Two seeds averaged: gbm-1.3 (10 Dec 2026)

The win model is now the same recipe fitted with seeds 7 and 8, its raw scores averaged before the
race softmax (`gbm.Ensemble`, `gbm.SEEDS`), as the race-shape models already were. Walk-forward on
Fly's 10 Dec copy, against a rule fixed beforehand (better than seed 7 alone with t > 1.28, in 3 of
5 seasons, not worse on 2026-27 by more than one SE): +0.0040 +/- 0.0010 a race (t 3.9), 5 of 5
seasons; 2026-27 -0.0035 +/- 0.0037. Adopted. Read it honestly: seed 8 alone was +0.0037 better than
seed 7 over the same five seasons, so against a typical single seed the average is worth about
+0.002 a race; the rest of what it shows against seed 7 is seed 7's luck. Its other worth is that a
nightly retrain no longer carries one seed's luck onto the card. The record rebuilt with it: pooled
R2 0.1326 -> 0.1341 (price 0.1915). On the 13 Dec card it moves a win chance 0.3 points a runner,
at most 3.1 (KA YING LIGHTNING 43.8% -> 40.7%), and one top pick in ten races.

Early stopping still runs one booster (seed 7) to choose the trees; both seeds are then grown to that
count. A stored fit is a JSON list of the two models' texts (1.3 MB, twice a single one); every fit
before gbm-1.3 is one model's text and still loads (`gbm.from_text`). `fit` with another recipe's
`params` (the gate's benchmark before the page has shown eight meetings) fits that recipe's one seed.
The place model stays one seed: averaging it was not tested. The fit takes about 77 s on this PC
with the record rebuilt; after the deploy a by-hand `fit_gbm` (or the next settled meeting) makes it
live, and `score_gbm` re-scores every card within ten minutes.

Also measured that day, nothing built: Happy Valley's live weakness is the model's usual shape (five
seasons: its top pick placed 52.7% there against the favourite's 60.4%; Sha Tin turf 57.4% against
63.7%), and the 1200m trip's live R2 (0.071) is a bad run, not a pattern (five seasons 0.145).

## The runner's early speed: gbm-1.4 (10 Dec 2026)

The race-pace study of 10 Dec (`Claude outputs/2026-12-10-race-pace.md`, `claude/tools/pace-lab/`)
found a race's projected pace weak and mostly in the price, and one thing the model was short of: a
longer memory of how quickly each runner begins, set against today's field. Five inputs from the
horse's own earlier runs (`features.EARLY_SPEED`, feature version feat-1.2), after the trial inputs
so every earlier column keeps its place, in the pace & sectionals group:

| Input | What it is |
|---|---|
| `esz5` | its early sectional against its race's median (`runner_pace.early_dev`, s/400m, negative = quicker away), the mean of its last five runs that have one |
| `esz_rank_frac` | esz5's rank in today's field (1 = quickest away), over the field's starters |
| `esz_gap_to_best` | esz5 less the quickest esz5 in today's field (0 for that horse) |
| `front_rate` | the share of its last ten runs with a first call of 1st or 2nd |
| `lead_rate` | the share of its last ten runs leading at the first call |

A run without the figure is passed over, not counted. The field's make-up (how many habitually go
forward, its three quickest) was measured beside them in the study and added nothing on top, so it
is not here. The build is vectorised and equals the study's run-by-run loop on all 73,626 runs of
the 7 Dec copy for four of the five; the rank differs on 136 runs in 14 races where the study
counted a runner that never started (no price, no result: E PASSION, 8 Feb race 3), and the build
counts starters. Every earlier input is unchanged on the 10 Dec copy, column for column.

**Measured with this code**, walk-forward on Fly's 10 Dec copy (results to 9 Dec) against gbm-1.3,
each recipe fitted with three seed pairs, its own (7, 8) and (11, 12), (23, 24), the six models'
chances averaged in each race: two pairs of the same recipe differed by up to 0.003 a race, as much
as the effect. The rule, fixed beforehand: better on 2021-22 to 2025-26 pooled with t > 1.28, in 3
of 5 seasons, not worse on 2026-27 by more than one SE, and the place % shown not worse beyond
chance.

| Gain a race, gbm-1.4 v gbm-1.3 | 2021-22 | 2022-23 | 2023-24 | 2024-25 | 2025-26 | Pooled, 4,148 races | 2026-27 to 9 Dec, 265 |
|---|---|---|---|---|---|---|---|
| **win, six seeds averaged** | +0.0029 | +0.0034 | +0.0041 | +0.0001 | +0.0005 | **+0.0022 +/- 0.0009 (t 2.3)** | -0.0003 +/- 0.0036 |
| win, the recipe's own pair (7, 8) | +0.0010 | +0.0049 | +0.0051 | +0.0046 | +0.0033 | +0.0038 +/- 0.0014 (t 2.7) | -0.0080 +/- 0.0074 |
| place % shown, seeds averaged | -0.0038 | +0.0071 | -0.0018 | +0.0038 | +0.0003 | +0.0011 +/- 0.0013 (t 0.8) | -0.0042 +/- 0.0053 |

Adopted. Read it honestly: about +0.002 a race, two thirds of the study's +0.0035 (gbm-1.2, three
single seeds, 2022-23 to 2026-27); the other two pairs alone gave +0.0025 and +0.0005, and 2026-27
so far is flat. The record rebuilt with it: pooled R2 0.1341 -> 0.1356 (price 0.1915), and the
model is 0.139 a race behind the closing price where gbm-1.3 was 0.143 -- a better model, not an
edge. Its top pick won no more often (26.3%, gbm-1.3 26.0-26.6% by seeds). The place model reads
the same 101 inputs and stays one seed; its place % is no worse.

The gate on the copy, by `jobs/fit_gbm` itself: PROMOTED, -0.0004 a race against what the page
showed for the eight meetings 14 Nov to 9 Dec (79 races, t -0.03), calibration clean; 87 s with
the record rebuilt. Early stopping chose 610 trees where gbm-1.3 chose 348 -- seed 7 on a flat
curve; seeds 11 and 23 chose 399 and 410 on the same fold -- so a stored win model is 2.2 MB, not
1.3. On the 13 Dec card it moves a win chance 0.75 points a runner against gbm-1.3 (0.9 against
the gbm-1.2 the page shows), a place 1.0, and the top pick in 3 of 10 races. The largest is race 4,
six debutants in eleven: GIAVELLOTTO, two starts and never in the first two at the first call,
29.2% -> 23.4%, the six debutants one to three points up each.

THE SWITCH-OVER. `DERIVE_VERSION` feat-1.2 is in the scoring fingerprint, so after the deploy every
card is re-scored once by the live model on its own inputs, its numbers unchanged (a model reads
only the columns it was fitted on). The first fit after it, by hand or after the next settled
meeting, rebuilds the record and faces the gate against what the page showed. Until a gbm-1.4 fit
is live the MODEL view names only the time inputs the live model reads (`features.time_inputs`);
esz5, its rank and its gap join the list with it.

## The gate out of the wide count: tested, not adopted for the model (15 Dec 2026)

The race reconstructions of 15 Dec found the wide-trip input (`l1_n_wide`, the last run's count of
`store/gbm.WIDE_TAGS`) reading the gate as a trip: "taken back from a wide draw, raced at rear on
rail" was `wide` from the stewards' tagger and `lane:wide` from the Comments on Running. On Fly's 7
Dec copy 3,282 of the 31,962 runs counted wide (10.3%) said "wide" only about the gate or in "to
avoid being caught wide", and 3,814 of 10,785 `lane:inside` tags said "inside" only about a distance
("inside final 200M") or the gate -- 1,774 of them with no rail or inside wording at all. Branch
`claude/suspicious-gates-6127f8` reads both taggers with the trip table's own pattern
(`derive/lateral._STRIP`, moved unchanged to `ingest/lane_words`), and `jobs/rebuild_tags` now
re-reads the lane tags from the stored running comments. Rebuilt on a copy: `wide` -3,319,
`lane:wide` -2,486, `lane:inside` -3,814, `lane:outside` -176, nothing else; 3,282 runs leave the
count, 138 more count lower, none join. 1,096 last runs lose their only tag, which `load_runs` then
reads as "no report" (all six counts blank), the meaning the model was trained on.

Walk-forward on that copy, gbm-1.4 unchanged and fitted on the stored tags and on the rebuilt ones,
three seed pairs (7, 8), (11, 12), (23, 24) averaged, place % as Race Day shows it. The rule, fixed
before any result: adopted if better pooled with t > 1.28 in 3 of 5 seasons, 2026-27 not worse by
one SE and place not worse beyond chance; or, as a correction alone, win and place not worse beyond
chance (t > -1.28).

| Gain a race, rebuilt over stored | 2021-22 | 2022-23 | 2023-24 | 2024-25 | 2025-26 | Pooled, 4,148 races | 2026-27 to 6 Dec, 256 |
|---|---|---|---|---|---|---|---|
| win, six seeds averaged | -0.0040 | -0.0031 | +0.0012 | +0.0012 | +0.0010 | -0.0007 +/- 0.0006 (t -1.20) | +0.0003 +/- 0.0025 |
| win, pair (7, 8) | +0.0000 | -0.0039 | -0.0002 | -0.0009 | +0.0024 | -0.0005 +/- 0.0009 (t -0.57) | +0.0011 +/- 0.0045 |
| place % shown, seeds averaged | -0.0022 | -0.0030 | -0.0013 | -0.0024 | -0.0002 | -0.0018 +/- 0.0009 (t -1.91) | +0.0019 +/- 0.0036 |

Neither bar is met: no gain, and the place % is a little worse. Read it honestly: pairs of seeds of
the same recipe on the same tags differ by 0.004 a race (t 2.6), ten times the win effect, and the
place loss is larger in the 2,105 races where no runner's input changed (-0.0024 +/- 0.0012) than
in the 2,043 where one did (-0.0012 +/- 0.0014), so most of it is the refit moving, not the tags. What the cleaned
input did to the 3,024 runners it touched: they won 238 where the stored-tags model expected 234.6
and the rebuilt 227.0 -- "from a wide draw" on a beaten run is an excuse, and the model was using
it -- and placed 710 against 723.3 and 701.8. R2 0.1352 -> 0.1349 (price 0.1915). The gate on the
copy, by `jobs/fit_gbm`: both fits PROMOTED against what the page showed for the eight meetings to 6
Dec (stored +0.017 a race t 1.17, rebuilt +0.0002 t 0.01), too few races to separate them.

So the pages get the fact and the models keep what they were measured on, as with
`no_clear_running`: a tag the old reading gave and the new one does not is still written, under its
old name behind `gate:` (`gate:wide`, `gate:lane:wide`, `gate:lane:inside`; 9,795 on the copy, one
for each tag dropped). `WIDE_TAGS` counts the `gate:` forms, and the Screen's `prev_wide` reads
`gate:wide` with its reason given as "wide (gate)". Every page reader drops them (`derive/tags.shown`).
Rebuilt that way, the copy's feature frame equals the stored tags' column for column (73,626 rows,
116 columns), as does the Screen's wide input (31,962 runs), so nothing needs refitting; the pages
show 3,282 fewer wide trips and 3,814 fewer inside ones. Not on main, nothing deployed; after a
deploy, `jobs/rebuild_tags` (or `derive_all` with tags) re-reads the stored comments once.
