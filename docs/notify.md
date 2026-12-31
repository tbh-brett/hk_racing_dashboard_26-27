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

## Phase 1: race day

Built 8 Dec 2026 from the owner's answers (`docs/proposal-messenger.md`). The checks
are in `query/race_calls.py`, the facts in `query/race_facts.py`, the wording in
`notify/compose_race.py`, and the minute's race-day half in `jobs/notify_race.py`.

| Message | When | Buzz? |
|---|---|---|
| **Race call** | T−20 for **every** race, until its pool shuts | yes |
| ⤷ *late money* | the call is edited each minute from T−10 with the move of each horse it named | edit (silent) |
| ⤷ *off* | when the pool shuts the call is stamped and stops changing | edit (silent) |
| **R changed** | a scratching or a new rider after the call was sent; the call is rebuilt | yes |
| **Result** | when the race's placings are stored, about 2 to 6 minutes after the off | yes |
| ⤷ *incidents* | HKJC's incident lines that arrive after the placings | edit (silent) |
| **Night summary** | when every race has its placings | yes |

**A race call** holds:
- **Your book:** each book horse with its state, its price, the model's chance and the
  place pool's chance, and its tier with that tier's record since 7 Oct.
- **The Screen's four:** tote, model win, model place and place pool.
- **GAP:** where the model and the place pool differ by 5 points or more.
- **QPL pool top:** the pool's top two pairs.
- **SAID:** interviews with their tone, the Racing & Sports and Racing To Win picks,
  Fact Check features.
- **WATCH:** a standout or positive trial since the last run, with no note.
- **MONEY:** the money in the four pools.

**A result** holds:
- the first four, each with its price, its Screen rank and its new book state;
- where the book and the Screen's four finished outside the first four;
- incident lines for those horses, without the routine ones;
- the next race as the double pool priced it.

Dividends are left out, as the owner chose.

**The night summary** counts the book, the Screen's four and the Screen's top pick:
won and placed, against what the final win and place pools expected.

**The late money never buzzes.** The proposal had one extra buzz for a 15% move. Over
200 races since 1 Oct, a horse in the market's top four moved:
- 25% or more in the last ten minutes in **88%** of races;
- 50% or more in **53%** of races.

A buzz that fires in most races carries no news.

**Placings arrive within minutes.** A cron line runs `fetch_run_races --quiet` every
minute. It asks HKJC about a race only between its pool shutting and its placings being
stored, and for no more than three hours.

**On ntfy** the calls, results and summary arrive, but nothing is edited.

## Phase 2: answering back

Built 8 Dec 2026. Telegram sends every tap and reply to `POST /api/telegram/hook`
(`api/routes/telegram.py`). The route is open past the site password, because Telegram
carries no session. It answers only with the shared secret in Telegram's
`X-Telegram-Bot-Api-Secret-Token` header, and only for the owner's chat. Everything
then goes through `jobs/notify_inbound.py`, which writes only through the desk's and
the review's own write paths. Their rules still hold: a decision after the off is
refused or marked late, a claim made before the off is never rewritten, and a verdict
has to agree with the result.

| On the phone | What it does |
|---|---|
| **YES** or **NO** under the evening's list | the Briefing's own YES and NO, for one horse (phase 5, below) |
| `/picks` | that list, now, for the next meeting |
| **Take a banker** under a race call | the race's runners to tap one of, then **how sure** (Strong / Fair / Weak), then **who picked it** (Me / Kelvin / Someone else). That takes the desk's ticket on that banker with the engine's partners (`decide_ticket.decide`, no stake), which writes the claim the review grades. |
| **Reply** to "Why #N?" | the claim's one-line reason |
| a **verdict** under a result | the banker review's verdict (`review_banker.save`); the buttons offered depend on whether it placed, and that horse's row goes away once tapped |
| `/next`, `/race 6` | the race call, now, with its buttons until the off |
| `/quiet 60`, `/loud` | everything arrives silently for an hour; `/loud` ends it |
| `/status` | the Freshness strip, anything broken, and today's messages by state |

### Phase 2b: the desk on the phone

