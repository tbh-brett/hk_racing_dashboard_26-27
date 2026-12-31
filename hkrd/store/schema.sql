-- schema.sql — raw tables are scraped truth, derived tables are rebuildable.
--
-- Raw is never recomputed. Every derived table can be DROPped and rebuilt from
-- raw alone, and carries derive_version so a formula change does not destroy
-- old figures.

PRAGMA foreign_keys = ON;

-- ── raw ──────────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS races (
  race_date  TEXT    NOT NULL,          -- YYYY-MM-DD
  race_no    INTEGER NOT NULL,
  venue      TEXT,                      -- ST | HV
  course     TEXT,                      -- A, B, C, C+3, AWT
  surface    TEXT,                      -- Turf | AWT  (never conflate: AWT was
                                         -- mislabelled Turf in the v4 builder)
  going      TEXT,
  distance   INTEGER,
  race_class TEXT,                      -- 1-5 | G1 G2 G3 | Listed | Griffin Race
                                         -- | 4YO; '0' is the legacy archive's
                                         -- Group race of unknown grade.
                                         -- store/coerce.to_race_class
  race_name  TEXT,
  off_time   TEXT,
  restricted INTEGER,                   -- 1 = eligibility narrower than a
                                         -- rating band: "(Restricted)", the
                                         -- 4YO series, Griffin. NULL = unknown
  no_result  TEXT,                      -- void | abandoned: HKJC called it off and
                                         -- there will be no placings (store/no_result)
  PRIMARY KEY (race_date, race_no)
);

CREATE TABLE IF NOT EXISTS runners (
  race_date         TEXT    NOT NULL,
  race_no           INTEGER NOT NULL,
  horse_no          INTEGER NOT NULL,
  horse_name        TEXT    NOT NULL,   -- the join key. NEVER horse_id.
  place             INTEGER,            -- NULL for WV/UR/PU non-finishers
  place_code        TEXT,               -- the raw token when not a placing
  dead_heat         INTEGER NOT NULL DEFAULT 0,
  finish_time       REAL,               -- seconds
  lengths_behind    REAL,               -- parsed; never pd.to_numeric
  draw              INTEGER,
  jockey            TEXT,
  trainer           TEXT,
  actual_weight     INTEGER,
  declared_weight   INTEGER,
  gear              TEXT,
  rating            INTEGER,
  win_odds          REAL,
  section_times     TEXT,               -- ';'-separated seconds
  running_positions TEXT,               -- space-separated ints
  PRIMARY KEY (race_date, race_no, horse_no),
  FOREIGN KEY (race_date, race_no) REFERENCES races(race_date, race_no)
);

