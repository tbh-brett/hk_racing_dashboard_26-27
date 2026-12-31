# The book's tiers: which of the book's horses to back

Asked for on 2026-10-05: *the automatic screen for trials and results, is it
recurring? Look at the wording of the trial and results notes, mine and HKJC's,
for patterns that turn into winners; I wrote a note on CAVAMAZING, it won, and
I forgot to bet it. And races with plenty of book horses are hard to judge: a
better system for that.*

Code: `hkrd/query/book_tier.py` (the rule and its record), read by
`query/screen` (the Briefing), `query/raceday` and `query/meeting` (Race Day's
card and band) and `api/routes/blackbook` (STALE and RENEW).
`web/assets/book-tier.js` draws it, `book-renew.js` is the Blackbook page's
button, and the trial note's two taps are in `review.js`. Tests:
`tests/test_book_tier.py`.

---

## What was measured

On production's database as pulled on 29 Sep 2026 (settled to 27 Sep), each
run scored against the closing tote, de-vigged.

**HKJC's words carry nothing the price lacks.** Every clause seen often enough
was scored on the horse's next start, with meetings split in two halves so a
clause had to hold on both:

| Text | Clauses tested | Clear 1.00 at 95% | By chance |
|---|---|---|---|
| Comments on running (2019-) | 81 | 4 | ~4 |
| Stewards' report keywords (2023-) | 15 | 0 | ~1 |
| Trial comments (2025-) | 70 | 2, both against ("moved better than before", "won cozily") | ~4 |

The market reads the same text the owner does. This is why the automatic
book's race picks do not beat the price either (docs/auto-book.md).

**The owner's trial notes do.** Next start, note written before the race:

| Owner's trial notes | Runs | Won | Tote expected | A/E |
|---|---|---|---|---|
| all | 61 | 12 | 6.3 | 1.91 |
| horse asked and responded ("urged / reminded / whip" + "reacted / accelerated / rapid") | 40 | 9 | 3.6 | 2.47 |
| no such wording | 21 | 3 | 2.7 | 1.13 |
| on a trial it did not win | 42 | 8 | 3.5 | 2.31 |
| on a trial it won | 19 | 4 | 2.8 | 1.42 |
| HKJC rated the trial NEUTRAL | 31 | 5 | 2.3 | 2.13 |

The sub-rows are small and chosen after looking; the top row is the finding.
What the note sees that the price does not is a horse that found more when it
was asked, on a trial it did not win, behind a bland official comment.
CAVAMAZING: 5th of 9 on 19 Sep, HKJC "made progress when hard ridden", the
owner "reacted very well when shown the whip", not booked, ran 1 Oct.

**The rest of the book runs at the price.** First start after booking, owner's
entries since April: 14 won where 17.2 were expected. "High" confidence won
2 of 38; the `improvement` tag 1 of 48. Run notes: 18 runs, 3 won, 2.0
expected — too few to say.

**And the book had stopped filtering.** 20-34 book horses declared at every
meeting of the season; 42 of 54 races with two or more. Nothing closes an
owner's entry, so it only grows.

## The tiers

One per runner, in this order (`book_tier.classify`), as at the off:

| Tier | Rule | Since April: won / runs, A/E | On the page |
|---|---|---|---|
| TRIAL NOTE | the owner's trial note on a trial since the last run, written before the off — **booked or not** | 13 / 66, 1.84 | green: back it to win, flat |
| STANDOUT | in the book, a STANDOUT trial since the last run | 5 / 19, 1.33 | orchid: consider |
| STALE | in the book, 3+ starts without a win since it was booked, renewed or last won | 6 / 75, 0.82 | muted |
| EXCUSE | in the book for traffic, draw, wide trip, slow start, riding error | 25 / 244, 1.12 | copper: watch |
| QUIET | in the book for anything else | 16 / 197, 0.86 | muted |
| RUN NOTE | not in the book, the owner's note on its last start | 0 / 6 | muted |

The record is recomputed from the same rule over every settled race since
April, so the figure on a chip moves with results, and is kept until a result,
a note or the book changes. The tiers were drawn from the same runs they are
scored on: they are a reading order with a record, not a proven edge, and the
record from 7 Oct on is the test.

### Re-measured 20 Nov 2026