Built 8 Dec 2026, when the desk page had been used once (17 Nov) and the review last on
20 Nov, against 299 statement bets in October and 196 in November. It came with a rule,
**every race is answered before the off, Banker or Pass**, and a question at T−15 on each
race that was not. That question went on 31 Dec 2026: 68 asked, 5 answered. The list of
the evening before took its place (phase 5), and a race call now offers a banker without
asking for one.

- **Banker flow.** Take a banker → which horse → how sure → who picked it → **what it is built on**: the
  desk's ten reasons, tapped on and off, then Done (`banker_record.REASONS`: trial, run,
  pace, rider, stable, market, weak race, draw, class, gut). Done takes the ticket.
  Then:
  - **Change partners** asks for numbers by reply and makes it the desk's "edited"
    ticket.
  - **Why #N?** takes the one-line reason by reply.

  Each step calls the desk with the **whole** claim so far (`notify_claim_draft`),
  because the desk replaces a decision whole. Logic: `jobs/notify_desk.py`.
- **Circumstances.** A *Circumstances* verdict asks which ones. The stewards' report
  ticks what it names (`derive/circumstances`), and the owner's taps decide. Logic:
  `jobs/notify_review.py`.
- **Night note.** Under the night summary, "A line on the night?" by reply is saved as
  the night's note (`review_banker.reflect`, race 0).
- **The night summary** says how each horse he said YES to ran, and lists the bankers
  still waiting for a verdict.

Past bets with no claim are left alone, as the owner chose.

**When the buttons appear.** They show only once `TELEGRAM_WEBHOOK_SECRET` is set.
Until Telegram is pointed at the dashboard a tap would go nowhere. A race call's
buttons go at the off, and every edit before that sends them again, because Telegram
drops a message's buttons on any edit that leaves them out.

**Setting it up (once).** The secret is in the repo's `.env`.
1. Stage it on Fly:

   ```powershell
   fly secrets set --stage "TELEGRAM_WEBHOOK_SECRET=$((Select-String -Path .env -Pattern '^TELEGRAM_WEBHOOK_SECRET=(.*)').Matches[0].Groups[1].Value)" -a hkrd
   ```

2. Deploy.
3. Point Telegram at the dashboard. This needs the code from main:

   ```
   python -m hkrd.notify.telegram --set-webhook https://hkrd.fly.dev/api/telegram/hook
   ```

   Once the webhook is set, `python -m hkrd.notify.telegram` with no arguments (find the
   chat id) stops working, because Telegram sends updates to one place only.
   `--delete-webhook` undoes it.

Every tap writes a `notify_inbound` row to `job_runs`, so a failing webhook shows up in
the failure check. If the answer back to the phone fails, the route still answers 200,
so Telegram does not deliver the same tap twice.

## Phase 3: around the meeting

Built 8 Dec 2026. The checks are in `query/meeting_calls.py`, the facts in
`query/meeting_facts.py`, the wording in `notify/compose_brief.py`, and the job in
`jobs/notify_meeting.py`.

| Message | When | Buzz? |
|---|---|---|
| **Card out** | a stored card up to four days ahead, 08:00–22:00, until the eve takes over. Each race's book line (the Briefing's own words), and up to 8 trials to watch, each with a ✎ button. | yes |
| **Eve overview** | the night before at 21:00, after the PC's 20:30 tips run. Every race in a line: reasons to read it, book horses, a lone leader. | only when the list below does not come with it |
| **Eve race** | right after the overview, one per race: the race call's facts, plus the Briefing's reasons to read it. Each keeps the field it showed. | silent |
| **Your horses** | last in that same minute: the horses to say YES or NO to (phase 5) | yes |
| **Race morning** | four hours before race 1: what changed since the eve showed each field | only if something changed |
| **Book horses trialled** | a trial day in the last two days with a book horse in it, rated as the Trials page rates it, with ✎ buttons | silent |
| **Comments in** | HKJC's comments on running, which arrive 4–5 days after a meeting, for the book horses and bankers that ran (bankers and placed horses first, at most 12), plus the auto-book's new entries | silent |

The trials worth watching are every declared book horse, plus any runner whose trial
read standout or positive, with a trial since its last run and no note from the owner.

