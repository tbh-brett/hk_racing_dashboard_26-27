# Race shape: the simulation on the Speed Map

What `claude/handover/racesim-SPEC.md` became, and how to run it. Brett's decisions (23 Oct 2026):
the simulation lives on the **Speed Map** page (not Race Day); the **2D replay of run races is on
hold**; the panel is built in the dashboard's own style (no artboard yet); **node is in the image**,
called from one job; the simulation runs **on the one Fly machine, one race per fifteen minutes**.

## What runs, and when

| When | Job | What it does | Cost |
|---|---|---|---|
| every landed meeting (inside `nightly`, via `derive_all.run_landed`) | `rebuild_trip` (the "trip" step) | the Comments on Running and stewards' report read into `runner_trip` and `race_trip` | ~100 runners, under a second |
| 04:10 daily, `--pending` | `fit_shape` | refits the four shape models once a meeting has settled, then rescores every stored card | 2–3 min of two threads; once a season ~twice that (its rounds and check models) |
| with `project_card` and `raceday_card` | `score_shape` | the shape models' predictions for a card; skipped when the card has not changed | ~30 s when it runs |
| every 15 min (:07 :22 :37 :52) | `sim_card --next` | ONE thing: a new card's tables (`fit_sim_tables`, ~10 s), or one race's simulation in node | a 14-runner race ~60 s of CPU |

A race is simulated again only when its fingerprint moves: the field or a rider, v2 or the shape
models by 0.01, new tables, a new engine. A race that has gone off is never simulated again: its last
row is its record. An eleven-race card is done in under three hours.

## First deploy, once

Run each at nice 19, at a quiet hour (`fly ssh console`, as docs/deploy.md describes):

```
nice -n 19 python -m hkrd.jobs.rebuild_trip --db /data/hkrd.db
nice -n 19 python -m hkrd.jobs.fit_shape --db /data/hkrd.db
nice -n 19 python -m hkrd.jobs.import_sim_record --file ops/records/sim_2026-10-19.json.gz --db /data/hkrd.db
```

`rebuild_trip` reads the whole archive (72,023 runs, about a minute here). The first `fit_shape` fits
the season's check models as well as the card models: about five minutes of two threads, more than
Fly's 500 s burst balance, so the machine will be throttled for a while after it. Pick a night with no
racing. The import is the lab's frozen simulation of 19 Oct, the record's first meeting; running it
twice changes nothing. From then on the crontab does the rest.

Check it with `python -m hkrd.jobs.sim_card --verify <date> <race>` (re-runs a stored race and fails
unless the bytes are identical), the `job_runs` rows for `sim_card` and `fit_shape`, and the Speed
Map's RACE SHAPE panel. Each tick records how much CPU Fly has withheld from the machine (`steal` in
`/proc/stat`; Fly's machines have no cgroup throttle counter) and runs nothing when more than a minute
was withheld since the last tick. Its reading is in each `sim_card` row of `job_runs`.

## What it reproduces (checked 23 Oct on the 23 Oct pull)

- The comment parser: equal to the lab's on all 103,766 comments and reports in the archive; the
  contacts equal on the 127 reference races.
- The vendored engine and the node runner: equal to the lab, byte for byte, on 25 Oct race 7 and on
  the whole 25 Oct card at lab settings; the engine checks (`test_core`, `marks_check`, traffic) equal.
- The simulator's tables, Part A3's costs and intervals, and the shape models' 25 Oct predictions
  (within 1e-16): equal on the lab's inputs (`HKRD_LAB_PARITY=1`, tests/test_shape_models.py).
- Refitted on the production parse: first-call position off by 2.168 places against the Speed Map's
  2.308 on 26/27 (1,465 runners, z 5.5).
- 19 Oct's record: P(lead) log loss 1.213 against 2.554 for a guess; first call missed by 18.7% of
  the field; win and top 3 tie v2. No skill yet on 3+ wide, no cover or held up (none clear of the
  season-before rate by twice its standard error).