The owner asked what QUIET and STALE mean: fresh bookings were showing QUIET.
QUIET is decided by the entry's TAGS, not by time: booked for improvement, a
strong finish, a closing sectional, an exceptional run, a profile change, or a
trial written into the book entry, it is QUIET from its next run. Measured on
production's 20 Nov copy, April to 18 Nov, win and place A/E against the
starting prices (Harville for place):

| Tier | Runs | Win A/E | Place A/E |
|---|---|---|---|
| TRIAL NOTE | 156 | 1.26 | 1.05 |
| STALE | 192 | 1.17 | 1.14 |
| QUIET, other reasons | 176 | 1.04 | 1.10 |
| EXCUSE | 424 | 1.03 | 1.06 |
| QUIET, tagged trial | 192 | 0.79 | 0.93 |

Every line is within about ±0.3–0.5 of the price: the October ordering (STALE
and QUIET below it, so muted) has not held. A trial described in a book entry
(tag `trial`, the most used) is not a TRIAL NOTE, and it has not carried the
trial note's record. No tier was renamed or re-ordered; that is the owner's
call.

### The run note rides with every tier (20 Nov 2026)

The owner: "the run note seemed to be disregarded". It decided a tier only for
a horse outside the book, and 55 of the 79 next starts after a run note were
horses in it, so the note vanished behind the entry's tier. Now `run_note` is
on every tier (written before the off, or not at all), the chip carries a pen
(EXCUSE ✎) and opens on the note, and the desk counts it as his own evidence
(`banker_facts` 1.1). The tier itself is unchanged: over those 79 starts run
notes won 8 where the price expected 7.6 (1.05) and placed 27 against 22.7
(1.19) — too few to rank.

## The owner's decisions (5 Oct)

- **A trial note counts whether or not the horse is booked.** The note is the
  evidence; the book is not consulted for TRIAL NOTE. A note the system wrote
  ("System: …") never counts.