-- What each pool paid. A pool that spans races (DBL TBL DT TT SIXUP) is filed
-- under its LAST race, whose results page is where HKJC settles it;
-- `odds_pool_turnover` files the same pool under its FIRST, so the two do not
-- join on race_no.
--
-- `kind` tells a cross-race pool's dividends apart: `main`, `consolation` (the
-- second horse in the last leg of a double or treble; a Triple Trio's first two
-- legs) and `bonus` (a Six Up's six winners). It is NULL on a single race's
-- pool, which pays one kind, and on a cross-race row stored before 25 Dec 2026
-- until `jobs/repair_dividends` has been over it: those are the rows filed under
-- the wrong pool.
CREATE TABLE IF NOT EXISTS dividends (
  race_date       TEXT    NOT NULL,
  race_no         INTEGER NOT NULL,
  pool            TEXT    NOT NULL,     -- WIN PLACE QIN QPL TRIO TCE FCT QTT F4 | DBL TBL DT TT SIXUP
  combination     TEXT    NOT NULL,     -- as HKJC writes it: see ingest/dividends
  dividend_per_10 REAL,
  kind            TEXT,                 -- main | consolation | bonus
  PRIMARY KEY (race_date, race_no, pool, combination)
);

CREATE TABLE IF NOT EXISTS runner_comments (
  race_date    TEXT    NOT NULL,
  race_no      INTEGER NOT NULL,
  horse_no     INTEGER NOT NULL,
  comment_text TEXT,
  source       TEXT,                    -- 'incident' | 'commentary'
  PRIMARY KEY (race_date, race_no, horse_no, source)
);

-- The highest-value table here. Never deleted, never pruned: odds movement is
-- the only data in this system that cannot be reconstructed after the fact.
CREATE TABLE IF NOT EXISTS odds_snapshots (
  race_date   TEXT    NOT NULL,
  race_no     INTEGER NOT NULL,
  horse_no    INTEGER NOT NULL,
  captured_at TEXT    NOT NULL,         -- ISO8601
  win_odds    REAL,
  place_odds  REAL,
  PRIMARY KEY (race_date, race_no, horse_no, captured_at)
);

-- Quinella and quinella-place matrices, timestamped like the win/place
-- snapshots. Pair ranking is worth about +25 ROI points over taking
-- combinations at random within the pool, so the market's own pair prices are
-- the benchmark any model pair ranking has to be judged against.
CREATE TABLE IF NOT EXISTS odds_pairs (
  race_date   TEXT    NOT NULL,
  race_no     INTEGER NOT NULL,
  pool        TEXT    NOT NULL,     -- QIN | QPL
  horse_a     INTEGER NOT NULL,
  horse_b     INTEGER NOT NULL,     -- always stored with horse_a < horse_b
  captured_at TEXT    NOT NULL,
  odds        REAL,
  PRIMARY KEY (race_date, race_no, pool, horse_a, horse_b, captured_at)
);

-- Doubles: one bet spanning two consecutive races. Leg N couples race N with
-- race N+1, so a card of R races offers R-1 legs.
--
-- horse_first and horse_second are ORDERED and must never be sorted the way
-- odds_pairs sorts horse_a/horse_b. A quinella pair is unordered -- 3 with 7
-- is the same bet as 7 with 3 -- so storing it one way round removes a
-- contradiction. A double is the opposite: first-leg 3 with second-leg 7 is a
-- different bet, at a different price, from 7 then 3, and normalising it would
-- collapse two prices into whichever was written last.
--
-- race_first and race_second are stored rather than derived from leg_no. HKJC
-- publishes them in `leg { races }` and the +1 is only true until a card loses
-- a race.
CREATE TABLE IF NOT EXISTS odds_doubles (
  race_date    TEXT    NOT NULL,
  leg_no       INTEGER NOT NULL,
  race_first   INTEGER,               -- as HKJC publishes them, not derived
  race_second  INTEGER,
  horse_first  INTEGER NOT NULL,      -- runner in the first leg
  horse_second INTEGER NOT NULL,      -- runner in the second leg
  captured_at  TEXT    NOT NULL,
  odds         REAL,
  PRIMARY KEY (race_date, leg_no, horse_first, horse_second, captured_at)
);

-- How much money is in each pool, per race, over time. HKJC calls it
-- `investment`.
--
-- Odds are a RATIO and say nothing about scale: 4.0 in a $91,000 double leg
-- and 4.0 in a $4,300,000 win pool are the same number describing amounts
-- forty times apart. This is the denominator that turns a price into an
-- amount, and a 20% drift into "$210,000 arrived".
--
-- Long format, one row per pool, so HKJC adding a pool needs no migration --
-- the same reason runner_sarr_component is long rather than one column per
-- component.
--
-- NULL turnover is not zero. A pool that has not opened reports null and a
-- pool that is open and untouched reports 0, and a series that conflates them
-- shows money arriving the instant a card opens.
--
-- A cross-race pool (DBL, TBL, DT, TT, SixUP) is filed under the FIRST race of
-- its leg, which is where HKJC's own turnover page shows it. race_no 0 is not
-- a race: it holds the meeting-wide total, which would double-count if it were
-- given a real race number.
CREATE TABLE IF NOT EXISTS odds_pool_turnover (
  race_date   TEXT    NOT NULL,
  race_no     INTEGER NOT NULL,     -- 0 = the meeting total, not a race
  pool        TEXT    NOT NULL,     -- WIN PLA QIN QPL DBL ... | MEETING_TOTAL
  captured_at TEXT    NOT NULL,
  turnover    REAL,                 -- NULL = pool not open, 0 = open and empty
  merged_into TEXT,                 -- mergedPoolId, where money is reported once
  PRIMARY KEY (race_date, race_no, pool, captured_at)
);

-- When HKJC actually shut the betting on a race, as opposed to when the card
-- said it would go off. The two are not the same and the difference is not
-- small: a delayed start moves the real close by minutes, and the capture
-- ladder used to bridge that by simply carrying on for half an hour past the
-- SCHEDULED off on every race. That is ~30 dead win/place captures and ~6 dead
-- pair captures per race -- on a ten-race card, several thousand rows a
-- meeting recording a market that could no longer move.
--
-- The pool's own `sellStatus` is the honest signal, so it is stored the first
-- time a capture sees it stop selling. Recorded rather than recomputed because
-- the capture must not re-derive it on every one of the ~1,400 ticks a day: a
-- closed race is skipped by a local lookup, and never reaches HKJC again.
CREATE TABLE IF NOT EXISTS market_close (
  race_date TEXT    NOT NULL,
  race_no   INTEGER NOT NULL,
  closed_at TEXT    NOT NULL,         -- when a capture first saw it shut
  status    TEXT,                     -- what HKJC called the pool
  PRIMARY KEY (race_date, race_no)
);

-- A BATCH IS (DATE, VENUE, NUMBER). HKJC numbers each venue's batches from 1
-- and two venues trial on the same morning: on 2026-08-25 Sha Tin batch 1 and
-- Conghua batch 1 were two different ten-horse trials. Keyed on (date, number)
-- the table could not say so, and every reader had to remember to add venue
-- itself; by 31 Dec 2026, 98 batches in the archive were two under one number. Venue
-- is NOT NULL because it is part of the key -- a NULL would make every row of
-- its batch distinct from every other and the upsert would never match one.
-- `store/migrate_trials` rebuilds an older table.
CREATE TABLE IF NOT EXISTS trials (
  trial_date        TEXT    NOT NULL,
  trial_no          INTEGER NOT NULL,
  horse_name        TEXT    NOT NULL,
  place             INTEGER,                -- derived: RESULT is empty at
                                            -- source, so it is the LAST
                                            -- running position (question C2)
  finish_time       REAL,
  section_times     TEXT,
  running_positions TEXT,
  venue             TEXT    NOT NULL,       -- ST | HV | CH, read off course
  course            TEXT,                   -- the course name as published
  surface           TEXT,
  distance          INTEGER,                -- published in the batch header;
                                            -- the legacy import dropped it, so
                                            -- no archived trial carries one
  going             TEXT,
  jockey            TEXT,
  trainer           TEXT,
  draw              INTEGER,
  lengths_behind    REAL,
  gear              TEXT,
  comment_text      TEXT,
  PRIMARY KEY (trial_date, venue, trial_no, horse_name)
);
-- A horse's trials: the Form Guide's lines, the card's "latest trial" in the
-- model's scoring key. Seven seasons once backfilled, so not a scan per runner.
CREATE INDEX IF NOT EXISTS ix_trials_horse ON trials(horse_name, trial_date);

-- Veterinary records. One row per NOTE, not per horse: a horse can carry
-- several, and collapsing them to the most recent loses the pattern that makes
-- them worth reading. Nothing is filtered on the way in -- the old scraper
-- scored each note and dropped the ones below a threshold, so a record that
-- existed on the page and did not survive the filter was simply not there.
--
-- KEYED BY THE NOTE, not by the card it was read from. HKJC's vet page lists a
-- declared runner's WHOLE history, so a horse declared three times hands over
-- the same note three times. Keyed on the card as well, each became a row of
-- its own: 2,365 rows held 1,097 notes on 29 Oct 2026, and the Race Day panel
-- listed one January finding three times under a chip reading VET +2.
-- `store/connect._migrate_vet_note_key` folds an older table into this shape.
CREATE TABLE IF NOT EXISTS vet_records (
  race_date    TEXT    NOT NULL,            -- the earliest card the note was
  race_no      INTEGER NOT NULL,            -- read from; provenance, not part
  horse_no     INTEGER,                     -- of what the note is
  horse_name   TEXT    NOT NULL,
  record_date  TEXT    NOT NULL,
  detail       TEXT    NOT NULL,
  passed_date  TEXT,                        -- cleared to race, when given
  category     TEXT,                        -- RESPIRATORY | CARDIAC | PHYSICAL
                                            -- | PERFORMANCE | PROCEDURAL
                                            -- | UNKNOWN
  PRIMARY KEY (horse_name, record_date, detail)
);

-- ── bets ─────────────────────────────────────────────────────────────────────
--
-- The ledger. Design brief 06 Part 1 calls missed bets "the single most
-- important feature" of the Blackbook: without knowing what was BACKED you
-- only ever see the hits, and the book reads as a scrapbook. That comparison
-- is a join from a blackbook horse to these rows, which is why selections are
-- normalised rather than left as a JSON list.

CREATE TABLE IF NOT EXISTS bets (
  bet_id        TEXT PRIMARY KEY,       -- stable id from the legacy log
  bookie_ref    TEXT,                   -- statement reference, for dedup
  account       TEXT,                   -- personal | joint | client
  race_date     TEXT NOT NULL,
  venue         TEXT,
  race_no       INTEGER,                -- NULL for an all-up, which spans races
  bet_type      TEXT NOT NULL,          -- WIN | PLACE | QIN | QPL | ALLUP_* ...
  all_up_formula TEXT,
  stake         REAL NOT NULL,
  returned      REAL,                   -- NULL while unsettled, 0 when it lost
  pnl           REAL,
  status        TEXT NOT NULL,          -- open | settled | void
  hit           INTEGER,                -- 1 | 0 | NULL while open
  settle_method TEXT,                   -- dividend | bookie_statement
  placed_at     TEXT,
  settled_at    TEXT,
  source        TEXT NOT NULL,          -- legacy_log | statement | manual
  notes         TEXT
);

-- One row per horse backed, per leg. This is the table the Blackbook joins to,
-- so a bet on six horses is six rows rather than a list nothing can query.
CREATE TABLE IF NOT EXISTS bet_selections (
  bet_id    TEXT    NOT NULL,
  race_no   INTEGER NOT NULL,           -- the LEG's race, not the bet's
  horse_no  INTEGER NOT NULL,
  leg_no    INTEGER NOT NULL DEFAULT 0, -- 0 for a single-race bet
  is_banker INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (bet_id, race_no, horse_no, leg_no),
  FOREIGN KEY (bet_id) REFERENCES bets(bet_id)
);

CREATE INDEX IF NOT EXISTS ix_bets_date ON bets(race_date, race_no);
CREATE INDEX IF NOT EXISTS ix_bet_sel_race ON bet_selections(race_no, horse_no);

-- A bet the owner took off the ledger, and everything that hung off it.
--
-- REMOVED FROM THE LIVE TABLES, NOT FLAGGED IN THEM. A deleted-flag on `bets`
-- would have to be honoured by every query that reads a bet — the ledger, the
-- summary, seven analysis slices, reconciliation, the raceday ceiling, the
-- account totals, the blackbook's backed-versus-missed — and the one that
-- forgot would go on counting a bet the owner removed, in a P/L figure, with
-- nothing on screen to say so. Taking the rows out makes every existing reader
-- correct by construction.
--
-- NOT LOST. `snapshot` is the bet row and every child row as they stood, so a
-- deletion can be undone exactly — including its statement confirmation, its
-- overrides and its blackbook links, which nothing else could rebuild.
--
-- AND NOT RESURRECTED. The importers re-derive a bet from a file each time
-- they read it, so a deleted statement bet would simply come back on the next
-- import. `bookie_ref`, `race_date` and `bet_type` are the identity the
-- statement importer matches on, kept here so it can recognise one it has been
-- told to leave alone; a bet sheet's and the legacy log's ids are
-- deterministic, so `bet_id` covers those.
CREATE TABLE IF NOT EXISTS bet_deletions (
  bet_id      TEXT PRIMARY KEY,
  deleted_at  TEXT NOT NULL,
  reason      TEXT,
  source      TEXT,
  bookie_ref  TEXT,
  race_date   TEXT,
  bet_type    TEXT,
  snapshot    TEXT NOT NULL      -- JSON: {"bet": {...}, "children": {table: [...]}}
);

-- A field the owner corrected, what it was, and what it became.
--
-- A correction is a fact about the ledger worth keeping — the same reason an
-- overridden guardrail is recorded rather than the bet blocked — and it is
-- also what lets a re-import leave the owner's value standing. An importer
-- re-applies the latest edit of every field the owner touched, and only those:
-- a bet whose account was corrected still takes a new settlement from the next
-- statement, because the settlement was never the owner's to have changed.
CREATE TABLE IF NOT EXISTS bet_edits (
  edit_id    INTEGER PRIMARY KEY AUTOINCREMENT,
  bet_id     TEXT NOT NULL,
  edited_at  TEXT NOT NULL,
  field      TEXT NOT NULL,      -- a `bets` column, or 'selections'
  old_value  TEXT,               -- JSON
  new_value  TEXT                -- JSON
);
CREATE INDEX IF NOT EXISTS ix_bet_edits_bet ON bet_edits(bet_id, field, edit_id);

-- One row per bet a statement was actually read for. Without this, a bet whose
-- bookie reference was recovered out of the legacy log's notes is
-- indistinguishable from one a statement confirmed, and the reconciliation
-- reports every bet as reconciled when two statements out of thirty meetings
-- have been read. Design brief: "Nothing is silently merged."
CREATE TABLE IF NOT EXISTS bet_statement_rows (
  bet_id      TEXT NOT NULL,
  bookie_ref  TEXT NOT NULL,
  source_file TEXT NOT NULL,
  stake       REAL,                     -- as the STATEMENT has it
  returned    REAL,                     -- ditto, before any apportioning
  imported_at TEXT NOT NULL,
  PRIMARY KEY (bet_id, source_file),
  FOREIGN KEY (bet_id) REFERENCES bets(bet_id)
);

-- ── blackbook ────────────────────────────────────────────────────────────────
--
-- A hypothesis tracker, not a list of favourites: every entry is a claim that
-- this horse will run better than its public form suggests, for a stated
-- reason. The page's job is to show whether those claims pay off.

-- A thesis ENDS when it is retired, and only then. There is no expiry date:
-- a 90-day clock closed entries nobody had decided anything about, and read on
-- screen as a second way of saying "retired" beside the button that says it.
-- `closed_date` is the day the decision was taken, which is what an archived
-- card needs to answer "was I watching this horse THAT day" — the one job the
-- expiry date was actually doing.
CREATE TABLE IF NOT EXISTS blackbook (
  id           TEXT PRIMARY KEY,     -- bb_0001 in the legacy export
  horse_name   TEXT NOT NULL,        -- the join key, as everywhere else
  added_date   TEXT NOT NULL,
  closed_date  TEXT,                 -- NULL while the thesis is still running
  closed_reason TEXT,                -- why it was closed, in the owner's words
  status       TEXT NOT NULL,        -- active | won_out | retired
  reasoning    TEXT,                 -- the thesis STANDING NOW
  confidence   TEXT,                 -- low | medium | high
  source_race  TEXT,                 -- 'YYYY-MM-DD Rn', the run that prompted it
  source_date  TEXT,
  source_race_no INTEGER,
  -- Who booked it: 'owner', or 'system' for an entry `jobs/auto_book` wrote
  -- off a meeting's results or a trial day. It never changes. Adopting a
  -- system entry sets `adopted_date` and leaves the origin alone, so the
  -- system's record stays whole (it is the control group for the owner's own
  -- picks) while the owner's record gains the horses they chose to keep.
  origin       TEXT NOT NULL DEFAULT 'owner',
  adopted_date TEXT,
  -- The day the owner said "keep following it" after it went stale
  -- (`query/book_tier.TESTED_STARTS` starts since it was booked). Its starts
  -- are counted again from here; the entry, its date and its record are not
  -- touched.
  renewed_date TEXT,
  -- 'memo' when the user typed a date, 'matched' when it was recovered from the
  -- horse's own runs, 'system' when `jobs/auto_book` wrote it. The page must be
  -- able to tell them apart.
  source_date_from TEXT
);

-- One row per meeting or trial day the automatic blackbook has read, written
-- by `jobs/auto_book`. It is what makes that pass one-off: a day with a row
-- here is never read again, so an entry the owner dismissed is not written
-- back the next night. Not derived — what it records is a decision that was
-- taken on the data as it stood, like `screen_pick`.
CREATE TABLE IF NOT EXISTS auto_book_pass (
  kind        TEXT    NOT NULL,       -- results | trials
  source_date TEXT    NOT NULL,       -- the meeting or the trial day
  ran_at      TEXT    NOT NULL,       -- ISO timestamp, UTC
  -- results only: 'full' when HKJC's comments on running were in, 'stewards'
  -- when the backstop ran it on the stewards' report and sectionals alone.
  basis       TEXT    NOT NULL,
  considered  INTEGER NOT NULL,       -- runners read
  flagged     INTEGER NOT NULL,       -- runners that cleared a rule
  picked      INTEGER NOT NULL,       -- the top of those, after the cap
  added       INTEGER NOT NULL,       -- entries written
  in_book     TEXT,                   -- picked, but already followed: csv
  PRIMARY KEY (kind, source_date)
);