- Who led is a set (15 Dec). Horses that clocked the same first section as HKJC's listed leader
  share the lead: the measure is the chance given to any of them, against k in the field for a
  guess. HKJC's aerial still splits the tie where its first panel was taken at the call (1000 m and
  1200 m) and the leading disc's number was read clearly. 20 of the 140 races simulated to 6 Dec
  had a two-way tie. On the 7 Dec copy the season reads 1.644 against 2.418 for a guess; the
  listed horse alone read 1.774 against 2.517. The off is read on UTC, as `simulated_at` is.

## On the day: the scenario and today's races (built 24 Oct)

Under the race's table, SCENARIO runs the race again in the browser on the stored anchor, twice on
the same random numbers (neutral, then under the assumption), about 0.4 s for 2 x 20,000 races. Its
three levers are parameters the engine already has, so the vendored files are untouched: the early
pace (which borrowed clocks it may draw: fast, neutral or slow early), LEADERS (`early` in the cost
table: lengths for leading against racing last) and THE RAIL (`turn` 2, 3 and 4+: lengths for being
off the rail turning in). A scenario that has been run is what "Watch a run" plays. Only the 25 Oct
card on can use it; the 19 Oct record imported from the lab carries no borrowed clocks.

Above the panel, TODAY'S RACES lists each finished race's first three with their draw and first-call
position, and three buttons for where each came in the straight (`day_lanes`; a second click takes
one back, CLEAR removes a race). FETCH asks HKJC for races that have gone off (`market_close`) and
have no result; a page from another meeting, which HKJC serves for an unpublished race, is refused.
The day's read is a conditional logit on the winner with the price as the offset, shrunk towards no
bias, in lengths with its error; SET THE SCENARIO TO TODAY'S READ puts it on the sliders and runs
nothing.

The record it sits beside (`python -m hkrd.jobs.fit_day_bias`, ~40 s, stored in `day_bias_record`):
over 614 meetings since 2019 a meeting's first half has not predicted its second beyond the price
(leaders r -0.04, inside gates -0.04, the rail +0.05), where the same test finds days that differ by
about 1.8 lengths between leading and racing last; carrying the read into the next race made the
winner's log loss 0.0043 a race worse than the price alone (better in one season of eight). So the
sliders start at neutral and the read is shown as what happened.

## The all-weather (26 Oct, `simtables-1.1`)

Measured on the archive since 2019 (332 AWT races at 1200, 219 at 1650, 49 at 1800):

- Margins are wider than turf's: the winner wins by 2 L or more in 22-28% of AWT races against
  12-17% on turf, the last horse finishes a median 14.5-19 L behind against 9-14, and the spread of
  finishes once the price is known is 4.9-5.7 L against 3.2-4.7. The tables kept one spread for
  every trip (4.0 L), which drew AWT margins as turf's and let the trip decide too much of an AWT
  result. `noise.by_group` is now the same fit on each trip group's runs, and
  `sim_tables.for_race` puts the race's own spread where the engine reads its one number, for a
  run, its `--verify` and the page alike, so the vendored engine is unchanged.
- Leaders who led early beat their price on the AWT (1.38x at 1200, 1.64x at 1650) as they do on
  turf (1.45x at Sha Tin 1200, 1.40x over 1400-1800); closers do worse than their price (0.57-0.71x)
  as on turf sprints. Known before the race, by habitual early speed: about the price at 1200, 1.20x
  at 1650. The AWT cost tables already carry this: at 1200 the early pace against position costs
  4.7 L a unit against turf's 2.25, and at 1650 settling four or more wide costs 3.4 L.
- The draw: inside gates win more (1650: gates 1-3 10.4%, 10-14 4.3%), but against the price the
  inside is not distinguishable from zero. The engine plays it through where a horse settles.
- A night's bias: on the 32 nights with six or more AWT races, the first AWT races did not predict
  the later ones (leaders r +0.11) and carrying the read forward was no better than the price
  (log loss +0.0013 +/- 0.011 a race, better in two seasons of seven); 32 nights reliably
  show only a night effect of about 8 L, so this rules out little.

