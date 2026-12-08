# The race messenger (Telegram or ntfy)

The concept is in `Claude outputs/2026-12-07-race-messenger-concept.md` (in the main
checkout). Where it sits in the code is in `docs/decisions.md` under "The race messenger
is a second presentation layer".

The messages go through one of two channels, whichever is set up
(`notify/transport.py`):
- **Telegram** is the one the later phases want: edits in place, buttons, replies.
- **ntfy** is a push-notification app that needs no account and no phone number. It
  was added on 7 Dec 2026 because Telegram would not send its sign-up SMS to the
  owner's mainland number.

If both are set, Telegram is used.

## Route A: ntfy (no phone number)

1. Install **ntfy** on the phone (App Store or Google Play; the publisher is Philipp
   Heckel).
2. Make a topic name nobody can guess. It works as the password, since anyone who
   knows it can read the messages:

   ```powershell
   .\.venv\Scripts\python -m hkrd.notify.ntfy --new-topic
   ```

3. In the app, press **+** (Subscribe to topic) and paste that name. Leave the server
   as `ntfy.sh`.
4. Add `NTFY_TOPIC=<that name>` to the repo's `.env` (gitignored), then check the phone:

   ```powershell
   .\.venv\Scripts\python -m hkrd.jobs.notify --test
   ```

   Two messages arrive. The first should buzz and the second should not; if both
   buzz, set the topic's own notification settings in the app.
5. For production, set it as a Fly secret yourself:

   ```powershell
   fly secrets set NTFY_TOPIC=... -a hkrd
   ```

Messages pass through ntfy.sh's servers as plain text. Phase 0 sends job names and
error lines, and no message in any phase is to carry stakes or account figures.

## Route B: Telegram

If the old phone still has Telegram signed in, the number does not have to receive an
SMS. Telegram sends a new device's login code **to the Telegram app on the device
already signed in**. Telegram Desktop can also sign in by scanning a QR code from that
phone.

1. In Telegram, open **@BotFather**, send `/newbot`, and give the bot a name and a
   username ending in `bot`. BotFather replies with a **token**. Keep it to yourself;
   it is the bot's password.
2. Open your new bot and press **Start**, so it is allowed to message you.
3. Add `TELEGRAM_BOT_TOKEN=...` to `.env`, then find your chat id:

   ```powershell
   .\.venv\Scripts\python -m hkrd.notify.telegram
   ```

   It prints `chat_id 123456789 (private, ...)`. Add `TELEGRAM_CHAT_ID=...` to `.env`.
4. Check with `--test`, as above, then set both as Fly secrets:

   ```powershell
   fly secrets set TELEGRAM_BOT_TOKEN=... TELEGRAM_CHAT_ID=... -a hkrd
   ```

A machine with neither channel set sends nothing and queues nothing, so the code can be
deployed first.

## Phase 0: what it says

Only what is broken, once per episode, plus one check on each race day. The checks are
in `query/alerts.py`, the wording is in `notify/compose.py`, and the minute job is
`jobs/notify.py`.

| Message | When | Buzz? |
|---|---|---|
| **X failed** | a job's run failed (the odds capture: three in a row); one message for the whole outage, with the last error | yes; silent for fixed odds, background, horse names, track weather, day bias |
| **X is working again** | that job succeeded again; only if the failure was sent | silent |
| **X never finished** | a run opened and was still open three hours later | yes |
| **Odds capture is late** | the next race is within the hour and its capture is older than its own cadence plus 3 min | yes |
| **Odds capture is back** | a capture landed after that message | silent |
| **Results owed** | the Freshness strip's own rule: a meeting that has run has no results | yes |
| **No card check for X** | the scheduled run has not looked for cards in 12 hours | yes |
| **No tips from the PC** | 18:00 the day before a meeting, and no Fact Check, Racing To Win or Horse Detective rows for it | yes |
| **Race day** | 3 hours before race 1, every race day: each source's age, races scored and simulated, tips from the PC | silent if clear; buzzes if anything above is open |

The race-day check goes out whether or not anything is wrong. **If it doesn't arrive on a
race day, the messenger itself is down.**

From 00:30 to 07:30 Hong Kong time messages still go, but silently.

Nothing older than a day is reported, so switching it on does not announce the season's
history.

## How it behaves

- **Each message goes out once.** Every message is queued under a key in
  `notify_outbox`, and a key is never queued twice.
- **No late messages.** A message past its time is marked `expired` rather than sent.
  An odds message expires 10 minutes after its race's off.
- **Failed sends are retried.** A send that fails is kept as `failed` with the
  channel's answer, then tried again each minute, up to 5 times.
- **A ticking job leaves a record.** A tick that sent or failed something writes a
  `notify` row in `job_runs`. If the messenger can't reach its channel, that run fails,
  and the failure is reported once the channel answers again.
- **`--dry-run`** prints what would be sent now, without queuing or sending anything.

## Later phases (not built)

See the concept, section 9:
- card out;
- the briefing the night before;
- race morning;
- race calls with the late-money edits and the Banker / Pass / Note buttons;
- results;
- the night summary;
- the alert ledger.

These need per-race results and dividends during a meeting first. At present
`fetch_run_races` runs only from the Speed Map, and it stores no dividends.
