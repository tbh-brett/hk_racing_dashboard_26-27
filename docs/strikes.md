# The day's strikes: his horses, the model's cut, a split and a roll

Asked for on 30 Dec 2026, first as one place bet a day and then, the same day, as a few confident strikes:
win and place in portions, the quinella pools beside them, and part of a winner on the next.

**The rule**

1. Before the day's first race he TAKES on the desk every horse he would make his main horse, and says how
   sure he is.
2. The ones the model has fourth or lower are left out.
3. The likeliest winners of the rest, by the model, are the day's strikes, one to a race: two a day until he
   says otherwise.
4. Each is a quarter to win, half to place, and a quarter on the quinella place with the two shortest-priced
   others. $320 is $80, $160, $40 and $40.
5. Where the strike before it that day made money, part of that profit goes on top: half when he called the
   next one strong, a third when fair, a quarter when weak or not said. No cap. Each day starts at the stake.

Code: `hkrd/query/day_one.py` (the rule and its record), `hkrd/jobs/day_one.py` (when it closes),
`hkrd/store/day_one.py` and two tables in `schema.sql` (`day_list`, `day_stake`), `hkrd/jobs/fetch_run_races.py`
(the dividends, during the meeting), `web/assets/desk-one.js` (the box at the top of the desk).
Tests: `tests/test_day_one.py`.

---

## What was measured

Every meeting from 6 Sep to 29 Dec 2026 with a statement (30). A main horse is the banker of a single-race ticket
or a horse backed on its own. "Expected" is how often horses at the same final price have placed since 2019.
The model went live on 1 Oct; September is rated by a model fitted, for each meeting, on earlier races only.

| Main horses | Horses | Placed | Expected | Won | $1 to place |
|---|--:|--:|--:|--:|--:|
| In the model's top three | 116 | 64 | 50 | 22 | 1.06 |
| Fourth or lower | 127 | 32 | 34 | 14 | 0.72 |
| September, top three | 12 | 4 | 5.5 | 2 | 0.50 |
| September, fourth or lower | 22 | 9 | 7 | 8 | 1.11 |

**The cut is not safe.** It was found on October and November and held in December. September, looked at last, went
the other way: the horses it would have left out won 8 of 22. The LEAVE note on the desk says so.

What $1 came back as, by the split and the strikes a day:

| Split | One | Two | Three | Every one |
|---|--:|--:|--:|--:|
| Half win, half place | 1.06 | 1.09 | 1.00 | 0.94 |
| All to place | 1.09 | 0.98 | 1.04 | 1.03 |
| **Win, place and quinella place** | 1.11 | **1.09** | 1.04 | 0.99 |
| Win, place, quinella and quinella place | 1.12 | 1.11 | 1.06 | 1.01 |

They are too close to call, and every one of them lost in September (0.60 for the split in use). Over 56 strikes the
95% interval on the 1.09 runs from 0.81 to 1.37. Striking every horse that qualifies brought back less.

**The pair pools are worth a part of it, with two partners.** Over 30,642 horses at 2.5 to 12 since 2019, $1 with the
two shortest-priced others returned 0.865 in the quinella and 0.867 in the quinella place, against 0.84 to win or to
place. With the next four, over 1,722 favourites at 2.5 to 3.1, that small edge was gone (0.85).

**The roll makes the swings bigger and not the return.** Two strikes a day at $320:

| Roll | Result | Worst slide | Biggest stake |
|---|--:|--:|--:|
| None | +$1,586 | −$1,678 | $320 |
| A quarter of the last winner's profit | +$841 | −$1,942 | $650 |
| A third | +$592 | −$2,031 | $759 |
| Half | +$96 | −$2,207 | $979 |
| A quarter of the running total | +$192 | −$3,872 | $1,456 |
| Half of the running total | −$485 | −$4,937 | $4,094 |

After a first strike that made money the second returned 0.81; after one that lost, 1.03. Neither is more than luck
over 13 days each, and nothing about a winner makes the next one likelier.

## Decisions

- **He chooses, the model cuts.** The desk never proposes a bet on a horse he did not take. A horse the model
  has fourth or lower is marked LEAVE and can still be taken: a flag warns and never blocks.
- **Everything he decides closes with the first race:** the horses, how sure he was, the stake, how many, and
  whether they roll. Gone means HKJC shut the pool or a result is stored, never the clock. After that a stake
  moves only by the rule, so a winner cannot talk him into more than he had already agreed to.
- **The roll is the last strike's profit and not a running total,** for the table above, and only within the day.
- **Only strikes feed it.** A multi that lands is not a strike and puts nothing on the next horse.
- **No cap, as he asked.** The most a roll can add is half of what the strike before it made.
- **A roll waits for the dividend.** `fetch_run_races` now brings the four pools a strike is paid from minutes
  after each race. Until they are in, the desk says the roll is to come and never guesses it.
- **The evening's full read still happens.** `jobs/nightly` took a win dividend to mean a race's whole table was in.
  It now also wants a pool outside those four, which all 6,099 races since Sep 2019 have.
- **Stakes are in $10 units,** HKJC's, so a rolled strike can come out a few dollars off its sum.
- **A withdrawn horse passes its strike to the next one down,** even if that race had been run: the record cannot
  tell when he heard of it, and the choice never looks at a result.
- **A horse can be taken with no price and no partners** (`bet="place"`), stored as an accepted decision with
  nobody beside it. The desk's record counts a banker taken, not a ticket.
- **Kelvin's book is unchanged.** His tickets are multis, so it keeps the multi box and the open ticket.
- **The record starts on 1 Jan 2027.** The 56 strikes above are quoted beside it and never counted.

## Reading it later

`day_one.score()` gives the strikes settled, how many placed against what the place pool expected, what $1 returned
flat, and the money flat and rolled, with his strong picks beside his fair ones. Under 30 it says it is too few to
judge. The next look is the end of March, with the other forward tests.