TODAY'S RACES reads a card's AWT and turf races apart, each against its own record and in its own
races' spread of lengths, and only sets an AWT read on an AWT race. Every race's Race Shape panel
(the AWT's from 26 Oct, every course's from 30 Oct) has one line of what the archive says of its
course and trip (`trips` in the day-bias record): winners against the price by running profile
(the thirds by habitual early position, known before the race), by the draw and by body weight at
the venue, each over every season and in its two halves, and the margins. A few hold in both
halves (AWT 1650 front third 1.25 then 1.15; Sha Tin 1600 back third 0.89 / 0.85; the heaviest
Sha Tin horses 1.06 / 1.08); none improved on the price or v2 when tried on later seasons, so the
line is context, not a rating. The scenario
sliders reach further where results spread more (4 L at AWT 1650, 3.5 at AWT 1200, 3 on turf).

## The gate this season (31 Dec, `daybias-1.3`)

Under that line, THE GATE THIS SEASON sets the season to date beside every season before it, at the race's
track: Happy Valley, Sha Tin's turf round the bend, its straight 1000 m, the all-weather. The measure
(`model/gate_season`) is every pair of runners drawn six or more gates apart, and how often the one drawn
inside finished in front; 50% is no gate effect. Win and place rates by group of gates stand beside it, and the
trip's own share once it has 40 races.

What may be said of the gap was set by replaying 2020-21 to 2025-26 meeting by meeting (24 track-seasons, 526
meetings with 40 races behind them): 3 standard errors never came up by chance and is said plainly, 2 came up in
5 of the 24 and is said as a maybe, and under 40 races nothing is said. To 29 Dec 2026 Happy Valley reads 54%
in 142 races against 60% (z -3.2; each past season 59-61%), Sha Tin's turf 54% against 56% (z -1.7, no clear
change), the all-weather and the straight too few.

It moves nothing. Learning the gate's weight from earlier races was tried seven ways -- by course and trip, by
track, by the current season, fading -- and none predicted the next races better than v2 as it stands (best
+0.0006 log loss a race, t 1.2). A race of a past season shows no table: "this season" would not be its own.

## Happy Valley's own course (29 Oct, `simtables-1.2`)

Until 29 Oct the engine drew and ran Happy Valley as Sha Tin's shape made smaller: two 310 m straights
and two equal 415 m bends of 132 m. The course is now HKJC's map, traced from the turf's inside rail,
checked against HKJC's own start markers (the 1650 and 1800 on the home straight, the 1200 at the
chute, the 2400 under its arrow), scaled to the A course's 1,450 m lap and fitted as straights and
arcs (2.8 m from the traced rail on average). In metres to go on the last lap: the home straight
0-310; the home turn 310-630, 162 degrees in three arcs (entry 149 m, middle 83 m, exit 116 m); the
back straight 630-938; a sharp top-left corner 938-983 (61 m); the gentle left side 983-1193 (269
m); the bend after the post 1193-1420 (117 m), which starts 30 m past the post. Brett confirmed the
chutes: the 1000 (and the 2400) start straight onto the back straight, 62 m before it; the 1200 in
the chute at the bottom left, 50 m, then up the left side. Ground lost is each bend's own radius;
the replay draws the course from the same parts.

From the archive (2019 on, Comments on Running):

- A horse making three or more places into the turn comes round 0.7-0.8 of a lane wider than the
  field at HV 1650+, against a twentieth of a lane at Sha Tin and 0.2 in the HV sprints. The engine
  gave 0.2-0.35 everywhere. Going wide there also costs little against the price (4+ wide at HV
  1650+ A/E 1.05, Sha Tin 0.49).
- Rail runners in the front 60% turning in are held up in the straight 5-6% of the time at HV,
  10-13% at Sha Tin; midfield rail runners 7% against 15-18%. `traffic.by_venue` gives each venue
  its own rates (HV base 5.3%, Sha Tin turf 8.7%, the AWT 3.3%; pooled 6.9%).
- The comments almost never say where a leader went in the straight, so when a gap opens on the HV
  rail is for Brett's reads.

