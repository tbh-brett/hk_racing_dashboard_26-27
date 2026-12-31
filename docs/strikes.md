# The day's strikes: three yeses, a split, and a roll that starts off

Asked for on 30 Dec 2026, first as one place bet a day, then as a few confident strikes with win and place in
portions, the quinella pools beside them and part of a winner on the next, and that evening as "three yeses, no
roll" once the season had been replayed race by race.

**The rule.** A strike needs all three:

1. **The note.** The horse is in the owner's blackbook, whether a race or a trial put it there, or the owner wrote a
   run note on its last start. A trial note alone is not one. (`banker_facts.evidence`, `noted`)
2. **The model.** It has the horse in its top three for the race. (`MODEL_TOP`)
3. **The choice.** Before the day's first race the owner says YES to it, on the Briefing, the Desk or the phone, as a
   horse to make the main one.

The likeliest winners of those, by the model, are the day's strikes, one to a race: two a day until set otherwise.
Each is a quarter to win, half to place, and a quarter on the quinella place with the two shortest-priced others.
$320 is $80, $160, $40 and $40.

**The roll starts off.** Turned on, part of the profit of the strike before it that day goes on top: half when the
next one was called strong, a third when fair, a quarter when weak or not said. No cap. Each day starts at the stake.

Code: `hkrd/query/day_one.py` (the rule and its record), `hkrd/jobs/day_one.py` (when it closes),
`hkrd/store/day_one.py` and two tables in `schema.sql` (`day_list`, `day_stake`), `hkrd/jobs/fetch_run_races.py`
(the dividends, during the meeting). What is waiting for a yes: `hkrd/query/day_picks.py`, each horse one line from
`hkrd/query/desk_line.py`. The page: `web/assets/picks.js` with `picks-row.js` and `picks-bets.js`, the same section at
the top of the Briefing and of the Desk. The phone, 21:00 the evening before: `hkrd/jobs/notify_picks.py` (`docs/notify.md`,
phase 5). Tests: `tests/test_day_one.py`, `tests/test_day_picks.py`, `tests/test_notify_picks.py`.

---

## What was measured

Every meeting with a statement from 1 Apr to 29 Dec 2026: 393 main horses, a main horse being the banker of a
single-race ticket or a horse backed on its own. From September the chance is the one five minutes before the pool
shut (70% price, 30% model, averaged with the place pool); for April to July it is how often horses at the same final
price have placed since 2019. Every model rating comes from a model fitted on earlier races only. "$1" is on the
split above, with the two partners as priced five minutes out.

| Main horses | Horses | Placed | Expected | $1 came back as | $1 to place |
|---|--:|--:|--:|--:|--:|
| **Noted, model's top three** | 71 | 46 | 31.1 | 1.10 | 1.20 |
| Noted, model has it lower | 101 | 34 | 27.4 | 1.26 | 1.09 |
| Trial note and nothing else | 13 | 1 | 4.5 | 0.07 | 0.13 |
| No note | 208 | 74 | 75.5 | 0.76 | 0.73 |
| Noted and top three, passed over | 288 | 136 | 132.8 | | 0.85 |

**The note and the choice do the work.** Noted, any rank: 80 placed against 58.5. Without one: 75 against
80.0. It held in all three stretches: April to July (21 against 17.3), September to 18 November, when it was first
written down (46 against 31.2), and since (13 against 10.0). Of 54 facts tried on these horses, dealing the results
at random turns up one this good less than 1 time in 100. Horses with the note and the model behind them that were
passed over ran to their price, so it is not the note alone.

**The model's cut is for steadiness.** The noted horses it leaves out placed less often and returned as much, on a few
long-priced winners. Of 913 facts and pairs of facts, luck finds one as good as "noted and top three" about 6 times in 100.

**A trial entry is as good as a race one.** Of the 172, 130 rest on an entry off a race (58 placed against 44.0), 28 on an
entry off a trial (17 against 10.0) and 13 on a run note alone (5 against 4.1); one has no source. Until 30 Dec this page
and the desk called the note a "race note", which was wrong: what counts is having booked the horse.

The desk's rule itself, two a day at $320 with no roll:

| Two a day | Strikes | $1 came back as | April to July | September on | Worst slide |
|---|--:|--:|--:|--:|--:|
| The model's top three only, as first built | 96 | 0.93 | 0.66 | 1.13 | -$6,134 |
| **Noted and the model's top three** | 57 | **1.18** | 0.94 | 1.25 | -$2,170 |
| Noted only | 94 | 1.22 | 1.05 | 1.32 | -$3,076 |

The 95% interval on the 1.18, resampled by meeting, runs from 0.93 to 1.44. It was found partly on these days, so the
honest expectation is nearer level.

**Nothing works without the notes.** Over 4,148 races in five seasons, each rated by a model that never saw it, every
version of this without a note returned 0.71 to 0.88: any price range, any pool, the day's likeliest one or two. The
more the model disagreed with the price, the worse it did.

**The split hardly matters.** On the 71 horses: all to place 1.20, one part win and two parts place 1.12, the split in
use 1.10, all to win 0.97, quinella with the two shortest 0.86. Place money also swings least.

**No roll beat the same stake each time.** On the 57 strikes:

| Roll | Result | Worst slide |
|---|--:|--:|
| None | +$3,294 | -$2,170 |
| A quarter of the last winner's profit | +$2,964 | -$2,354 |
| A third | +$2,808 | -$2,402 |
| Half | +$2,532 | -$2,508 |
| All of it | +$1,787 | -$2,894 |

The second strike of a day did less well than the first here, which may be chance. Horses given a bigger stake than
that day's usual did worse than the rest in both halves of the year, so nothing here sizes a strike by feel.

**A trial note hides an entry.** `book_tier` gives each runner one tier and a fresh trial note outranks the entry
under it, so 34 of the 47 main horses that read NOTE this season were in the book too. A first cut of these tables
counted them as "only a trial note" and made the rule look better than it is (1.37 since September, not 1.15). Ask
`evidence()["noted"]`, never the tier.

## Decisions

- **The owner chooses, the note and the model cut.** The desk never proposes a bet on a horse that was not taken. One
  not noted, or that the model has fourth or lower, says "Can't be a bet" and why; it can still be said yes to: a flag
  warns and never blocks.
- **Everything closes with the first race:** the horses, how sure, the stake, how many, and whether they roll. Gone
  means HKJC shut the pool or a result is stored, never the clock. After that a stake moves only by the rule.
- **The list is read when a decision is made,** so a note written after a horse was taken counts once it is taken again.
- **The roll, when it is on, is the last strike's profit and not a running total,** and only within the day. A share of
  the running total gave back the whole gain when it was tried.
- **Only strikes feed it.** A multi that lands is not a strike and puts nothing on the next horse.
- **No cap, as asked.** The most a roll can add is half of what the strike before it made.
- **A roll waits for the dividend.** `fetch_run_races` brings the four pools a strike is paid from minutes after each
  race. Until they are in, the desk says the roll is to come and never guesses it.
- **The evening's full read still happens.** `jobs/nightly` took a win dividend to mean a race's whole table was in.
  It now also wants a pool outside those four, which all 6,099 races since Sep 2019 have.
- **Stakes are in $10 units,** HKJC's, so a rolled strike can come out a few dollars off its sum.
- **A withdrawn horse passes its strike to the next one down,** even if that race had been run: the record cannot
  tell when the owner heard of it, and the choice never looks at a result.
- **A horse can be taken with no price and no partners** (`bet="place"`), stored as an accepted decision with
  nobody beside it. The desk's record counts a banker taken, not a ticket.
- **Kelvin's book is unchanged.** Those tickets are multis, so it keeps the multi box and the open ticket.
- **The record starts on 1 Jan 2027.** The 57 strikes above are quoted beside it and never counted.

## Reading it later

`day_one.score()` gives the strikes settled, how many placed against what the place pool expected, what $1 returned
flat, and the money flat and rolled, with the strong picks beside the fair ones. Under 30 it says it is too few to
judge. **Look at 40 strikes, around early April.** If they have placed fewer times than the price expected, stop: that
happens half the time with no edge, about 1 time in 10 if it is half what it looked, and 1 in 100 if it is all there.