**"The morning after" became "comments in".** The comments on running, and the
auto-book that reads them, arrive 4–5 days after a meeting. A message the next morning
would have had nothing in it.

**✎ trial notes.** A ✎ tap asks for the note by reply (`jobs/notify_notes.py`), and
the reply is written through `write_notes.save_trial_note`, the Trials page's own write.
It is dated when written, which is before the race it will be counted for.

No message can be refused for its length: `notify.fit` cuts at a line, closes a
`<pre>` left open, and says it cut.

## Phase 5: your horses, YES or NO

Built 31 Dec 2026 (`jobs/notify_picks.py`, `notify/compose_picks.py`). A strike counts only
a YES given before race 1 (`docs/strikes.md`), and the phone's only question was "Banker or
Pass?" fifteen minutes before each race. Now it asks once, the evening before.

- **When.** 21:00 the night before, once the model has rated the card. It is that hour's one
  buzz: the eve overview goes silent beside it. The list is the last message of the minute,
  so its buttons are at the foot of the chat.
- **What.** Every horse of his in the model's top three, likeliest winner first: the
  Briefing's own list in the Briefing's own order (`query/day_picks`). Each has the draw, the
  rider, the model's win and place chance, what it has done since he booked it, and his own
  words. No prices, which would be stale by morning, and no money, as in every message.
- **A tap is the page's own write** (`decide_ticket.decide`): a YES on the phone is a YES on
  the Briefing and the Desk, and the other way round. A YES said again writes nothing, so a
  reason or partners given on the Desk stay.
- **The buttons never move:** one row a horse, whatever was answered. How sure he is stays on
  the page for that reason.
- **It keeps itself up to date.** An answer given on the page, a scratching, a new rider, a
  new rating or a new note shows within a minute, as a silent edit. A minute with nothing new
  costs one query (`meeting_calls.picks_mark`).
- **One reminder at most:** four hours before race 1, and only if nothing at all was answered.
- **The newest copy is the list.** After a reminder or `/picks`, the older copy becomes one
  line that says there is a newer one.
- **It locks with race 1,** as the page does: HKJC shutting the pool, or the result, never the
  clock. The buttons go and the message says what stands.
- **On race day** a race call names the horses he said YES to and which are the day's bets, and
  the night summary says how they ran.

## Booking and noting from a result, and replies that find their question

Built 8 Dec 2026 (`jobs/notify_book.py`).

**Under every result:**
- **📓 Book a horse:** shows the field in finishing order. Pick a horse, then:
  1. "why book it?" asks for one line, which becomes the thesis;
  2. the blackbook's own tags appear, with what the stewards' report names already
     ticked;
  3. **Book it** books the horse through `write_book.promote_to_blackbook`, the
     Blackbook page's own write, sourced to the race.

  A horse already in the book is not booked twice: the line is kept as a run note on
  this run.
