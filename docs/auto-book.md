# The automatic blackbook

Asked for on 2026-09-28, after a morning spent going through the previous
day's results by hand: *an automatic blackbook screen for results and trials,
in a different colour, with the reasoning and the date added, run once after
the full results are in, without loading the dashboard with formulas.*

Code: `hkrd/derive/book_candidates.py` (the rules and the wording),
`hkrd/query/auto_book.py` (which days are ready, and their runs),
`hkrd/jobs/auto_book.py` (the pass), `hkrd/query/blackbook_origin.py` (whose
record a figure is), `web/assets/book-origin.js` (the colour). Runs from
`ops/crontab` at 07:40 and 20:30.

---

## What it does

- **Once per meeting**, when HKJC's comments on running are in. They arrive
  five to eight days after a meeting; some trouble is only in them (two of the
  owner's traffic entries have nothing in the stewards' report). Horses run a
  median 24 days apart and 4.6% run again within ten, so waiting costs almost
  nothing. At **eight days** without them it reads the stewards' report and the
  sectionals alone, and every entry it writes says so.
- **Once per trial day**, when HKJC has finished publishing it. Since 10 Dec
  2026 it only counts the day's STANDOUT trials: they are no longer booked
  (below), and the phone's trial-day message names them instead.
- Books the top **three** runs of a meeting (six until 10 Dec 2026). Never a
  winner, never a run with a veterinary finding.
- A picked horse the book **already follows** gets no second entry. The reason
  it was picked goes on that run as its note instead — "System: …", on the run
  (or the trial) it was read from — and only where the run has no note yet: a
  note the owner wrote is never replaced.
- Writes them into the blackbook as **system** entries, in the owner's own tag
  vocabulary, dated the day after the meeting, with the reason written out —
  the finish, then each reason, quoting HKJC where HKJC said it:

  > 6th of 12, beaten 2L at 3.0, drawn 9. Fastest closing section in the race,
  > from 10th at the turn. Stewards: "Over the concluding stages was unable to
  > be ridden out when held up behind BEAUTY SHOW."

- **Closes a system entry after its next three starts** — RETIRED, dated the
  day after the third, with its record in the reason — unless the owner adopted
  it. Nothing else here ever closes an entry, and this never touches one the
  owner booked or adopted (`write_book.close_tested` refuses).

On the page a system entry is orchid (`--book-sys`) everywhere a booked horse
shows: the Blackbook list (with its reason under the row, and ADOPT / DISMISS),
the Briefing (SYS tag, SYSTEM BOOK note), the Race Day band and card, and the
Results panel. Adopting makes it the owner's; it reads teal from then on.

## The reasons

| Reason | Read from | Tag | Rule |
|---|---|---|---|
| Held up, checked, crowded, hampered, short of room, steadied | stewards' report, comments on running | `traffic` | beaten 6L or less; "restrained" and "taken back" alone do not count, and nor does trouble in a sentence that says the horse was racing keenly |
| Wide without cover, three or four wide | the same | `bad_run` | beaten 5L or less |
| Saddle slipped, plate or shoe lost, iron lost | stewards' report | `bad_run` | beaten 6L or less |
| Fastest or second-fastest closing section | `runner_pace.late_dev` | `final_sectional` | beaten 6L or less |
| Far back at the turn, passed 4+ in the straight | running positions | `final_sectional` | beaten 4L or less |
| Slow away | stewards' report | `slow_start` | beaten 4L or less |
| Ran well above its price | the closing tote | `exceptional_performer` | 20.0+, placed or within 2.5L |
| Drawn 9 or wider, with either trip above | the draw | `bad_draw` | — |
| ~~Trial rated STANDOUT~~ | `derive/trial_quality` | `trial` | booked until 10 Dec 2026; now a watch |

Ranked for the cap by how many separate reasons, then trouble in the straight,
then the longer price — the order the owner's own choices follow (below).

## What was measured, and what it means

On the local archive (607 meetings to 2026-09-09, the owner's 155 entries to
2026-09-03):

**None of the race reasons beats the price.** Next start, against the closing
tote, over every pick the shipped rules make on 159 meetings with a stewards'
report:

| Picks | Runs | Win A/E | Place A/E |
|---|---|---|---|
| all | 906 | 0.92 ±0.21 | 0.95 |
| with a closing reason | 717 | 0.94 | 0.95 |
| with traffic | 673 | 0.99 | 0.92 |
| with a wide trip | 145 | 0.99 ±0.50 | 0.98 |
| outran its price | 366 | 0.67 ±0.37 | 0.95 |

The market reads the same stewards' report, and a hard-luck story it can see
is, if anything, overbet. The owner's own book over the same period: win A/E
1.14, place 1.00, 148 horses, 16 winners — not distinguishable from 1.00 yet.

**Trials looked like the exception.** STANDOUT trials won 1.36x what the tote
expected next start (n=225, ±0.35); POSITIVE 1.13, NEUTRAL 1.19, NEGATIVE 0.88.
That did not survive more data — see *Re-measured, 10 December 2026* below.

