# Proposal: the race messenger, phases 1–4

8 Dec 2026. Phase 0 (failures and the race-day check) is live as Fly v99. This document is
the build for the rest. It follows the owner's answers given the same day. **Phases 1,
2 and 2b (the desk on the phone) are built**, as described in `docs/notify.md`; phases 3
and 4 are not.

## What the owner asked for

| Question | Answer | What it means for the build |
|---|---|---|
| Where he reads on a race day | **Phone only** | Every message is complete on its own, with the numbers in the text. A link to the dashboard page is extra, never required. |
| Buzzes per meeting | **Every race** | A race call and a result for every race buzz the phone. That is about 22 on an 11-race Sha Tin card. Everything else arrives silently. |
| Answering back | **Banker / Pass, a one-line reason, post-race review, trial notes** | Telegram's buttons and replies write to the Desk, the banker review and trial notes. This needs a webhook. |
| Sharing | **Just him** | One chat. |
| Before racing | **Book horses + states, model vs pools, what was said, trials to watch** | All four, plus overnight changes. |
| After each race | **Book + Screen four, stewards' incidents, a second look at the next race** | Dividends were **not** chosen. The result message fires on placings and does not wait for the dividend page. |
| Reports | **Night summary, morning after, between meetings, fortnightly ledger** | All four. |
| Money | **No amounts** | Prices, pool sizes and dividends only. No message ever carries a stake, return or balance. |

## The day, message by message

Times are for a Happy Valley Wednesday with race 1 at 18:30. A Sha Tin card moves the same
pattern to the afternoon. Each message is triggered by a state in the database, not by the
clock, so a delayed card or a held race moves its messages with it.

| When | Message | Buzz | Built from (existing `query/`) |
|---|---|---|---|
| Card stored (3–4 days out) | **CARD OUT**: book horses declared by race, with state; trial notes; trials still to watch | yes | `blackbook_band.declared_on`, `book_tier.for_meeting`, `trial_card` |
| A new trial for a declared runner, not noted | **TRIAL TO WATCH**: one message per trial, with **✎ Note** and a link to the replay | silent | `trial_card` |
| A book horse trials, is declared, or gets a gear or vet note | **BETWEEN MEETINGS** | silent | `trials`, `blackbook`, `gear`, `vet` |
| Day before, after the 20:30 tips run | **EVE BRIEFING**: one overview of races in the Briefing's order, then one message per race | overview only | `briefing.meeting`, `screen.meeting`, `tips_summary`, `tips_talk` |
| Race morning | **RACE MORNING**: scratchings, riders, standbys, gear, the model's change after a rider change, the first real prices against the model (place and QPL first), whether the PC's tips arrived | yes | `raceday_card` diff, `gbm`, `pools` |
| Any change after that | **CHANGE**, and that race's call is edited | yes | card fingerprint in the outbox |
| T−20 for **every** race | **RACE CALL** (below) with Banker buttons | yes | `raceday.build_card`, `book_tier.race_line`, `pools`, `money`, `tips_summary` |
| T−10 to the off | **LATE MONEY**: the race call edited each minute (no extra buzz, see the last section) | edits silent | `movement.split_move` / `late_move`, `money.money_arrived` |
| Pool shut | **OFF**: the call is stamped and its buttons removed. Claims are locked from here, as the Desk already enforces | silent | `market_close` |
| Placings stored | **RESULT** (below); review buttons if you claimed a horse | yes | `results.race_result`, `book_tier`, `screen`, `pools.doubles_after_leg` |
| Incidents arrive after the result | the result is edited | silent | `runner_comments` (source `incident`) |
| Last race settled | **NIGHT SUMMARY**: book, Screen four and model tonight, in four pools against expectation; claims still to review | yes | `results.meeting_results`, `book_tier.record`, `banker_review` |
| 07:45 the next day | **MORNING AFTER**: comments on running for book horses and your bankers, new auto-book entries, asleep horses that woke | silent | `runner_comments`, `auto_book`, `book_tier` |
| Every second Monday | **FORTNIGHT**: the ledger (section 5) and the banker review's counts | silent | new `query/alert_ledger` |
| Any time | **SYSTEM** (phase 0, live) | yes | `query/alerts` |

### A race call: complete on a phone, about 20 lines