- **✎ Note a run:** pick a horse, then send the note (`write_notes.save_note`, the
  Form Guide's own write).

**Replies find their question.** A text that replies to none of the bot's questions goes
to the newest one still open from the last 20 minutes. `notify_prompts.answered_at` says
which are open; `store/connect` adds the column to the live table. On 8 Dec the first
trial note from the phone replied to the trials list rather than to the question under
it, and was not saved; this is why. A text that answers nothing is told so in one line,
not with the help list.

**No force reply (15 Dec).** Every question used to be sent as a Telegram force reply.
Telegram keeps a force reply attached to whatever is typed next, in every chat and on
every device, until the question is answered. One unanswered ✎ on CASA ROCHESTER rode
along on every message sent, and any plain line sent with it attached would have been
filed as that horse's note.
- **Questions are plain messages now.** Your next message is the answer, as above.
- **A reply to a question already answered is never saved over the answer.** If it
  reads as a question, it is answered as one.
- **The old force-reply questions were taken down once** by the minute job
  (`jobs/notify_unstick`, remembered in `notify_prefs.force_reply_cleared`).
  Answering one on one device did not clear it on the others: the stuck CASA ROCHESTER
  question had been answered the night before. So the job did two things, because
  neither alone is sure on every Telegram app:
  - it deleted every question message from the last 48 hours, answered or not, which
    is as far back as Telegram lets a bot delete;
  - it sent one silent "the reply box no longer opens by itself" to the private chat
    and the group, with Telegram's remove-keyboard markup.

  The question rows and the notes are untouched, so an open question still takes the
  next message.

## Any horse, any time, and keeping the book tidy

Built 8 Dec 2026 (`jobs/notify_horse.py`, `query/horses.py`, `jobs/notify_book.py`).

| On the phone | What it does |
|---|---|
| `/horse jin sheng` | the horse on one screen: its book entry and state, its next race, its last three runs, its latest trial and how many notes you have on it, with 📓 Book and ✎ Note |
| `/book jin sheng` | books it from its last run, the same steps as 📓 under a result; a horse that has only trialled is booked from its trial |
| `/note jin sheng` | a note on its last run, or a choice between that run and a trial since |
| **🤖 The automatic book added N** (silent, the day it adds them) | ✓ Adopt makes a pick yours (`write_book.adopt`); ✗ Drop retires it |
| **💤 Asleep in your book** (Mondays 10:00, silent) | ↺ Keep starts the count again (`write_book.renew`); 💤 Retire closes the entry; untouched, it stays asleep and muted |
| **📓 NAME is declared** (buzz) | a book horse in a card after the card was announced: booked since, or added to the field |

**Card out names your book horses.** The card-out message lists each book horse
declared, by name and state. It keeps those names, so the "is declared" message only
covers what is new since. That message never fires for a horse that has already run
today, and never for a card announced before names were kept.

A message that falls due with nothing in it is stored as `skipped`, so the minute job
does not build it again. An example is a Monday with no asleep horses.

## Replays, a layout in sections, and a group with topics

Built 10 Dec 2026 (`notify/links.py`, `notify/topics.py`, `jobs/notify_topics.py`).
Asked for because "I can't really remember much just from looking at words", and
because the messages could look overwhelming.

**▶ plays HKJC's replay.** The links are the ones the dashboard pages build
(`web/assets/vocab.js`: `replayUrl` for a race, `trialReplayUrl` for a trial), now in
`query/replays.py`. Nothing is fetched or stored. A trial without a known course gets no
link, because a link to the wrong course's trial plays a different set of horses.
Telegram can't play HKJC's stream inside the chat, so a tap opens HKJC's player.

**The address is shown, not hidden (11 Dec).** Telegram asks "Open link?" before any
link whose text hides its address, and a bot can't switch that off. A link that shows
its address opens at once. HKJC's address is 250 characters, so the phone shows the
dashboard's short one, `▶ hkrd.fly.dev/v/20261014-5`, and `api/routes/replay` forwards
it to HKJC:
- `20261014-5` is race 5 on 14 Oct;
- `20261123-ch8` is Conghua trial batch 8 on 23 Nov.

That route is open past the site password. It reads nothing and can only forward to an
HKJC replay, and Telegram's browser carries no session. The address is plain text, not
an `<a>`, so Telegram links it as a plain link. Checked on 11 Dec: Telegram returned a
`url` entity for it, where a hidden ▶ was a `text_link`.

| Where | The ▶ |
|---|---|
| `/horse` | each of the last three runs and the latest trial. Your own run or trial note sits under the run it is about. Each run shows its rider, gate, weight carried and running positions, its tags from the results scrape (⚑ trip, 🩺 vet findings first; the Form Guide's routine filter), then the first four one a line, each with its own gate, weight and positions |
| a race call | each book horse's last run (▶ last run), and each trial to watch |
| a result | the race itself, next to the title |
| card out | each trial to watch |
| book horses trialled / standout trials | each trial |
| comments on running | each run |
| the ✎ and 📓 questions | "▶ watch it, then send your note" |

**Sections, and detail behind a tap.** Each message has headed sections (📓 Your book,
📊 Screen four, 🏆 Winners and so on). Secondary detail sits in a collapsed block that
opens with a tap ("show more"):
- in a race call: what was said, trials to watch and the money in the pools;
- in a result: the stewards' lines;
- in card out: the declared book.

The card-out book is grouped by state (won, won up in class, ran well, woken, new
yours, new auto-book, asleep), one line a horse. A horse with two active book entries
used to be listed twice. In a race call, asleep book horses share a single line.

**Message length is what Telegram counts:** the text after the HTML is parsed, in
UTF-16 units (`notify.visible`). A link's address is free. A message over the limit is
cut at a line, with every open tag closed (`notify.fit`).

### A group with topics (optional)

One bot, in a private group with Telegram's Topics turned on, one topic a stream:

| Topic | What goes there |
|---|---|
| 🏇 Race day | your horses to say YES or NO to, race calls, results, changes, the night summary (and the night-note question) |
| 🌙 Briefings | card out, eve (overview and each race), race morning |
| 📓 Book & trials | book horses trialled, standout trials, comments on running, auto-book picks, a book horse declared, the Monday sweep |
| ⚠ System | failures, working again, the race-day check |
| ✍ Ask & notes | where you type `/picks`, `/horse`, `/book`, `/note`, `/next`, `/status`; answers come back there |

Each topic can be muted on its own. Keep Race day and System loud.

**Why not a second bot:** a button answers only the bot that sent it. A separate
"inputs" bot could never take the Banker, verdict, ✎ or 📓 taps.

**Set it up (once, on the phone):**
1. Make a group with just you and @hkrd_brief_bot.
2. In the group settings, turn on **Topics**.
3. Make the bot an **admin** with "Manage topics" on. As an admin it also reads plain
   replies, not only commands.
4. Type `/setup` in the group.

The bot makes the five topics and says in each what it is for. From the next minute,
every message goes to its topic. Running `/setup` again finds the same topics and
re-makes any you deleted. `/setup private` sends everything back to the private
chat, and the private chat always answers commands.

**How it is told apart:**
- **The owner is recognised by who sent a message** (`from.id` = `TELEGRAM_CHAT_ID`,
  which is his user id), not by the chat it came from.
- **Only two chats are answered:** the private chat and the group on record
  (`notify_prefs.tg_group`). A group never set up is answered only for `/setup`.
- **Each tap or message is answered where it came from:** same chat, same topic
  (`telegram.conversation`).
- **How a sent message is named:** in the private chat by its bare number, which is
  the form every earlier row has. Anywhere else it is `chat/number`, so edits and
  replies find the right chat.

## Questions about horses

Built 11 Dec 2026 (`query/ask.py`, `notify/compose_ask.py`, `jobs/notify_ask.py`). It
is deterministic, not a language model.

| Ask | Command | Answer |
|---|---|---|
| *replay storming dragon vs meowth* | `/vs storming dragon, meowth` | every race and trial the two met in, newest first, who finished in front, each horse's tags in each race, a ▶ each |
| *stats luck is back* | `/stats luck is back` | its record by class, trip, track and going: runs, wins, first three, and the wins the final win pool expected |
| *last run run run smart st turf* | `/runs run run smart st turf` | its runs that meet the conditions, laid out as `/horse` lays a run |

**Conditions:**
- the course, ST or HV;
- turf or AWT;
- a trip, like 1200;
- a class: C3, class 3, G1 or Griffin;
- the going: good, yielding, wet and so on;
- how many: "last run", "last 3".

**How a name is found:**
- **By its letters only.** Apostrophes, spaces and hyphens are ignored, so `let’s have
  fun` (the phone's curly apostrophe), `lets have fun` and `LET'S HAVE FUN` are one
  horse. On 10 Dec the first two found nothing.
- **A typo gets "Did you mean…" buttons** and is never acted on unasked.
- **In a sentence, names are matched as whole words, longest first.** So RUN RUN SMART
  is not read as RUN SMART, and "class" is not the horse CLASS when a longer name is
  there.

**When typed words count as a question:** only when they read as one AND name a horse.
They must start like a question ("show", "replay", "stats", "last", "how"…), end with
"?", or set two horses against each other. Anything else, such as a note typed without
pressing reply, still goes to the bot's open question. A direct reply to one of the
bot's questions always answers it.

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

See `docs/proposal-messenger.md`:
- **phase 4:** the ledger and the Messenger page.
