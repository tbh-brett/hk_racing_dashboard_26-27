# One bet a day: his horse, the model's cut, one stake

Asked for on 30 Dec 2026. The desk had been built around a banker ticket with four partners and a multi,
and the owner wanted to back one horse a day instead.

**The rule**

1. Before the day's first race he TAKES on the desk every horse he would make his main horse.
2. The ones the model has fourth or lower are left out.
3. Of the rest, the one the model gives the best chance of winning is the day's only bet, to place.
4. The stake is set before the first race and does not change that day.

Code: `hkrd/query/day_one.py` (the rule and its record), `hkrd/jobs/day_one.py` (when it closes),
`hkrd/store/day_one.py` and two tables in `schema.sql` (`day_list`, `day_stake`),
`web/assets/desk-one.js` (the box at the top of the desk). Tests: `tests/test_day_one.py`.

---

## What was measured

On every meeting from 1 Oct to 29 Dec 2026 with a statement (24). A main horse is the banker of a
single-race ticket or a horse backed on its own. "Expected" is how often horses at the same final price
have placed since 2019.

| Main horses | Horses | Placed | Expected | $1 to place |
|---|--:|--:|--:|--:|
| In the model's top three | 104 | 60 | 45 | 1.13 |
| Fourth or lower | 105 | 23 | 26 | 0.64 |

| One horse a day, to place | Days | Placed | $1 to place |
|---|--:|--:|--:|
| **His main horse the model likes best, in its top three** | 24 | 18 | **1.24** |
| The shortest price of the day | 24 | 22 | 1.05 |
| The model's strongest horse, without him | 24 | 16 | 0.82 |
| His best main horse the model had fourth or lower | 22 | 4 | 0.49 |

- **Neither half works alone.** The model's top three without him ran to their prices, which is what
  `docs/ticket-desk.md` found over 4,307 races.
- **It was found on the first 16 days and held on the last 8** (December: 6 of 8, 1.46). The split between
  the two groups of main horses held in December as well (15 of 28 against 7 of 35).
- **It is not proven.** The 95% interval on the 1.24 runs from 0.91 to 1.55, and it was one of several splits
  looked at. The shortest price of the day made money on the same 24 days and returned 0.88 over 637
  days since 2019.
- **Partners do not add value.** Over 1,722 favourites at 2.5 to 3.1 since 2019, $1 returned 0.86 to win, 0.87
  to place, and 0.85 in either pair pool with the next four in the betting.

The figures above use the model's first score for the card. On its latest score the rule placed 16 of 24
(1.12). The desk stores the figures he saw when he last took or passed a horse, or set the stake.

## Decisions

- **He chooses, the model cuts.** The desk never proposes a bet on a horse he did not take. A horse the
  model has fourth or lower is marked LEAVE and can still be taken: a flag warns and never blocks.
- **Closed means the first race has gone:** HKJC shut its pool or a result is stored, never the clock. After
  that a take, a pass, a new score or a new stake changes nothing about the day's bet.
- **A withdrawn horse passes the bet to the next one down.** The record cannot tell when he heard of it, so
  it takes the next even if its race had been run. The choice never looks at a result.
- **A horse can be taken with no price and no partners** (`bet="place"`). It is stored as an accepted
  decision with nobody beside it, which the desk's record counts as a banker taken and not as a ticket.
- **The Q + QP ticket is still there, behind a click.** Kelvin's book is unchanged: his tickets are multis, so it
  keeps the multi box and the open ticket, and nothing filed to it counts here.
- **The record starts on 1 Jan 2027.** The 24 days above are quoted beside it and never counted.

## Reading it later

`day_one.score()` gives the days settled, how many placed against what the place pool expected, and what $1 to
place returned, with his strong picks beside his fair ones. Under 30 days it says it is too few to judge.
The next look is the end of March, with the other forward tests.