Brett read eleven of this season's HV races from the video (29 Oct,
tests/fixtures/shape/hv_reads_2026-10-29.json): the front-runners come off the rail in the straight
(Absolute Honour from the lead to lane 4-5, Bright Day from the box seat to 3-4, Turin Champion to
3) and the horses on the rail behind them come through inside; a horse going round shifts out at
600-750 m and is carried two to four lanes wider into the straight (Fortunate Son one out to 5/6, Le
Zonda 3 wide at 750 m, 4 at the turn, 6 into the straight). So at HV each horse in the front quarter
of the field fans off its entry lane in the straight by its own one to four lanes (`HV_FAN_FRONT`:
Brett, it depends on the pace, the rail and the rider); a horse going round on the
home bend at 1650 m and beyond is carried out as it goes, to three lanes outside where it entered
the bend (`DRIFT`); and those runs start at 500-650 m. The replay of those races, from their
comments, agreed with 10 of his 27 checks on the lab's engine, 11 with the course alone and 13
now; most of the misses left are settling lanes the comments don't give. In the 1 Nov
simulations the horse leading at the turn call is in lane 4.0 at 100 m to go (2.2 before), the
ones on the rail behind it 2.8 (2.3), and in the 1650 and 1800 horses making ground into the turn
turn into the straight 0.61 of a lane wider than the field (the comments: 0.7-0.8).

Uphill out of the bend after the post and downhill into the home turn are in the borrowed clocks,
which are HV races' own sectionals. Sha Tin and the AWT are the lab's to the byte: the engine's 64
Sha Tin replays are identical to the lab engine's (tests/test_shape_engine.py).

## Trials (10 Nov, `shape-1.1`)

The early model learned only from horses with a race habit (`hab_early`), so a debutant's first-call
position was extrapolated from its draw and its field. Since the trial archive was backfilled to May
2019 (docs/gbm.md, "The model reads trials") every runner also reads its latest barrier trial since
its last start, on an earlier day than the race: where it sat at the trial's first call (`tr_early`),
HKJC's word for its break (`tr_break`), days since it, how many trials, and how many of today's rivals
led their own (`tr_rivals_led`). The early model now learns from debutants with a trial too. The
lab's inputs stay as `shape.LAB_RUNNER`: the live shape-1.0 boosters go on scoring under this code
(`predict` reads each booster's own inputs) until a shape-1.1 fit replaces them, and the lab parity
check fits on them.

Measured walk-forward on a scratch copy of the 29 Oct production database with the trials loaded,
both versions fitted exactly as `fit_shape` fits its check models (rounds by early stopping on the
season before, trained to it), first-call position error in places:

| | 2024-25 shape-1.0 | 2024-25 shape-1.1 | 2025-26 shape-1.0 | 2025-26 shape-1.1 |
|---|---|---|---|---|
| debut, with a trial (546 / 499 runners) | 5.01 | 2.52 | 4.41 | 2.66 |
| first-up, with a trial (1,130 / 1,219) | 2.20 | 2.11 | 2.33 | 2.24 |
| between runs, with a trial (2,355 / 2,349) | 2.27 | 2.17 | 2.31 | 2.23 |
| no trial since the last start (6,305 / 6,725) | 2.18 | 2.18 | 2.22 | 2.22 |
| every runner | 2.36 | 2.19 | 2.35 | 2.24 |

Who leads: the top pick led 39.0% to 39.3% (2024-25) and 40.9% to 41.0% (2025-26); the leader's log
loss 1.811 to 1.767 and 1.778 to 1.745.

And `fit_shape` itself on the same copy (207 s, check models included), its record on 26/27 to 28 Oct
(1,689 runners, 147 races): first call off 2.129 places against shape-1.0's 2.174 and the Speed Map
ladder's 2.301 (z 6.92, was 5.56); its top pick led 42.9% of races against 39.5% and the ladder's
27.9%.

After the deploy the 04:10 `fit_shape --pending` fits shape-1.1 once a meeting has settled (its check
models as well, once: about twice a normal fit), or run it by hand at nice 19. Like the fundamental
model's fit it stands down while the trial archive is short of a season it trains on.

## Not built (separate tickets, or on hold)

The 2D replay of run races and Brett's marking grid (`run_marks`, `race_reads`) — on hold. The
calibration items of the spec's §14. (The Speed Map decision, §13.10, was taken on 31 Dec 2026:
the ladder reads the settle model, through `query/lead`.)