```
R6 · HV 1650 C3 · 12 run · off 20:45
🟩 #4 GOLDEN EXAMPLE  RAN WELL ✎ trial 2 Dec
🟪 #9 LUCKY SAMPLE    system, NEW
SCREEN   tote  model  pla-pool  qpl-pool
#2       3.1   29%    52%       top 2-4
#4       7.5   11%    31%
#7       9.0    9%    24%
#11     21.0    6%    12%
GAP  #4 place: pool 31% v model 24%
SAID #4 trainer interview (positive) ·
     FC featured #4 · R&S 2-4-9-1
WATCH #7 trialled 5 Dec, no note yet
MONEY QPL $612k · WIN $388k · band: open
[Banker #4] [Banker #2] [Banker #9] [Other] [Pass]
```

A **Banker** button is offered for each book horse and each Screen-four horse, plus
**Other** (reply with a number) and **Pass**. A tap asks **How sure? Strong / Fair / Weak**,
then **Picked by: Me / Kelvin / Someone else**, then **Reply with one line why**. That makes
one Desk decision through `jobs/decide_ticket.decide` (taken with the engine's partners, no
stake), and that writes the claim. **Pass** records nothing and only clears the buttons.
Partners are changed on the Desk page, not on the phone.

### A result

```
R6 RESULT · 20:47 (pool shut 20:45)
1 #2  3.4  Screen 1 · model 1
2 #4  6.1  🟩 RAN WELL (stays)
3 #11 21.0 Screen 4
4 #7  9.0
#9 🟪 7th · slow away, wide no cover
INCIDENT #9: Lost ground at the start.
R7 as the R6-R7 double priced it:
  #3 24% · #8 18% · #1 15% (win pool now: 21/20/12)
Your banker #4: placed ✓
[Read it right] [Read it wrong, placed anyway] [Can't tell]
```

The verdict buttons change with the outcome, using the Desk's own list. When the banker
placed: **Read it right / Read it wrong, placed anyway / Can't tell**. When it didn't:
**Read it right, beaten fairly / Circumstances / Misread / Can't tell**.

## How it is built

```
query/ (existing)          notify/compose_*.py       jobs/notify (every minute, live)
 raceday, book_tier,  ──▶  pure: facts → text +  ──▶  what is due → compose → outbox
 pools, money, results,    buttons; no SQL            → send / edit (notify/telegram)
 briefing, trial_card...
                                                      jobs/fetch_run_races --pending
                                                      (every minute: placings as they post)

Telegram ──webhook──▶ api/routes/telegram.py ──▶ jobs/notify_inbound
  (button taps,        (header secret checked,       decide_ticket.decide / review_banker.save
   replies, /commands)  owner's chat only)           / write_notes.save_trial_note; answers
                                                      the tap, edits the message
```

- **Sending stays on the minute cron that is live now.** The outbox gains two kinds of row:
  - an **edit** row: same key plus a revision number, pointing at the message it edits;
  - a **reply context**: which race, horse or trial a sent message is about, so a tap or a
    reply can be read back.