**It is not a copy of the owner's eye.** Over April to July 2026 the rules
flagged about 38 runs a meeting and the owner booked about 1 in 10 of them;
with the cap at six, the system's picks included 25 of the owner's 149
race-sourced entries (17%). Among flagged runs the owner booked 7% with one
reason, 14% with two, 27% with three; 14% with trouble in the straight against
8% without; 20% at 50.0 or longer against 6-9% below. The margin made no
difference. Re-ordering by those moved the overlap from 22 to 25 — the owner's
picks are spread wider than any six.

**The first live meeting, 2026-09-27** (read on production, before its
comments on running): the owner booked THE BOOM BOX, BUCEPHALAS and MISTER
DAPPER off it. The first cut ranked them 18th, 8th and not at all, and two of
its six were keen horses steadied at the 900m. Two rules came out of it — trouble
a keen horse brought on itself is not hard luck (388 of 18,867 stewards'
reports), and gear that failed in the run is (12 saddles, 124 plates) — which
put BUCEPHALAS (closing, crowded, lost a plate) and THE BOOM BOX (fastest
closing section from last, saddle slipped) into the six. MISTER DAPPER was
a judgement about pace, 4th at 33 with no report; no rule here reads that.
Over the archive the two rules changed the record by a hundredth and the
overlap with the owner's April-July entries not at all.

**So it is for three things, none of them a tip:**

1. **Time** — the trawl through the results is done.
2. **Coverage** — a run that fits a reason is never missed.
3. **A control group.** Every system entry is booked by rule, in the owner's
   vocabulary, tested over the same three starts. The Blackbook's analysis view
   switches between YOURS and SYSTEM, so the owner's `traffic` row sits beside
   the rule's `traffic` row. That answers the question 155 entries cannot:
   *does my eye beat the rule, reason by reason?*

## Re-measured, 10 December 2026

Asked whether the adding process should change on its results. On a production
copy (results to 9 December; `claude/tools/system-book-lab`, write-up
`Claude outputs/2026-12-10-system-book-review.md`), every price corrected for
the favourite-longshot bias:

| | Next starts | Win A/E | Place A/E |
|---|---|---|---|
| Everything the race rules flag, every meeting since Oct 2023 | 11,093 | 1.02 | 1.00 |
| The six booked a meeting | 1,598 | 1.01 | 0.98 |
| Flagged, not booked | 9,495 | 1.02 | 1.00 |
| STANDOUT last trial, every trial since 2019 | 848 | 1.06 | 0.93 |
| Live system entries not adopted, 27 Sep - 9 Dec, first three starts | 183 | 0.81 | 0.96 |
| The owner's entries over the same weeks | 310 | 1.08 | 1.00 |

Flat too by reason, number of reasons, rank in the meeting's list (1-6 against
21-40), price, margin, finishing position, and the next start's class, track,
trip, draw and rider. So the rules were left as they are — re-weighting them
would fit noise — and two things changed:

- **The cap is three.** The order it takes runs in predicts nothing, and since
  1 November the card had carried 1.0 system horse a race beside 3.0 of the
  owner's, with 83% of races holding three book horses or more.
- **A STANDOUT trial is not booked.** It stays where trials are read: the Trials
  page (FLAGGED, the DECLARED view's TO WATCH and its STANDOUT count) and the
  phone's trial-day message, which lists the day's STANDOUT trials by horses
  the book does not follow, with a note button. Entries already booked off a
  trial run their three starts out as before.

## Whose record is whose

`query/blackbook_origin`: the owner's record is what the owner booked plus the
system entries they adopted; the system's record is everything the system
booked, adopted or not, so it stays whole as a control. The Blackbook summary,
BY TAG and BACKED vs MISSED read the owner's by default, and a system horse the
owner never backed is never counted as the owner's miss (Blackbook, Results).

## Load, and the knob

Simulated from 2026-06-01 on the local archive, the book carried about 75 live
system entries by September, and the 9 September card had 14 system horses
declared beside the owner's 17. `RESULTS_CAP` and `TESTED_RUNS` (3) are the two
numbers that set that. The cap was six until 10 December 2026, when the card
did read crowded (above); at three, the 24 meetings from 27 September would
have written about 45 entries instead of the 135 the cap of six and the
STANDOUT trials wrote.

## Running it by hand

```
python -m hkrd.jobs.auto_book --date 2026-09-27 --dry-run   # what it would book
python -m hkrd.jobs.auto_book --pending                      # what the cron runs
python -m hkrd.jobs.auto_book --pending --dry-run            # the same, writing nothing
```

It reads from 2026-09-01 (`FIRST_DAY`), the opening of the 2026-27 season.
It first started at 27 September, the meeting the owner reviewed by hand the
day it was asked for; the same day the owner asked for the season so far, and
the earlier meetings and trial days were read on production that evening. A
meeting read then with its comments still unpublished says so on every entry.