-- The circumstances a thesis depends on: "1200-1400m, on Turf, drawn 6 or
-- lower". Rows are ANDed; an entry with none is met by every run, which is
-- what the whole book was before this existed.
--
-- Every `kind` is a column the archive already holds and `query/slices` already
-- groups by, so a condition means the same thing here as it does on Lookup and
-- nothing new has to be derived to check one.
--
-- This replaces `pref_distance`, `pref_surface` and `pref_jockey`, which the
-- legacy import wrote and NOTHING read — the only two lines in the codebase
-- that named those columns were the two that wrote them. So an entry could say
-- what it wanted and no page ever asked whether today was that day.
CREATE TABLE IF NOT EXISTS blackbook_trigger (
  trigger_id INTEGER PRIMARY KEY AUTOINCREMENT,
  id         TEXT    NOT NULL,
  kind       TEXT    NOT NULL,   -- query/triggers.KINDS
  op         TEXT    NOT NULL,   -- is | in | <= | >= | between
  value      TEXT    NOT NULL,
  FOREIGN KEY (id) REFERENCES blackbook(id)
);

CREATE INDEX IF NOT EXISTS ix_blackbook_trigger ON blackbook_trigger(id);

-- Every time an entry opened, closed or reopened, and what was said about it.
--
-- `blackbook.reasoning` is the thesis standing NOW, which is the right thing
-- for the row to print and the wrong thing to keep the only copy of: reopening
-- a horse on a new reason overwrote the reason it was booked for in the first
-- place, and the record of a thesis that failed is the most useful thing the
-- book holds. The current reasoning is the head of this list, not a substitute
-- for it.
-- Its own key, like `bet_edits`, and NOT (id, changed_at): retiring an entry
-- and reopening it in the same second are two decisions, and a composite key
-- on the timestamp silently kept only the first of them.
CREATE TABLE IF NOT EXISTS blackbook_status_log (
  log_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  id          TEXT    NOT NULL,
  changed_at  TEXT    NOT NULL,      -- ISO timestamp, UTC
  from_status TEXT,                  -- NULL for the row that opened the entry
  to_status   TEXT    NOT NULL,
  reason      TEXT,                  -- why it closed, or the NEW thesis on reopen
  reasoning   TEXT,                  -- the thesis that was standing at the time
  FOREIGN KEY (id) REFERENCES blackbook(id)
);

CREATE INDEX IF NOT EXISTS ix_blackbook_log ON blackbook_status_log(id, changed_at);

CREATE TABLE IF NOT EXISTS blackbook_tags (
  id  TEXT NOT NULL,
  tag TEXT NOT NULL,
  PRIMARY KEY (id, tag),
  FOREIGN KEY (id) REFERENCES blackbook(id)
);

-- Hand-written observations about a run since booking. Kept separate from the
-- runs themselves, which are derived: 171 of 196 legacy entries had no
-- recorded performance at all, because logging one relied on remembering to.
CREATE TABLE IF NOT EXISTS blackbook_notes (
  id          TEXT    NOT NULL,
  race_date   TEXT    NOT NULL,
  race_no     INTEGER,
  finish      TEXT,
  model_rank  INTEGER,
  verdict     TEXT,                  -- VALIDATED | PARTIAL | MISSED
  notes       TEXT,
  PRIMARY KEY (id, race_date, race_no),
  FOREIGN KEY (id) REFERENCES blackbook(id)
);

-- An observation about ONE run. Design brief 06 Part 0 keeps this distinct from
-- a blackbook entry: a note is a record of what happened, an entry is a
-- judgement that the horse is worth following. Most notes are records, so a
-- note must never auto-create an entry — promotion is a deliberate step.
CREATE TABLE IF NOT EXISTS run_notes (
  horse_name TEXT    NOT NULL,
  race_date  TEXT    NOT NULL,
  race_no    INTEGER NOT NULL,
  note       TEXT    NOT NULL,
  written_at TEXT    NOT NULL,
  PRIMARY KEY (horse_name, race_date, race_no)
);

-- An observation about ONE TRIAL. Its own table, not a row in `run_notes`.
--
-- A trial is not a run: it has a batch number where a race has a race number,
-- and the two share a date. Filed together, a note on the second trial of a
-- morning and a note on race 2 that afternoon would collide on the primary
-- key, and whichever was written second would silently replace the other.
-- They are also different KINDS of observation — "cruised, never asked" is a
-- statement about intent, which is what a trial is for, and it must not read
-- as a comment on a race the horse ran.
--
-- No venue in the key, unlike `trials`, and none is needed: the note is about
-- a HORSE, and a horse trials once a morning. Measured 26 Oct 2026: no horse
-- in 9,890 trial rows trialled twice on one date, and each of the 135 notes
-- matches exactly one trial row.
CREATE TABLE IF NOT EXISTS trial_notes (
  horse_name TEXT    NOT NULL,
  trial_date TEXT    NOT NULL,
  trial_no   INTEGER NOT NULL,
  note       TEXT    NOT NULL,
  written_at TEXT    NOT NULL,
  -- Two optional taps beside the words, so "was it asked, and what did it
  -- find" is read as the owner meant it rather than guessed from wording:
  -- notes on horses asked and responding beat the tote by the most of any
  -- (docs/book-tiers.md). NULL is "not said", never "no".
  asked      INTEGER,                 -- 1 asked | 0 not asked
  response   TEXT,                    -- strong | fair | none
  PRIMARY KEY (horse_name, trial_date, trial_no)
);

-- What a run note or a trial note said before its words were changed, and when that
-- was written. A note counts for a race only if it was written before it, and new
-- words are a new date, so without this a correction after the horse had run again
-- took the note away from the race it had been there for. Each race reads the words
-- that stood at its own off (`query/note_history`). RAW: a version is written once
-- and never changed; deleting the note deletes its versions with it.
CREATE TABLE IF NOT EXISTS note_history (
  kind       TEXT    NOT NULL,        -- run | trial
  horse_name TEXT    NOT NULL,
  noted_date TEXT    NOT NULL,        -- the run's or the trial's day
  noted_no   INTEGER NOT NULL,        -- race number, or batch number
  note       TEXT    NOT NULL,
  written_at TEXT    NOT NULL,
  asked      INTEGER,                 -- a trial note's two taps, as they stood
  response   TEXT,
  PRIMARY KEY (kind, horse_name, noted_date, noted_no, written_at)
);

CREATE TABLE IF NOT EXISTS blackbook_tag_definitions (
  tag        TEXT PRIMARY KEY,
  definition TEXT
);

CREATE INDEX IF NOT EXISTS ix_blackbook_horse ON blackbook(horse_name, status);

-- ── derived ──────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS runner_pace (
  race_date      TEXT    NOT NULL,
  race_no        INTEGER NOT NULL,
  horse_no       INTEGER NOT NULL,
  sec_400        TEXT,
  early_pace     REAL,
  late_pace      REAL,
  early_dev      REAL,                  -- vs RACE MEDIAN, not a par
  late_dev       REAL,
  ssi            REAL,
  pace_style     TEXT,                  -- Leader|On-Pace|Midfield|Closer
  derive_version TEXT    NOT NULL,
  computed_at    TEXT,
  PRIMARY KEY (race_date, race_no, horse_no)
);

CREATE TABLE IF NOT EXISTS runner_et (
  race_date      TEXT    NOT NULL,
  race_no        INTEGER NOT NULL,
  horse_no       INTEGER NOT NULL,
  et             REAL,
  et_level       TEXT,
  et_n_eff       INTEGER,               -- EFFECTIVE sample size, not cell n
  et_shrunk      INTEGER,
  sec_vs_par     REAL,
  len_vs_par     REAL,
  sec_vs_race    REAL,
  len_vs_race    REAL,
  figure         REAL,                  -- 100 + lengths ahead of mid-field (et-v6.0)
  time_figure    REAL,                  -- 100 = par; what `figure` was to et-v5.0
  confidence     TEXT,                  -- low | medium | high, of the PAR
  derive_version TEXT    NOT NULL,
  PRIMARY KEY (race_date, race_no, horse_no)
);

CREATE TABLE IF NOT EXISTS runner_sarr (
  race_date      TEXT    NOT NULL,
  race_no        INTEGER NOT NULL,
  horse_no       INTEGER NOT NULL,
  sarr           REAL,
  sarr_rank      INTEGER,
  n_prior        INTEGER,
  derive_version TEXT    NOT NULL,
  PRIMARY KEY (race_date, race_no, horse_no)
);

-- What the score is made of. Long rather than nine columns, because the term
-- list is a property of the model and not of the table: adding one must not
-- need a migration. Written by the same call that produces the score, so the
-- components on screen always sum to the number beside them.
CREATE TABLE IF NOT EXISTS runner_sarr_component (
  race_date    TEXT    NOT NULL,
  race_no      INTEGER NOT NULL,
  horse_no     INTEGER NOT NULL,
  component    TEXT    NOT NULL,   -- fmrp | lsa | traj | esz | wpr | style | ...
  contribution REAL    NOT NULL,   -- signed, already multiplied by the weight
  PRIMARY KEY (race_date, race_no, horse_no, component),
  FOREIGN KEY (race_date, race_no, horse_no)
    REFERENCES runner_sarr(race_date, race_no, horse_no)
);

CREATE TABLE IF NOT EXISTS runner_tags (
  race_date  TEXT    NOT NULL,
  race_no    INTEGER NOT NULL,
  horse_no   INTEGER NOT NULL,
  tag        TEXT    NOT NULL,
  confidence REAL,
  PRIMARY KEY (race_date, race_no, horse_no, tag)
);

-- ── operations ───────────────────────────────────────────────────────────────

-- What the scheduled jobs did, and when. Not a log file: on a deployed box the
-- question "is the data stale, or did Wednesday's scrape fail?" has to be
-- answerable from the dashboard itself, by the person who owns it, without a
-- terminal. The health endpoint reads this table and the last row is the
-- answer.
--
-- Kept deliberately small. It records the OUTCOME of a run, not its output —
-- the counts live in the tables the run wrote, and duplicating them here would
-- create the second copy of a number this package exists to avoid.
CREATE TABLE IF NOT EXISTS job_runs (
  job         TEXT    NOT NULL,          -- nightly | scrape_meeting | derive_all
  started_at  TEXT    NOT NULL,          -- ISO-8601 UTC
  finished_at TEXT,                      -- NULL while running, or if killed
  ok          INTEGER,                   -- 1 | 0 | NULL if it never finished
  detail      TEXT,                      -- one line, the same the CLI prints
  PRIMARY KEY (job, started_at)
);