- **The bet list lives inside each race.** One line under the opened race on
  the Briefing (and at the top of the phone's opened race): *Book 2 here: back
  #7, #10 to win, flat (your trial notes since their last run); 2 quiet.* No
  page-level block (docs: briefing-no-new-panels). The race's `book` reason
  names the trial-note horses once, with the tier's record.
- **An entry with 3 starts without a win is muted as STALE, never closed.** A
  win restarts the count (owner, 6 Oct: LUCK IS BACK won at 32.0 on 13 Sep and
  was still marked stale for its six starts since May). On results to 4 Oct,
  stale by this rule ran at A/E 0.90 against 0.99 for the rest of the book —
  1.03 without the reset — so it is housekeeping, not a betting signal.
  The Blackbook list marks it and offers RENEW beside RETIRE; renewing counts
  its starts again from that day (`blackbook.renewed_date`). A system entry is
  adopted before it can be renewed — the system closes its own after their
  test.
- **The trial note has two optional taps:** ASKED (no / yes) and RESPONSE
  (strong / fair / none), so "asked and responded" is read as said rather
  than guessed from wording. NULL is "not said". Adding a tap does not move
  the note's `written_at` — that is what proves the note came before the race
  — new words do. **The words they replace are kept** (31 Dec 2026,
  `note_history`), for run notes and trial notes alike, and each race reads the
  last version written before its own off. Until then, correcting a note after
  the horse had run again took it away from the race it had been there for.

## How to note and book now

1. Write a trial note on every trial that catches the eye, booked or not. The
   note alone puts the horse on race day. Trials page, DECLARED (8 Oct): the
   meeting in the header by race, each declared runner with its trials since
   its last run, a replay and the note form on every line; TO WATCH narrows it
   to the ones with no note yet (`query/trial_card`, `web/assets/trials-card.js`).
2. Look for the horse that was asked and found more, especially one that did
   not win and got a bland official comment. An easy trial winner is priced.
   Use the two taps.
3. On race day a TRIAL NOTE horse is a flat WIN bet. Not exotics: the 5 Oct
   betting review found the edge in win, and tickets keyed on the same horses
   lost through the exotics.
4. Book from replays for trouble if useful (EXCUSE, watch), but do not back
   them on that alone; stop booking for "improvement", closing sectionals or
   "outran its price", and do not read "high" confidence as a reason.

## The automatic book is recurring

`jobs/auto_book` runs from `ops/crontab` at 07:40 and 20:30 HKT. On the 29 Sep
copy every scheduled run since it went live on 28 Sep wrote its `job_runs` row
and read what was ready: 23 Sep's results at 07:40 on 29 Sep (the morning
after HKJC's comments on running), trial days 28 and 29 Sep at 20:30 the same
evenings. A meeting waits for its comments on running (5-8 days, backstop 8);
a trial day is read the evening it is finished.

## After the first week (6 Oct)

Results to 4 Oct: TRIAL NOTE 16 won of 92 where 10.3 were expected (A/E 1.55,
down from 1.84). 1 Oct carried 19 trial-note horses after the 28-29 Sep batch
of notes and 3 won (CAVAMAZING 38.0, CIRRUS SPEED 12.0, KA YING LIGHTNING
4.7); 4 Oct carried 7, none won, three ran second.

Also on 6 Oct: the Form Guide draws a system entry in orchid like every other
page, keeps a noted horse outside the book out of its booked set (it was
reading Race Day's band list, which carries them), and flags TRIAL NOTE and
STANDOUT. Race Day reads one step smaller; a runner's facts (vet, trip, gear,
agent) sit on a second line as plain coloured text, with the book's tier the
only box; the side panel's horses-met rows are two short lines, the draw and
rider swing read from the horse's own side.

## 7 Dec 2026: what each book horse has done, in its own colour; nothing is a bet

Asked for after the blackbook review (`Claude outputs/2026-12-07-blackbook-review.md`,
production's copy of 7 Dec, results to 6 Dec): *keep the colours for blackbookers across
the dashboard, different colours for different types of horses; on asleep, removal of all
gear is worth noting; highlight run notes and trial notes on the Form Guide.*

**The trial note says "consider".** Its test began on 7 Oct. From then to 6 Dec it won 10
where the tote expected 10.0 and placed 23 against 29.7: the price, against September's
1.55 that the rule was drawn from. Every chip now carries its tier's record since 7 Oct
and over the last 60 days, settled at HKJC's dividends in WIN, PLACE, QIN and QPL (pairs
with the favourite, `query/pool_returns`), so a tier that stops working shows it within a
month.

**Every book horse has a state, read off its runs (`query/book_state`).** Yours and
adopted entries live at the race, April to 6 Dec, win A/E / place A/E:

| State | When | Name | Starts | Win A/E | Place A/E |
|---|---|---|---:|---:|---:|
| NEW | under three starts since booked or renewed, not placed | teal | 579 | 1.00 | 1.03 |
| RAN WELL | placed since booked, no win | aqua | 237 | 1.24 | 1.07 |
| WON | won since booked, in that class or lower | gold | 97 | 1.00 | 0.82 |
| WON, up in class | won since booked, racing above that class | dim gold | 58 | 0.81 | 0.80 |
| ASLEEP | three starts since booked, never placed, nothing woke it | dim teal | 70 | 0.23 | 0.64 |
| WOKEN | asleep by the count, but a class drop, first-time gear, gear taken off or your trial note since its last run | teal | 40 | 1.34 | 1.11 |

Drawn on the runs they are scored on: a reading order, not an edge.

- **ASLEEP replaces STALE.** "Three starts without a win" muted horses that went on to win
  25 where 20.2 were expected; "three starts without a place" is the weak group.
- **WON replaces WON OUT.** The Blackbook row has no WON OUT button. RISING PHOENIX ran 2nd at 66/1 back
  in Class 3 while "won out" read it as closed; it would now read WON · UP IN CLASS.
  The seven entries closed as won out stay closed until reopened (REOPEN on the row).
- **The colour is the state, everywhere.** A state class (`st-ranwell`, `st-won`,
  `st-wonup`, `st-asleep`) re-points `--book` on the element, so every rule that paints a
  booked horse in the book's teal paints its state. System picks keep orchid and
  both-book horses periwinkle.
- **The race line names states:** *Book 5 here: ran well #1, #3, #4; new #2; asleep #12.*
- **The class ladder.** Each booked horse's record by class over two years on the ET
  figure, in the Form Guide's own words: 102+ "runs like a placed horse", 98–102
  "mid-field", under 98 "behind". It sits on the race-day chip's panel and on the opened
  Blackbook entry, as a reading and never a filter. Every reading of the figure is in the
  price, and 28 of the book's 93 winners to 22 Nov ranked seventh or worse on LAST 3.
- **The Form Guide highlights your notes.** A run or trial you wrote about sits on a
  raised row with a bright rule, and the note is written out whole beneath it. A horse with
  your note on its last start carries a ✎ RUN NOTE flag.