- **Answering back needs a webhook**, a route open to Telegram alone.
  - The open route is checked by Telegram's secret header (`TELEGRAM_WEBHOOK_SECRET`, a
    third Fly secret) and answers only the owner's chat id.
  - It writes nothing itself: it hands the update to `jobs/notify_inbound`, which calls the
    Desk's, the review's and the notes' existing write paths, so every rule they enforce
    still holds (a claim after the off is marked late, a note's `written_at` never moves).
  - A webhook rather than the minute job checking Telegram for new messages, because a tap
    at T−2 has to land before the off.
- **Placings within a minute or two of being posted.** A new cron line runs
  `fetch_run_races --pending`. It asks only about races whose pool has shut with no result
  stored, one page each, and only once a minute. Today that job runs only when someone
  opens the Speed Map.
- **Incidents** come with the same page, so they reach the result at once when HKJC has
  posted them, and by a silent edit when it posts them later.
- **The second look at the next race** is `pools.doubles_after_leg`, already built. It
  needs the double grid captured at the off, which the odds capture already does.
- **Commands**, since the webhook brings them for free:
  - `/next` resends the next race call;
  - `/race 6` sends race 6's call;
  - `/quiet 60` sends everything silently for an hour;
  - `/status` sends the Freshness strip.

### What it costs the machine

Measured on the PC, and kept small on purpose:
- **The minute tick today:** 0.5 s to load and about 50 ms of reads. That is about 1% of one
  core, and nothing on a day with no racing.
- **A race call:** loads the Race Day modules (1.7 s, once) and builds one card (28 ms on
  Fly). It happens once a race, about 11 times a day. The heavy modules load only on a tick
  that has a call to make, never on an idle one.
- **Late money:** ten edits a race, each one movement read (about 0.2 s).
- **Results:** about five HKJC requests a race between the off and the result.
- **The webhook:** runs inside the web server, which is already loaded. Milliseconds a tap.
- **The eve briefing:** one Screen and Briefing build a meeting, which the page already
  does every ten minutes.

In memory, the minute job is a short-lived 150–250 MB process. That is well inside 3 GB
next to the simulation's 520 MB peak. The CPU load is far below the odds capture's, so no
machine change is needed.

## How it shows on the dashboard

These are proposals, to be agreed before any of them is drawn (no new page-level blocks
without asking):
1. **A Messenger chip on the Freshness strip**, for example `Msgs ✓2m` or
   `Msgs ⚠ 1 failed`, read from the outbox.
2. **A Messenger page**, one file in `web/pages/`, with three tabs:
   - **TODAY**: every message for today's meeting in race order, with its state (sent,
     edited, expired, failed) and a **resend** button.
   - **SETTINGS**: each kind of message on, silent or off; the race-call lead (20 min);
     quiet hours; the late-money threshold. Kept in a `notify_prefs` table.
   - **LEDGER**: the fortnightly table (section 5) over any window.
3. **Links from each message** open the matching Race Day, Results or Trials page. Telegram
   opens them in its own browser, which asks for the dashboard password once.

Nothing else on the dashboard changes. Taps arrive where the Desk, the review and the
Trials page already show them.

## The ledger

Every message names runners, and the outbox keeps the tote, place and QPL prices **at the
moment it was sent**. After the race each named runner is settled like a level ticket in all
four pools at HKJC's dividends, against the price at send time. The settlement reads the
nightly scrape's dividends, which is why the result message itself does not need them.
FORTNIGHT reports by kind of message:
```
RACE CALL · book horse   n=41  WIN 0.94  PLA 1.02  QPL 0.88
LATE RUSH ▲              n=12  WIN 1.10  PLA 0.97
GAP place pool > model   n=30  PLA 1.08
```
A kind that stays at the price for 60 runs can be made silent, and that is the owner's call.

## Phases

| Phase | Builds | What he gets |
|---|---|---|
| **1 Race day** | `fetch_run_races --pending`; RACE CALL, LATE MONEY, OFF, RESULT, CHANGE, NIGHT SUMMARY | every race called and settled on the phone |
| **2 Answer back** | webhook + `jobs/notify_inbound`; Banker/Pass, how sure, picked by, reason by reply; review buttons on the result; `/next /race /quiet /status` | claims written before the off from the phone, the review done in the result message |
| **3 Before and between** | CARD OUT, TRIAL TO WATCH (✎ Note by reply), EVE BRIEFING, RACE MORNING, MORNING AFTER, BETWEEN MEETINGS | the form and Screen analysis the night before, and trials noted from the phone |
| **4 Ledger and page** | outbox prices at send, settlement, FORTNIGHT; the Messenger page and the strip chip | whether the messages earn their buzz |

Each phase can be deployed on a day without racing and is useful on its own. Phase 1 is a
week's careful work. Phase 2 depends on phase 1's messages, and phase 3 on phase 2 for its
note replies.

## Decided for the owner (say if any is wrong)

- The race call goes at **T−20**. Races at either track are about 30 minutes apart, so it
  arrives just after the previous result.
- **Late money** edits the call silently each minute from T−10, labelled *look, don't
  chase* (AGENTS.md: settlement is at the final dividend). **It never buzzes** (changed
  when phase 1 was built). The proposed extra buzz for a 15% move would have fired in 98%
  of races since 1 Oct, and one for 50% on a top-four horse in 53%.
- **Names in English.** Quotes from Chinese sources stay in Chinese, cut to one line.
- **The eve briefing** is one buzzing overview and silent per-race messages, so the phone
  buzzes once the night before, not eleven times.
- **No dividends in the result,** as chosen. The ledger still settles on them from the
  nightly scrape.