CREATE INDEX IF NOT EXISTS ix_job_runs_recent ON job_runs(job, started_at DESC);

-- ── bet entry ────────────────────────────────────────────────────────────────
-- Design brief 06 Part 2 and 07 §3. A guardrail FLAGS, it never blocks, and the
-- override is the useful record: "reviewing which flags were overridden and how
-- those bets performed is a genuine analysis, and it's only possible if the
-- override is logged rather than the bet blocked." So a fired guardrail that the
-- user went past writes a row here, keyed to the bet it was fired against.
CREATE TABLE IF NOT EXISTS bet_overrides (
  bet_id        TEXT    NOT NULL,
  flag          TEXT    NOT NULL,        -- raceday_ceiling | max_combinations | ...
  detail        TEXT,                    -- what the flag said at the time
  overridden_at TEXT    NOT NULL,        -- ISO-8601 UTC
  PRIMARY KEY (bet_id, flag),
  FOREIGN KEY (bet_id) REFERENCES bets(bet_id)
);

-- The thresholds those guardrails read. One row per key so a value can change
-- without a migration, and so the interface can show what it is warning against
-- rather than asserting a number the user never set.
CREATE TABLE IF NOT EXISTS bet_settings (
  key        TEXT PRIMARY KEY,           -- raceday_ceiling | max_combinations
  value      REAL NOT NULL,
  updated_at TEXT
);

-- Which thesis a bet was placed ON, recorded at entry rather than inferred.
-- backed-versus-missed already derives a link structurally, from the selection
-- join: that answers "was this booked horse backed". This answers a different
-- question -- "was this bet placed BECAUSE of that entry" -- and only the user
-- knows it, so it is captured when the ticket is built or not at all.
-- A separate table rather than a column on `bets`: the schema is applied as
-- CREATE ... IF NOT EXISTS, so a new column would never reach a database that
-- already has the table, while a new table does.
CREATE TABLE IF NOT EXISTS bet_blackbook_links (
  bet_id   TEXT NOT NULL,
  entry_id TEXT NOT NULL,
  PRIMARY KEY (bet_id, entry_id),
  FOREIGN KEY (bet_id) REFERENCES bets(bet_id),
  FOREIGN KEY (entry_id) REFERENCES blackbook(id)
);

CREATE INDEX IF NOT EXISTS ix_bets_account_date ON bets(account, race_date);

-- ── the pre-race speed map ───────────────────────────────────────────────────
-- Where each runner is projected to be at the first call, written BEFORE the
-- race. A job writes it rather than a query computing it live: building a SARR
-- profile per runner over 21k annotated runs is tens of seconds, which is fine
-- once a night and impossible inside a request.
--
-- `settle` and `settle_band` are NULLABLE on purpose. A horse with no gate, or
-- with fewer than the two prior runs a profile needs, gets NULL and is named on
-- the page as an absence. A zero would read as "breaks at field average", which
-- is a claim about a horse we know nothing about.
CREATE TABLE IF NOT EXISTS runner_projection (
  race_date      TEXT    NOT NULL,
  race_no        INTEGER NOT NULL,
  horse_no       INTEGER NOT NULL,
  esz            REAL,               -- the SARR profile trait, signed, lower = quicker
  esz_rank       REAL,               -- within-race percentile, 0 = quickest away
  ndraw          REAL,               -- (draw - 1) / (field_size - 1)
  draw_score     REAL,               -- derive/draw, centred
  settle         REAL,               -- projected normalised first-call position
  settle_band    TEXT,               -- LEAD | PACE | MID | BACK
  style          TEXT,               -- habitual profile style
  n_prior        INTEGER,
  field_size     INTEGER NOT NULL,   -- the declared field both axes are scaled by
  derive_version TEXT    NOT NULL,
  PRIMARY KEY (race_date, race_no, horse_no)
);

-- ── indexes ──────────────────────────────────────────────────────────────────
-- History is looked up by horse across dates constantly (form guide, lookup,
-- horse page); the meeting index serves race day.

CREATE INDEX IF NOT EXISTS ix_runners_horse ON runners(horse_name, race_date);
CREATE INDEX IF NOT EXISTS ix_runners_date  ON runners(race_date);
CREATE INDEX IF NOT EXISTS ix_snap_race     ON odds_snapshots(race_date, race_no, captured_at);
CREATE INDEX IF NOT EXISTS ix_dbl_leg       ON odds_doubles(race_date, leg_no, captured_at);
CREATE INDEX IF NOT EXISTS ix_turnover_race ON odds_pool_turnover(race_date, race_no, captured_at);

-- ── the tips layer ───────────────────────────────────────────────────────────
-- What other people SAID about a runner: its trainer and jockey, and the
-- tipsters. Raw, because none of it can be rebuilt from anything here, but
-- not scraped truth either -- which is why it is four tables of its own and
-- not columns on `runners`, the table every derived figure is rebuilt from.
-- docs/handover/tips-layer/SPEC.md has the rest.

-- English <-> Chinese horse names. LOAD-BEARING: 賽馬Fact Check names horses
-- in Chinese and never gives a number, so without this there is no path from
-- its transcripts to `runners`. The legacy `horsename_zh` died in May.
--
-- Paired on the BRAND NUMBER read off the English and Chinese cards together,
-- never on horse_no against whatever `runners` holds: a meeting stored from
-- the wrong page (jobs/repair_meeting) would pair one horse's English name
-- with another's Chinese one, and this table only grows.
CREATE TABLE IF NOT EXISTS horse_name_zh (
  horse_name TEXT PRIMARY KEY,         -- the English name, the join key
  name_zh    TEXT NOT NULL,
  brand_no   TEXT,
  source     TEXT NOT NULL,            -- racecard_zh | odds_changes | manual
  seen_at    TEXT NOT NULL             -- the latest card it was read off
);
CREATE INDEX IF NOT EXISTS ix_hnz_zh ON horse_name_zh(name_zh);

-- What the connections said. Not filed with the tipsters: a trainer has
-- information nobody else has and a reason to be optimistic, so "he might
-- find it a little bit tough" from the man who trains the horse outweighs the
-- same sentence from a columnist. Filed together they average out.
--
-- race_no and horse_no are NULLABLE ON PURPOSE. A quote nobody could pin to a
-- runner is still worth showing at race level; a NOT NULL here is how a wrong
-- horse ends up carrying a trainer's endorsement. The foreign keys only bite
-- when the number is there, which is exactly when it has to be real.
CREATE TABLE IF NOT EXISTS connections_quote (
  quote_id     TEXT    PRIMARY KEY,   -- '<video_id>:<int(t_start)>', ':s' for a section
  race_date    TEXT    NOT NULL,
  race_no      INTEGER,               -- NULL when unresolved
  horse_no     INTEGER,               -- NULL when unresolved
  horse_said   TEXT,                  -- the name as the source gave it
  speaker      TEXT,
  role         TEXT    NOT NULL,      -- trainer | jockey | presenter | analyst
  quote        TEXT    NOT NULL,      -- verbatim, in its original language
  quote_en     TEXT,                  -- translation when the original is Chinese
  topic        TEXT,                  -- fitness|draw|plan|trial|class|doubt|gear
  stance       TEXT,                  -- positive | negative | neutral
  source       TEXT    NOT NULL,      -- rtw_interview | rtw_preview | factcheck | bryan
  video_id     TEXT,
  t_start      REAL,                  -- seconds, so the link jumps to the answer
  caption_kind TEXT,                  -- manual | asr: a quality tier, never averaged
  confidence   REAL,                  -- the resolver's own 0..1
  extracted_by TEXT    NOT NULL,      -- 'llm:<model>@<prompt>' | 'rule:<name>'
  url          TEXT    NOT NULL,
  fetched_at   TEXT    NOT NULL,
  FOREIGN KEY (race_date, race_no) REFERENCES races(race_date, race_no),
  FOREIGN KEY (race_date, race_no, horse_no)
    REFERENCES runners(race_date, race_no, horse_no)
);
CREATE INDEX IF NOT EXISTS ix_cq_runner
  ON connections_quote(race_date, race_no, horse_no);

-- Who tipped what. A selection is always a runner -- there is no such thing
-- as a pick of nothing -- so here the numbers are required.
--
-- `caption_kind` is 'asr' for a pick HEARD through speech-to-text: the number
-- was spoken and the name came out mangled (紅外嚇 for 紅愛舍). Recorded, on
-- the owner's say-so, and marked so the card can say how it was obtained.
CREATE TABLE IF NOT EXISTS tipster_selection (
  source       TEXT    NOT NULL,      -- oncc | stheadline | threads | factcheck
  tipster      TEXT    NOT NULL,      -- 西門獨 | 諸葛數 | 王子 | 分析師 | 譚朗蔚
  race_date    TEXT    NOT NULL,
  race_no      INTEGER NOT NULL,
  horse_no     INTEGER NOT NULL,
  pick_rank    INTEGER,               -- 1 = top pick; NULL if unranked
  note         TEXT,                  -- the tipster's own words, where any
  name_seen    TEXT,                  -- published name, a checksum only
  caption_kind TEXT,                  -- NULL (printed) | manual | asr (heard)
  url          TEXT,
  published_at TEXT,
  fetched_at   TEXT    NOT NULL,
  PRIMARY KEY (source, tipster, race_date, race_no, horse_no),
  FOREIGN KEY (race_date, race_no, horse_no)
    REFERENCES runners(race_date, race_no, horse_no)
);
CREATE INDEX IF NOT EXISTS ix_ts_runner
  ON tipster_selection(race_date, race_no, horse_no);

-- What did not resolve, and why. Read as a count on the ops page: a climbing
-- count is a layout or caption change announcing itself, where a silent best
-- guess would have been a wrong horse with a trainer's quote under it.
CREATE TABLE IF NOT EXISTS tips_quarantine (
  quarantine_id TEXT PRIMARY KEY,     -- sha1 of source + raw, so a re-push dedups
  source        TEXT NOT NULL,
  race_date     TEXT,
  race_no       INTEGER,
  raw           TEXT NOT NULL,
  reason        TEXT NOT NULL,        -- no_runner | no_race | name_unknown
                                      -- | name_mismatch | low_confidence | unparsed
  url           TEXT,
  fetched_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_tq_date ON tips_quarantine(race_date, source);

-- What the Screen said about a race it was never fitted on, kept once the
-- result is in (jobs/record_screen). The sources' record reads it beside the
-- tipsters'. Not a derived table: the Screen's weights move when it is
-- refitted, and recomputing would rescore every race it has already been
-- judged on with weights that were not the ones in force. So the FIRST row
-- written for a runner is the one kept, and nothing rewrites it.
-- Where each import came from, from HKJC's "Intro to New Horses"
-- (ingest/newhorse). One row per horse, written for the race it was first
-- declared for and never revised by HKJC. Raw: none of it can be rebuilt
-- from anything else here. Covers the imports from 2025/26 on, which is as
-- far back as the site goes. `agents` is every bloodstock agent the profile
-- names, comma-separated; `about` is the profile's own paragraph, kept so a
-- field the rules could not read is still there to be read.
CREATE TABLE IF NOT EXISTS horse_background (
  horse_name       TEXT PRIMARY KEY,   -- the join key, as on the card
  brand_no         TEXT,
  profiled_for     TEXT NOT NULL,      -- the race date the profile was written for
  path             TEXT NOT NULL,      -- the profile's address in HKJC's index
  url              TEXT NOT NULL,
  origin           TEXT,               -- where it was foaled
  import_type      TEXT NOT NULL,      -- PP (raced) | PPG (unraced) | ISG (HKJC sale)
  sire             TEXT,
  dam              TEXT,
  sire_hk_starters INTEGER,
  sire_hk_winners  INTEGER,
  sale_kind        TEXT,               -- of its highest sale: weanling | yearling | 2yo ...
  sale_ccy         TEXT,
  sale_amount      REAL,
  sale_aud         REAL,               -- approximate, for banding only
  sales_text       TEXT,
  prev_name        TEXT,
  prev_trainer     TEXT,
  prev_owner       TEXT,
  buyer            TEXT,
  prev_country     TEXT,               -- where it was TRAINED before import
  agents           TEXT,
  overseas_starts  INTEGER,
  overseas_wins    INTEGER,
  trial_won        INTEGER,            -- unraced imports only: won a trial or jump-out
  about            TEXT,
  fetched_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_hb_path ON horse_background(path);

CREATE TABLE IF NOT EXISTS screen_pick (
  race_date   TEXT    NOT NULL,
  race_no     INTEGER NOT NULL,
  horse_no    INTEGER NOT NULL,
  rank        INTEGER NOT NULL,       -- 1 = the Screen's first, by place chance
  win_pct     REAL,
  place_pct   REAL,
  tier        TEXT,                   -- SHORTLIST | CASE | FIELD
  version     TEXT    NOT NULL,       -- model/screen VERSION
  fitted      TEXT    NOT NULL,       -- the date its weights were fitted
  recorded_at TEXT    NOT NULL,
  PRIMARY KEY (race_date, race_no, horse_no),
  FOREIGN KEY (race_date, race_no, horse_no)
    REFERENCES runners(race_date, race_no, horse_no)
);

-- Fixed-odds prices from Australian bookmakers, beside the HKJC tote. Raw,
-- and like odds_snapshots never pruned: a fixed price is only worth
-- comparing at the moment it was on offer, and the history cannot be
-- fetched again once the market has moved on.
--
-- A fixed price is LOCKED when taken; the tote pays the final dividend
-- whatever it showed when the bet went on (AGENTS.md, Betting rules). That
-- is the whole reason to compare them: a fixed price above the tote's fair
-- value is value that can actually be captured.
CREATE TABLE IF NOT EXISTS fixed_odds (
  bookmaker   TEXT    NOT NULL,       -- ladbrokes | unibet | …
  race_date   TEXT    NOT NULL,
  race_no     INTEGER NOT NULL,
  horse_no    INTEGER NOT NULL,       -- the bookmaker's number, checked
  captured_at TEXT    NOT NULL,       --   against the card on the way in
  win         REAL,                   -- NULL: no price offered
  place       REAL,
  scratched   INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (bookmaker, race_date, race_no, horse_no, captured_at)
);
CREATE INDEX IF NOT EXISTS ix_fixed_race
  ON fixed_odds(race_date, race_no, bookmaker, captured_at);

-- HKJC's course standard times and reference sectionals, per course, distance
-- and class: "the time that could be expected to be achieved by a winner in
-- the class on good going" (ingest/standards). The reference race pace is read
-- against. class_key is HKJC's row: G (every Group race), 1-5, Griffin Race.
CREATE TABLE IF NOT EXISTS standard_times (
  venue         TEXT    NOT NULL,     -- ST | HV
  surface       TEXT    NOT NULL,     -- Turf | AWT
  distance      INTEGER NOT NULL,
  class_key     TEXT    NOT NULL,
  standard_time REAL    NOT NULL,     -- seconds
  sections      TEXT,                 -- ';'-joined seconds, first section first
  updated       TEXT,                 -- HKJC's "Last Update on"
  fetched_at    TEXT    NOT NULL,
  PRIMARY KEY (venue, surface, distance, class_key)
);

-- How fast each race was run: its leader's time to the 800m-to-go mark
-- against the HKJC standard for its course, distance and class, scaled by the
-- day's track speed (derive/tempo). Derived and droppable: jobs/rebuild_tempo.
CREATE TABLE IF NOT EXISTS race_tempo (
  race_date       TEXT    NOT NULL,
  race_no         INTEGER NOT NULL,
  standard_class  TEXT,               -- the HKJC row read against
  standard_exact  INTEGER,            -- 0 when a neighbouring class stood in
  leader_sections TEXT,               -- the leader's time for each section
  early_to        INTEGER,            -- metres to go the early reading runs to
  early_time      REAL,
  early_std       REAL,               -- the standard, scaled by the day
  variant         REAL,               -- the day's track speed, NULL = unknown
  variant_source  TEXT,               -- 'day' (its other races) | 'recent' (the surface's last meetings)
  early_allow     REAL,               -- the share of the day added to the early standard (tempo-2.0)
  early_dev       REAL,               -- seconds; negative = faster
  early_dev_400   REAL,               -- per 400m of the early reading
  late_time       REAL,
  late_std        REAL,
  late_dev        REAL,
  band            TEXT,               -- Very Fast | Fast | Neutral | Slow | Very Slow
  derive_version  TEXT    NOT NULL,
  PRIMARY KEY (race_date, race_no)
);


-- The fundamental model (jobs/fit_gbm): one row per fit, the model itself as
-- LightGBM's text dump, so it lives in the one file and rides Litestream with
-- everything else. NOT derived -- a fit is only reproducible with the same
-- library build (params_json records it) -- so never dropped with the rest.
-- `promoted` = 1 on the one row the pages read; `promoted_at` stays on every
-- row that was ever live. `record_json` holds the walk-forward record and the
-- gate's verdict on this fit.
CREATE TABLE IF NOT EXISTS gbm_models (
  version          TEXT PRIMARY KEY,      -- 'gbm-1.0+2026-09-27': recipe + trained through
  kind             TEXT    NOT NULL,      -- 'fundamental' (phase 2 adds 'anchored')
  trained_through  TEXT    NOT NULL,      -- last race_date in the training set
  features_version TEXT    NOT NULL,      -- derive/features.DERIVE_VERSION
  params_json      TEXT    NOT NULL,      -- model/gbm.recipe(): params, rounds, lightgbm
  rounds           INTEGER NOT NULL,
  model_text       TEXT    NOT NULL,      -- '' once superseded without being live
  place_model_text TEXT,                  -- the place model beside it (gbm-1.2); NULL before
  record_json      TEXT    NOT NULL,
  promoted         INTEGER NOT NULL DEFAULT 0,
  promoted_at      TEXT,
  created_at       TEXT    NOT NULL
);

-- What the fundamental model said about each declared runner (jobs/score_gbm).
-- Two rows a runner. 'card' is the first score, when the card landed: written
-- once and never rewritten, the night-before read on the record before any
-- price existed. 'latest' is rewritten whenever the card's inputs (field,
-- riders, weights, body weights, going) or the live model change, and stops
-- when the race is run -- so at the off it is what the page showed. NOT
-- droppable like a derived table: neither row can be rebuilt as it stood, only
-- replayed (jobs/replay_gbm). p_win sums to 1 over the field scored; a
-- scratching after that is renormalised by the reader (query/gbm).
CREATE TABLE IF NOT EXISTS runner_gbm (
  race_date      TEXT    NOT NULL,
  race_no        INTEGER NOT NULL,
  horse_no       INTEGER NOT NULL,
  stage          TEXT    NOT NULL,      -- card | latest
  p_win          REAL    NOT NULL,
  p_place        REAL,                  -- Harville-Henery on p_win (derive/probability)
  contrib_json   TEXT,                  -- the twelve groups, log x vs this field
  facts_json     TEXT,                  -- what the flags read, and what was assumed
  model_version  TEXT    NOT NULL,
  derive_version TEXT    NOT NULL,
  inputs_key     TEXT    NOT NULL,      -- the card's declared facts + model, hashed
  scored_at      TEXT    NOT NULL,
  horse_name     TEXT,                  -- the horse scored: a standby takes the number it replaces
  PRIMARY KEY (race_date, race_no, horse_no, stage)
);


-- ---- Race shape (racesim-SPEC section 3). ----------------------------------
-- The 2D trip of each run, from the Comments on Running (derive/trip, written by
-- jobs/rebuild_trip). Derived and droppable: rebuilt from runner_comments and
-- runners. A lane is NULL when the comment does not state it -- never the rail --
-- and HKJC's placeholder comment is no comment (has_comment 0). `phases_json` is
-- the replay's fuller reading, the comment and the stewards' report merged.
CREATE TABLE IF NOT EXISTS runner_trip (
  race_date TEXT NOT NULL, race_no INTEGER NOT NULL, horse_no INTEGER NOT NULL,
  has_comment      INTEGER NOT NULL,
  lane_settle REAL, lane_mid REAL, lane_turn REAL, lane_straight REAL,
  nocover_settle INTEGER, nocover_mid INTEGER, nocover_turn INTEGER, nocover_straight INTEGER,
  stated INTEGER, wide3_pre INTEGER, nocover_pre INTEGER, rail_pre INTEGER, lane_max_pre REAL,
  wide_straight INTEGER,
  slow_bad INTEGER, slow_mild INTEGER, traffic_pre INTEGER, traffic_straight INTEGER,
  run_way          TEXT,               -- 'round' | 'through' | NULL
  run_from         INTEGER,            -- metres to go the run started, when the comment says
  phases_json      TEXT NOT NULL,
  derive_version   TEXT NOT NULL,
  PRIMARY KEY (race_date, race_no, horse_no)
);
-- The stewards' contacts, placed on the course (derive/contacts). Derived.
CREATE TABLE IF NOT EXISTS race_trip (
  race_date TEXT NOT NULL, race_no INTEGER NOT NULL,
  events_json    TEXT NOT NULL,
  derive_version TEXT NOT NULL,
  PRIMARY KEY (race_date, race_no)
);

-- The four shape models (jobs/fit_shape): early position, P(lead), settling lane,
-- P(no cover). Kept by version like gbm_models; never dropped with the derived
-- tables, because a fit is only reproducible with the same library build. Two
-- kinds of version: 'shape-1.0+2026-10-21' (trained through that meeting: what
-- cards are scored with) and 'shape-1.0+check-2025' (one a season: each seed's
-- rounds, and models that stop at the season before, which the season so far is
-- checked against). Only the newest fit of each keeps its boosters.
CREATE TABLE IF NOT EXISTS shape_models (
  version         TEXT NOT NULL,
  kind            TEXT NOT NULL CHECK (kind IN ('early','lead','lane','nocover')),
  trained_through TEXT NOT NULL,
  params_json     TEXT NOT NULL,       -- params, seeds, rounds per seed, lightgbm version
  model_gz        BLOB NOT NULL,       -- gzip of a JSON list: one LightGBM dump per seed
  record_json     TEXT NOT NULL,       -- the season-so-far checks, recomputed at each fit
  created_at      TEXT NOT NULL,
  PRIMARY KEY (version, kind)
);
-- What the shape models say about each declared runner still to run (jobs/score_shape).
-- Derived: rebuildable from raw and shape_models. `inputs_key` fingerprints the
-- card's declared facts and the model, so an unchanged card is never re-scored.
CREATE TABLE IF NOT EXISTS runner_shape (
  race_date TEXT NOT NULL, race_no INTEGER NOT NULL, horse_no INTEGER NOT NULL,
  pred_early REAL, p_lead REAL, exp_lane REAL, p_nocover REAL,
  slow_rate REAL, n_prior INTEGER,
  model_version TEXT NOT NULL, inputs_key TEXT NOT NULL, scored_at TEXT NOT NULL,
  PRIMARY KEY (race_date, race_no, horse_no)
);
-- The simulator's tables for a card date, from settled races strictly before it
-- (jobs/fit_sim_tables). Never overwritten once a race_sim row names it: a stored
-- simulation must always re-run exactly.
CREATE TABLE IF NOT EXISTS sim_tables (
  as_of           TEXT NOT NULL,
  version         TEXT NOT NULL,       -- 'simtables-1.0'
  trained_through TEXT NOT NULL,
  tables_gz       BLOB NOT NULL,       -- gzip of the tables JSON (the lab's keys)
  created_at      TEXT NOT NULL,
  PRIMARY KEY (as_of, version)
);
-- The simulations (jobs/sim_card): a RECORD, not derived, like screen_pick.
-- Append-only; a race that has gone off is never simulated again, so its last
-- row is the record it is scored on.
CREATE TABLE IF NOT EXISTS race_sim (
  race_date      TEXT    NOT NULL,
  race_no        INTEGER NOT NULL,
  fingerprint    TEXT    NOT NULL,     -- sha256 of the inputs node read, tables by name
  simulated_at   TEXT    NOT NULL,
  engine_version TEXT    NOT NULL,     -- sha256 of the four vendored files
  tables_as_of   TEXT    NOT NULL, tables_version TEXT NOT NULL,
  v2_version     TEXT    NOT NULL, shape_version  TEXT NOT NULL,
  settings_json  TEXT    NOT NULL,
  inputs_gz      BLOB    NOT NULL,     -- the card as node read it, minus the tables
  result_gz      BLOB    NOT NULL,     -- exactly what node wrote
  cpu_seconds    REAL    NOT NULL,
  PRIMARY KEY (race_date, race_no, fingerprint)
);
-- The per-runner columns pages read, flattened from race_sim.result_gz.
CREATE TABLE IF NOT EXISTS runner_sim (
  race_date TEXT NOT NULL, race_no INTEGER NOT NULL, fingerprint TEXT NOT NULL, horse_no INTEGER NOT NULL,
  v2_win REAL, v2_place REAL, sim_win REAL, sim_top3 REAL, p_lead REAL, first_call_pos REAL,
  p_front_third REAL, p_back_third REAL, p_nocover REAL, p_wide3 REAL, p_held REAL,
  trip_cost REAL, p_win_if_led REAL, engine_held REAL, engine_nocover_most REAL, engine_ground REAL,
  run_share REAL, round_share REAL, through_share REAL, coupled_win REAL, coupled_top3 REAL,
  PRIMARY KEY (race_date, race_no, fingerprint, horse_no)
);

-- ---- A meeting's own bias (model/day_bias, query/shape_day). -------------
-- Brett's read of where a placed horse came in the straight, entered on race
-- day (jobs/save_day_lanes): HKJC's Comments on Running, which say it, are
-- published days later. RAW -- his, not derived; a race can be cleared.
CREATE TABLE IF NOT EXISTS day_lanes (
  race_date  TEXT    NOT NULL,
  race_no    INTEGER NOT NULL,
  horse_no   INTEGER NOT NULL,
  lane       TEXT    NOT NULL CHECK (lane IN ('rail','middle','outside')),
  entered_at TEXT    NOT NULL,
  PRIMARY KEY (race_date, race_no, horse_no)
);
-- Whether a meeting's bias has ever carried from its early races to its later
-- ones beyond the price (jobs/fit_day_bias): the record the day's read is
-- shown beside. One row per fit.
CREATE TABLE IF NOT EXISTS day_bias_record (
  fitted_at   TEXT PRIMARY KEY,
  through     TEXT NOT NULL,
  record_json TEXT NOT NULL
);

-- ---- HKJC's aerial view of a race (ingest/aerial, derive/aerial, jobs/scrape_aerial). ----
-- Since 2026/27 HKJC publishes, about a week after a meeting, a still per race: four bird's-eye
-- panels (about 800 m out, 400 m out, 210 m out, the finish), every horse a numbered disc. Its
-- positions come from a third party's tracking and HKJC warns mobile phones can disturb them.
-- RAW: whether the still was there when looked for, and every disc it shows as read.
CREATE TABLE IF NOT EXISTS aerial_read (
  race_date    TEXT    NOT NULL,
  race_no      INTEGER NOT NULL,
  status       TEXT    NOT NULL CHECK (status IN ('read', 'missing')),
  read_version TEXT,
  looked_at    TEXT    NOT NULL,
  PRIMARY KEY (race_date, race_no)
);
CREATE TABLE IF NOT EXISTS aerial_disc (
  race_date    TEXT    NOT NULL,
  race_no      INTEGER NOT NULL,
  panel        INTEGER NOT NULL,        -- 1-4 down the still
  disc         INTEGER NOT NULL,        -- 1 = furthest ahead in the panel
  to_finish_m  INTEGER NOT NULL,        -- metres from home, as the panel is labelled
  x            REAL    NOT NULL,
  y            REAL    NOT NULL,
  along_px     REAL    NOT NULL,        -- along the course, larger = further ahead
  lateral_px   REAL,                    -- shortest distance to the inner rail; NULL = no rail read
  blob_n       INTEGER NOT NULL,        -- discs in the blob it was found in (touching discs merge)
  digit        INTEGER,                 -- the saddle number it reads as; NULL = not read
  digit_margin REAL,                    -- how far that number beat the next likeliest
  PRIMARY KEY (race_date, race_no, panel, disc)
);
-- DERIVED (derive/aerial): which runner each disc is -- matched on the order its sectional times
-- give at that point and on the number read -- and the lane that puts it in. Safe to DROP.
CREATE TABLE IF NOT EXISTS aerial_position (
  race_date      TEXT    NOT NULL,
  race_no        INTEGER NOT NULL,
  horse_no       INTEGER NOT NULL,
  panel          INTEGER NOT NULL,
  to_finish_m    INTEGER NOT NULL,
  disc           INTEGER NOT NULL,
  lane           INTEGER,                -- 1 the rail, 2 one off, ...; NULL where no rail was read
  lateral_px     REAL,
  by_number      INTEGER NOT NULL,       -- 1 when the number read agreed with the match
  cost           REAL    NOT NULL,       -- the match's cost: 0 a perfect fit
  derive_version TEXT    NOT NULL,
  PRIMARY KEY (race_date, race_no, horse_no, panel)
);

-- The two lane models learned from the stills (model/aerial_lane, fitted by jobs/scrape_aerial):
-- where a runner should be across the track once settled (the 800 m-out panel) and at the home
-- turn (400 m out), from the shape scores it had before the off. One row per frame per fit, with
-- its walk-forward record; the pace map reads the newest.
CREATE TABLE IF NOT EXISTS aerial_lane_model (
  fitted_at   TEXT NOT NULL,
  frame       TEXT NOT NULL CHECK (frame IN ('settle', 'turn')),
  version     TEXT NOT NULL,
  through     TEXT NOT NULL,
  model_text  TEXT NOT NULL,
  record_json TEXT,
  PRIMARY KEY (fitted_at, frame)
);

-- DERIVED (jobs/score_lanes): each unrun runner's lane once settled and at the home turn from
-- the newest lane models. Scored by a job so no page loads LightGBM; inputs_key says what from.
CREATE TABLE IF NOT EXISTS runner_lane (
  race_date   TEXT    NOT NULL,
  race_no     INTEGER NOT NULL,
  horse_no    INTEGER NOT NULL,
  lane_settle REAL,
  lane_turn   REAL,
  settle_probs TEXT,                 -- JSON: the chance of rail, one off, 3, 4, 5+ wide once settled
  turn_probs   TEXT,                 -- and at the home turn (aerial-lane-2.0)
  fitted_at   TEXT    NOT NULL,
  inputs_key  TEXT    NOT NULL,
  scored_at   TEXT    NOT NULL,
  PRIMARY KEY (race_date, race_no, horse_no)
);

-- ---- The Form Guide's pace map (model/pace_view, jobs/fit_pace_view). ----
-- What each early third of the field has done under each pace, against the
-- price, and the projection of a field's pace with its walk-forward record.
-- One row per fit; the page reads the newest.
CREATE TABLE IF NOT EXISTS pace_view_record (
  fitted_at   TEXT PRIMARY KEY,
  through     TEXT NOT NULL,
  record_json TEXT NOT NULL
);

-- ---- The ticket desk (query/suggest, jobs/decide_ticket, jobs/record_tickets). ----
-- A QIN + QPL banker ticket built around a horse the OWNER has evidence on, or
-- nominated: the owner picks the banker, the engine picks the partners. Measured
-- 17 Nov 2026 (docs/ticket-desk.md): this season's bankers with the owner's own
-- evidence placed 37 where the place pool expected 28.3, the ones without it 21
-- against 20.3, and no machine banker beat the price over 4,307 walk-forward
-- races.
--
-- `ticket_suggestion` is the PAPER record: every candidate banker's ticket as
-- the engine would have built it, written ONCE per race after its pool shut,
-- from the last capture at least `lead_minutes` before the close -- the prices
-- a person could still have bet on. RAW, never rebuilt: the engine's rules move,
-- and a rebuilt record would rescore every race under rules it was not judged
-- by (the reason `screen_pick` is kept). A row that exists is never rewritten.
CREATE TABLE IF NOT EXISTS ticket_suggestion (
  race_date        TEXT    NOT NULL,
  race_no          INTEGER NOT NULL,
  banker_no        INTEGER NOT NULL,
  tier             TEXT,                 -- query/book_tier at the off; NULL = none
  own              INTEGER NOT NULL,     -- 1 = the owner's own evidence, 0 = system or none
  partner_source   TEXT,                 -- QPL pool | QIN pool | win market
  unit_stake       REAL    NOT NULL,
  field_size       INTEGER,
  market_rank      INTEGER,
  win_odds         REAL,
  place_pct        REAL,
  place_source     TEXT,                 -- place pool | model
  model_pct        REAL,
  top2_pct         REAL,                 -- from the QIN pool; NULL where none was captured
  win_captured_at  TEXT,
  pair_captured_at TEXT,
  lead_minutes     REAL,                 -- how long before the close the prices were read
  engine           TEXT    NOT NULL,     -- query/suggest.ENGINE
  recorded_at      TEXT    NOT NULL,
  PRIMARY KEY (race_date, race_no, banker_no),
  FOREIGN KEY (race_date, race_no, banker_no)
    REFERENCES runners(race_date, race_no, horse_no)
);

-- One row per partner, in the engine's order: six horses are six rows, for the
-- reason `bet_selections` gives.
CREATE TABLE IF NOT EXISTS ticket_suggestion_partner (
  race_date TEXT    NOT NULL,
  race_no   INTEGER NOT NULL,
  banker_no INTEGER NOT NULL,
  horse_no  INTEGER NOT NULL,
  rank      INTEGER NOT NULL,            -- 1 = the engine's first partner
  win_odds  REAL,
  qin_odds  REAL,
  qpl_odds  REAL,
  PRIMARY KEY (race_date, race_no, banker_no, horse_no),
  FOREIGN KEY (race_date, race_no, banker_no)
    REFERENCES ticket_suggestion(race_date, race_no, banker_no)
);

-- What the owner did with a ticket: took it as built, changed the partners, or
-- passed. RAW -- his. One per banker per race. `seen_json` is the ticket as the
-- engine showed it at that moment, so the record never has to guess what he was
-- looking at. `late` = 1 when it was made after the pool shut: kept, reported,
-- and left out of every figure, as a tipster's late pick is (query/tips_record).
-- A decision made in time is never replaced by a late one (jobs/decide_ticket).
-- It does NOT write a bet: this season every bet reached the ledger from an
-- HKJC statement, and a second copy here is the duplicate import_statement
-- already had to learn to undo. The ledger is matched at read time.
CREATE TABLE IF NOT EXISTS ticket_decision (
  race_date  TEXT    NOT NULL,
  race_no    INTEGER NOT NULL,
  banker_no  INTEGER NOT NULL,
  decision   TEXT    NOT NULL CHECK (decision IN ('accepted','edited','rejected')),
  account    TEXT,
  unit_stake REAL,
  reason     TEXT,
  late       INTEGER NOT NULL DEFAULT 0,
  seen_json  TEXT    NOT NULL,
  engine     TEXT    NOT NULL,
  decided_at TEXT    NOT NULL,           -- ISO-8601 UTC
  PRIMARY KEY (race_date, race_no, banker_no),
  FOREIGN KEY (race_date, race_no, banker_no)
    REFERENCES runners(race_date, race_no, horse_no)
);

-- The partners of a ticket he took: the engine's when accepted, his when edited.
CREATE TABLE IF NOT EXISTS ticket_decision_partner (
  race_date TEXT    NOT NULL,
  race_no   INTEGER NOT NULL,
  banker_no INTEGER NOT NULL,
  horse_no  INTEGER NOT NULL,
  PRIMARY KEY (race_date, race_no, banker_no, horse_no),
  FOREIGN KEY (race_date, race_no, banker_no)
    REFERENCES ticket_decision(race_date, race_no, banker_no)
);

-- What was knowable about each runner before the off, in the owner's terms
-- (`query/banker_facts`), kept once its race has a result: the banker
-- scorecard reads it rather than working fourteen facts out for every runner
-- of every race he banked in on each request. Written once per version, never
-- rewritten: a fact is AS AT THE RACE, and a note or book entry made later can
-- never change it. A NULL fact is one that was not kept then (the tips before
-- 6 Sep 2026, the model before 1 Oct 2026), never "no".
CREATE TABLE IF NOT EXISTS runner_fact (
  race_date   TEXT    NOT NULL,
  race_no     INTEGER NOT NULL,
  horse_no    INTEGER NOT NULL,
  version     TEXT    NOT NULL,         -- banker_facts.VERSION
  own         TEXT,  tier       TEXT,  model      TEXT,  course_trip TEXT,
  market      TEXT,  last_start TEXT,  close_last TEXT, since_last  TEXT,
  class       TEXT,  draw       TEXT,  style      TEXT, rider       TEXT,
  trial       TEXT,  gear       TEXT,  tips       TEXT,
  recorded_at TEXT    NOT NULL,
  PRIMARY KEY (race_date, race_no, horse_no, version),
  FOREIGN KEY (race_date, race_no, horse_no)
    REFERENCES runners(race_date, race_no, horse_no)
);

-- Why he took (or passed) a banker, in his words: the taps beside a decision,
-- from `query/banker_record.REASONS` -- the things the database cannot see
-- (what a trial looked like, a riding change, a pace read). RAW, his. The facts
-- the database CAN see are not tapped: they are in the decision's snapshot
-- (`ticket_decision.seen_json`, the brief) and recomputed for the scorecard.
-- Replaced with the decision, so a changed mind leaves no stale reason behind.
CREATE TABLE IF NOT EXISTS ticket_reason (
  race_date TEXT    NOT NULL,
  race_no   INTEGER NOT NULL,
  banker_no INTEGER NOT NULL,
  reason    TEXT    NOT NULL,
  PRIMARY KEY (race_date, race_no, banker_no, reason),
  FOREIGN KEY (race_date, race_no, banker_no)
    REFERENCES ticket_decision(race_date, race_no, banker_no)
);

-- ── the day's strikes (docs/strikes.md) ──────────────────────────────────────

-- The horses with all three yeses before the day's first race: taken on the desk,
-- the owner's note on it, and in the model's top three. With the model's
-- figures and how sure the owner was as they stood then. `query/day_one` reads the day's strikes off it: the
-- likeliest winners still running, one to a race. Rewritten whole with each
-- decision until the first race goes, and never after (`jobs/day_one`), so
-- neither a change of mind at three o'clock nor a later score can move them.
-- `confidence` sets how much of a winner rolls onto the horse.
CREATE TABLE IF NOT EXISTS day_list (
  race_date  TEXT    NOT NULL,
  race_no    INTEGER NOT NULL,
  horse_no   INTEGER NOT NULL,
  horse_name TEXT    NOT NULL,           -- a standby under the same number is another horse
  p_win      REAL    NOT NULL,
  p_place    REAL,
  model_rank INTEGER NOT NULL,
  listed_at  TEXT    NOT NULL,           -- ISO-8601 UTC
  confidence TEXT,                       -- strong | fair | weak, NULL where he did not say
  PRIMARY KEY (race_date, race_no, horse_no),
  FOREIGN KEY (race_date, race_no, horse_no)
    REFERENCES runners(race_date, race_no, horse_no)
);

-- How he plays them: the stake on each before any roll, how many a day, and
-- whether a winner rolls. RAW, his: set before the first race and refused after
-- it. A day with no row takes the last one set.
CREATE TABLE IF NOT EXISTS day_stake (
  race_date TEXT PRIMARY KEY,
  stake     REAL NOT NULL CHECK (stake > 0),
  set_at    TEXT NOT NULL,               -- ISO-8601 UTC
  strikes   INTEGER NOT NULL DEFAULT 2,
  roll      INTEGER NOT NULL DEFAULT 0   -- 1: part of a winner goes on the next strike that day
);

-- ── the banker review (docs/banker-review.md) ────────────────────────────────

-- His own account of a horse he backed to carry a ticket -- a banker, or the
-- only horse in a leg -- keyed by the horse in its race, whichever account
-- or ticket it was on. RAW, his. Two halves with different rules, enforced by
-- `jobs/review_banker`:
--
--   the CLAIM    why he chose it and how sure he was. `claim_at` is the first
--                save and never moves; `claim_late` says whether that was
--                after the pool shut -- written from memory, which the record
--                keeps apart from a forecast. A claim made before the off
--                cannot be changed once the race has gone.
--   the VERDICT  what decided it, once there is a result.
--
-- `picked_by` is who chose the horse (`me`, `kelvin`, `other`): Kelvin's
-- tickets carry legs other people picked. `claim_kind` is the kind of reason,
-- given by the fortnightly review from the reasoning alone, never the result.
CREATE TABLE IF NOT EXISTS banker_review (
  race_date       TEXT    NOT NULL,
  race_no         INTEGER NOT NULL,
  horse_no        INTEGER NOT NULL,
  reasoning       TEXT,
  confidence      TEXT,                   -- strong | fair | weak
  picked_by       TEXT,                   -- me | kelvin | other
  claim_at        TEXT,                   -- ISO-8601 UTC, first save
  claim_late      INTEGER,                -- 1 when first saved after the off
  claim_edited_at TEXT,
  claim_kind      TEXT,
  verdict         TEXT,                   -- jobs/review_banker.VERDICTS
  verdict_note    TEXT,
  verdict_at      TEXT,
  PRIMARY KEY (race_date, race_no, horse_no),
  FOREIGN KEY (race_date, race_no, horse_no)
    REFERENCES runners(race_date, race_no, horse_no)
);

-- The circumstances he says decided it (`derive/circumstances.CIRCUMSTANCES`),
-- replaced with the verdict. What the record says is read fresh every time
-- from the stewards' report, never stored here: this table is only his.
CREATE TABLE IF NOT EXISTS banker_review_circumstance (
  race_date    TEXT    NOT NULL,
  race_no      INTEGER NOT NULL,
  horse_no     INTEGER NOT NULL,
  circumstance TEXT    NOT NULL,
  PRIMARY KEY (race_date, race_no, horse_no, circumstance),
  FOREIGN KEY (race_date, race_no, horse_no)
    REFERENCES banker_review(race_date, race_no, horse_no)
);

-- His notes on a race once it is over, and on the night as a whole
-- (`race_no` 0): what he would do differently, the horse he should have
-- banked, why he left a race alone. RAW, his, free text; the desk page keeps
-- one per race beside his bankers' verdicts. `written_at` is the first save
-- and never moves.
CREATE TABLE IF NOT EXISTS race_reflection (
  race_date  TEXT    NOT NULL,
  race_no    INTEGER NOT NULL,             -- 0 for the night as a whole
  note       TEXT    NOT NULL,
  written_at TEXT    NOT NULL,
  edited_at  TEXT,
  PRIMARY KEY (race_date, race_no)
);

-- ── track weather ────────────────────────────────────────────────────────────
--
-- HKJC's own instruments on each course (`jobs/scrape_track_weather`). RAW:
-- what HKJC published, coerced on the way in, nothing computed from it.
--
-- Recorded because nothing else holds it. HKJC keeps no wind history -- the
-- query its "Weather and Track Condition" page sends takes no date and answers
-- with the reading of the moment -- and no Hong Kong Observatory station
-- tracks the Happy Valley bowl (six were tried on 23 Nov 2026; none moves an
-- HV sectional). A reading not captured while a meeting is on is gone, so like
-- the odds this table is never pruned.
--
-- One row per reading of one instrument: four anemometers round each course
-- (`location` A to D) and a weather station (E), for BOTH courses on every
-- capture, because one reply carries the two. The station reads wind too; the
-- five columns after `gust_speed` are the station's alone, NULL on an
-- anemometer because it does not measure them, never because they were zero.
--
-- Keyed on the instrument's own clock, so a capture that finds a sensor has
-- not reported since the last one adds nothing, and `captured_at` stays the
-- FIRST capture that saw the reading. There is no race_date, so `store/asof`
-- does not cut this table: a replay that reads it must cut on observed_at.
CREATE TABLE IF NOT EXISTS track_weather (
  venue       TEXT    NOT NULL,        -- ST | HV (HKJC's `racecourse`)
  location    TEXT    NOT NULL,        -- A B C D anemometers, E the station
  observed_at TEXT    NOT NULL,        -- the instrument's time: HK, ISO8601, ms
  captured_at TEXT    NOT NULL,        -- first capture to read it: HK, ISO8601
  wind_dir    REAL,                    -- degrees clockwise from north, read
                                       -- from HKJC's bearing ("N60W" = 300)
  wind_speed  REAL,                    -- km/h, HKJC's average
  gust_dir    REAL,                    -- degrees, as wind_dir
  gust_speed  REAL,                    -- km/h
  temperature REAL,                    -- deg C               } the station
  humidity    REAL,                    -- % relative          } (E) only
  rain_10min  REAL,                    -- mm, last ten minutes }
  rain_day    REAL,                    -- mm since midnight   }
  soil_water  REAL,                    -- % volumetric        }
  is_valid    INTEGER,                 -- HKJC's flag; 0 = it marked the
                                       -- reading invalid (kept, not dropped)
  PRIMARY KEY (venue, location, observed_at)
);

-- The going readings HKJC takes on the morning of a meeting and again before
-- racing: the turf penetrometer and the all-weather track's Clegg hammer
-- (`ingest/going`). Two instruments on two scales -- 2.72 and 8.60 at the same
-- 11:30 reading on 4 Oct 2026 -- so `instrument` is in the key and the two are
-- never averaged or compared. HKJC serves about two months of these, which is
-- what the first run recovers.
CREATE TABLE IF NOT EXISTS going_readings (
  race_date  TEXT    NOT NULL,         -- the meeting
  venue      TEXT    NOT NULL,         -- ST | HV
  instrument TEXT    NOT NULL,         -- penetrometer (turf) | hammer (AWT)
  read_at    TEXT    NOT NULL,         -- when HKJC took it: HK, ISO8601
  reading    REAL    NOT NULL,
  PRIMARY KEY (race_date, venue, instrument, read_at)
);

-- ── the race messenger (docs/notify.md) ─────────────────────────────────────
-- One row per message the messenger decided to send, keyed so that each goes
-- out ONCE however often the minute job runs, restarts or is redeployed. A row
-- is written before the send and closed after it, so a crash mid-send leaves
-- 'due' rather than nothing. 'failed' is retried until `expires_at`; a message
-- past it is 'expired', never sent late. `channel_message_id` is what a later
-- edit of the same message needs (Telegram's; ntfy has no edits).
CREATE TABLE IF NOT EXISTS notify_outbox (
  key           TEXT    PRIMARY KEY,     -- e.g. 'job_failed:nightly:2026-12-07T23:00:02+00:00'
  kind          TEXT    NOT NULL,        -- job_failed | job_recovered | odds_silent | ...
  race_date     TEXT,                    -- YYYY-MM-DD when it concerns a meeting
  race_no       INTEGER,
  ping          INTEGER NOT NULL,        -- 1 = the phone buzzes, 0 = delivered silently
  text          TEXT    NOT NULL,        -- exactly what was (or will be) sent
  created_at    TEXT    NOT NULL,        -- ISO-8601 UTC
  expires_at    TEXT    NOT NULL,        -- ISO-8601 UTC; not sent after this
  status        TEXT    NOT NULL,        -- due | sent | failed | expired
  attempts      INTEGER NOT NULL DEFAULT 0,
  sent_at       TEXT,
  channel       TEXT,                    -- telegram | ntfy
  channel_message_id TEXT,
  error         TEXT
);
CREATE INDEX IF NOT EXISTS ix_notify_outbox_status ON notify_outbox(status, expires_at);

-- A sent message that can still change (docs/proposal-messenger.md): a race
-- call edited with the late money until the off, a result edited when HKJC
-- posts its incidents. `context_json` is what the message was built from --
-- the field as it stood, the runners it named, the prices at that moment --
-- so a change to the field can be noticed and, later, a tap or a reply read
-- back. `text` is what the phone shows now; an edit is sent only when the
-- text it would show differs from it.
CREATE TABLE IF NOT EXISTS notify_live (
  key          TEXT    PRIMARY KEY,      -- the notify_outbox key it belongs to
  kind         TEXT    NOT NULL,
  race_date    TEXT,
  race_no      INTEGER,
  context_json TEXT    NOT NULL,
  text         TEXT    NOT NULL,
  edits        INTEGER NOT NULL DEFAULT 0,
  edited_at    TEXT,
  closed       INTEGER NOT NULL DEFAULT 0, -- 1 = it will not change again
  error        TEXT
);
CREATE INDEX IF NOT EXISTS ix_notify_live_open ON notify_live(closed, race_date);

-- The buttons under a message (phase 2): a race call's Banker taps, a result's
-- review taps. Kept apart from the message because they change on their own --
-- a verdict tapped removes that horse's row -- and because every edit of the
-- message must send them again or Telegram drops them.
CREATE TABLE IF NOT EXISTS notify_buttons (
  key          TEXT PRIMARY KEY,         -- the notify_outbox key they sit under
  buttons_json TEXT NOT NULL             -- rows of {"text", "callback_data"}
);

-- A question the bot asked that is answered by replying to it: the reason for
-- a banker, the number of an "other" banker. Telegram tells us which message
-- a reply answers; this says what that message asked.
CREATE TABLE IF NOT EXISTS notify_prompts (
  message_id   TEXT PRIMARY KEY,         -- Telegram's id of the question
  kind         TEXT NOT NULL,            -- reason | other | partners | night | trial_note | book_line | run_note
  race_date    TEXT NOT NULL,
  race_no      INTEGER NOT NULL,
  horse_no     INTEGER,
  payload_json TEXT NOT NULL DEFAULT '{}',
  created_at   TEXT NOT NULL,
  answered_at  TEXT                      -- a text not replying to a question goes to the
                                         -- latest one still unanswered (store/connect
                                         -- _migrate_notify_prompts adds it to an old table)
);

-- The owner's settings for the messenger, set from the phone (/quiet).
CREATE TABLE IF NOT EXISTS notify_prefs (
  name       TEXT PRIMARY KEY,           -- quiet_until
  value      TEXT,
  updated_at TEXT NOT NULL
);

-- A banker claim being made on the phone, one tap at a time (phase 2b): how
-- sure, who picked it, the reasons tapped, the partners, the line of reason.
-- Every step calls the desk's decide with ALL of it, because the desk replaces
-- a decision whole -- a reason written without the reasons tapped before it
-- would erase them.
CREATE TABLE IF NOT EXISTS notify_claim_draft (
  race_date     TEXT    NOT NULL,
  race_no       INTEGER NOT NULL,
  horse_no      INTEGER NOT NULL,
  confidence    TEXT,
  picked_by     TEXT,
  reasons_json  TEXT    NOT NULL DEFAULT '[]',
  partners_json TEXT,                    -- NULL = the engine's
  reason        TEXT,
  updated_at    TEXT    NOT NULL,
  PRIMARY KEY (race_date, race_no, horse_no)
);

-- Every race answered before the off (the owner's rule, 8 Dec 2026): a banker
-- taken, or a pass. NOT WRITTEN SINCE 31 DEC 2026: 68 races were asked about and 5
-- answered, so the phone asks for his horses once, the evening before, and the
-- answers are ticket_decision's (jobs/notify_picks). Kept for the five on record.
CREATE TABLE IF NOT EXISTS notify_race_answer (
  race_date  TEXT    NOT NULL,
  race_no    INTEGER NOT NULL,
  answer     TEXT    NOT NULL,           -- banker | pass
  horse_no   INTEGER,                    -- the banker, for a banker
  answered_at TEXT   NOT NULL,
  PRIMARY KEY (race_date, race_no)
);
