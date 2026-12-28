# Deploying the dashboard

One machine on Fly.io, one volume, one SQLite file, replicated continuously to
object storage. This document is the runbook: first deploy, restoring from
backup, and what to do when a scrape fails.

---

## What you have to sign up for

Three accounts. Two of them are free at this size.

| What | Why | Cost at this size |
|---|---|---|
| **Fly.io** | Runs the container and holds the volume the database sits on. | ~US$5–7/mo for one `shared-cpu-1x` machine with 1 GB RAM, plus ~US$0.15/mo for a 1 GB volume. |
| **Object storage, S3-compatible** — Cloudflare R2, Backblaze B2, or Fly's own Tigris | Litestream streams the SQLite WAL here. This is the copy that survives the machine. | Free. The database is 33 MB; R2's free tier is 10 GB and B2's is 10 GB. |
| **A domain** (optional) | `hkrd.fly.dev` works out of the box and is HTTPS. A domain only buys you a nicer URL. | ~US$10–15/yr, whatever registrar you like. |

**You do not need a database service.** No Supabase, no Neon, no RDS, no
Planetscale. The database is a 33 MB file with 342,065 rows, and every query on
it measures 0.000s locally against 1.09s for a full-table read. Putting it
behind a network would add a round-trip to each of the hundreds of queries a
page makes, in exchange for nothing this workload needs.

**Serverless hosts will not work.** Vercel, Netlify, Cloudflare Pages and AWS
Lambda have no persistent writable filesystem, and SQLite is a file. This needs
a container with a volume attached, which is what Fly, Railway, Render and
Hetzner all provide. Fly is what the config in this repo is written for.

### Which object store

Any of the three works. R2 has no egress charges, which matters if you ever
restore repeatedly; Tigris is one fewer signup because Fly provisions it with
`fly storage create`; B2 is the cheapest per GB, which is irrelevant at 33 MB.
Pick R2 if you have no preference.

---

## First deploy — the one-command way

On Windows, open **PowerShell**, `cd` to this repo, and run:

```powershell
.\ops\deploy.ps1
```

It installs flyctl if it is missing, signs you in, creates the app and the
volume, asks for the two R2 values, generates and sets the dashboard password,
builds the database, deploys, uploads the database and then checks that both
the health endpoint and replication are actually working. Every step checks
whether it has already been done, so it is safe to re-run after a failure.

The R2 secret is read with `Read-Host -AsSecureString` and piped to
`fly secrets import` on **stdin** — never as a command-line argument. So it
does not appear in PowerShell history, in the process list, or in any file.

```powershell
.\ops\deploy.ps1 -LegacyRepo C:\code\hk_race_dashboard   # if the old repo is elsewhere
.\ops\deploy.ps1 -SkipUpload                              # deploy the app, no data
```

On macOS or Linux there is no script — run the steps below by hand; they are
the same sequence.

## First deploy — by hand

You need `flyctl` installed and `fly auth login` done.

### 1. The bucket and its keys — Cloudflare R2

In the Cloudflare dashboard:

1. **R2 → Create bucket.** Name it `hkrd-backups`. Location: *Automatic*, or
   *Asia-Pacific* to sit near the machine. **Leave the jurisdiction unset** —
   picking EU or FedRAMP changes the endpoint hostname, and the one below stops
   working.
2. **R2 → Manage API Tokens → Create API Token.**
   - Permission: **Object Read & Write**
   - Scope it to `hkrd-backups` only, not "all buckets". This token is going
     into an environment variable on an internet-facing machine; there is no
     reason for it to reach anything else in the account.
   - TTL: forever, unless you want to diarise a rotation.
3. Copy the three things it shows you **once**: the Access Key ID, the Secret
   Access Key, and the S3 endpoint. Put all three in your password manager
   before closing the page — the secret is not shown again.

The endpoint is `https://<account-id>.r2.cloudflarestorage.com`. The account ID
is also on the R2 overview page if you lose it.

Four things that matter, all checked against the Litestream 0.3.13 binary
rather than assumed:

**The endpoint is the host ONLY — do not include the bucket.** R2's bucket page
shows a URL with the bucket on the end, and it is the obvious thing to copy:

| | |
|---|---|
| shown on the bucket page | `https://<account-id>.r2.cloudflarestorage.com/hkrd-backups` |
| `LITESTREAM_ENDPOINT` | `https://<account-id>.r2.cloudflarestorage.com` |
| `LITESTREAM_REPLICA_URL` | `s3://hkrd-backups/hkrd` |

Litestream appends the bucket from the replica URL itself. Pointed at a local
server and watched, the two forms produce:

```
endpoint host only        ->  /hkrd-backups?delimiter=%2F&prefix=hkrd%2Fgenerations%2F
endpoint with the bucket  ->  /hkrd-backups/hkrd-backups?delimiter=%2F&prefix=hkrd%2Fgenerations%2F
```

The bucket doubles. It does not fail at sign-in, either — the signature is
computed before the path is resolved, so a wrong endpoint and wrong keys give
the same `401 Unauthorized` and you will spend the afternoon on the keys.

**`LITESTREAM_REGION=auto`.** R2 has no regions and rejects a real one.

**The endpoint is required.** Left empty, Litestream talks to Amazon and fails
with a credentials error that names the wrong problem entirely.

**The credentials are pinned in `ops/litestream.yml`, not left to the
environment.** Litestream's S3 client falls through to the AWS SDK's default
credential chain, and an `AWS_ACCESS_KEY_ID` in the container silently beats
`LITESTREAM_ACCESS_KEY_ID` — measured: with both set, the request went out
signed with the ambient one. Fly sets no AWS credentials, so this is not a live
fault; naming them in the config keeps it one env var further from becoming
one. Nothing for you to do, but it is why the config repeats them.

Path-style addressing needs no configuration — Litestream uses it automatically
once an endpoint is set, and R2 accepts it.

Tigris instead, if you would rather not leave Fly:

```bash
fly storage create        # prints the bucket name and the three credentials
```

### 2. The app and the volume

```bash
fly apps create hkrd
fly volumes create hkrd_data --region sin --size 1
```

1 GB is roughly thirty times the current database. Fly volumes can be grown
later and cannot be shrunk.

### 3. The secrets

```bash
fly secrets set \
  HKRD_PASSWORD="$(python -c 'import secrets; print(secrets.token_urlsafe(24))')" \
  LITESTREAM_REPLICA_URL="s3://hkrd-backups/hkrd" \
  LITESTREAM_ACCESS_KEY_ID="..." \
  LITESTREAM_SECRET_ACCESS_KEY="..." \
  LITESTREAM_ENDPOINT="https://<account-id>.r2.cloudflarestorage.com"
```

Print the generated password and put it in your password manager before you
close the terminal — it is not stored anywhere you can read it back from.

`HKRD_PASSWORD` is not optional. The app refuses to start without it, on
purpose: it serves the whole betting ledger and the blackbook, and a deploy
that has forgotten its secret must fail rather than publish them. Minimum
twelve characters, also enforced.

`HKRD_BETS_PASSWORD` is a second, separate password for the Bets page alone
(the page, `/api/bets` and the statement import), for when the site password
is shared with other readers. It is asked for after the site password, never
instead of it. Twelve characters minimum, and it must differ from
`HKRD_PASSWORD`. Unset, Bets sits behind the site password only.

```bash
fly secrets set HKRD_BETS_PASSWORD="$(python -c 'import secrets; print(secrets.token_urlsafe(18))')"
```

### 4. Ship it

```bash
fly deploy
```

The first boot finds no database and no replica, so it starts empty. That is
expected — the next step fills it.

### 5. Get the data up there

The database is built from the old repo and pushed once. It is not in git (33
MB of derived data does not belong there, and the old repo's `.git` reached 229
MB doing exactly that).

```bash
# locally, from a checkout with ../hk_race_dashboard beside it
python -m hkrd.jobs.bootstrap --legacy ../hk_race_dashboard

# push it, with the machine RUNNING and to a path beside the live file
fly machine list                      # note the machine id
fly sftp put hkrd.db /data/hkrd.db.new -a hkrd
fly ssh console -a hkrd -C /app/ops/install-db.sh
fly machine restart <id> -a hkrd
```

**Not with the machine stopped, and not straight over `/data/hkrd.db`.** Both
are the obvious thing and both are wrong, for different reasons:

- **SFTP needs the machine running.** hallpass — the SSH server flyctl
  connects to — is a process *inside* the VM. A stopped machine has no SSH
  server, so the transfer has nothing to reach. Stopping first to make the
  copy safe is not an option that exists.
- **A running machine holds the database open**, with a WAL and a shared
  memory index beside it describing the file being replaced. Written over in
  place, SQLite recovers the old WAL onto the new database. It opens fine
  afterwards and is wrong in ways nothing reports.

`ops/install-db.sh` is the middle step and does three things: it checks that
what arrived is a readable database with an intact `runners` table and refuses
without changing anything if it is not; it renames the new file over the old
one, which is atomic and leaves the running processes on the old inode until
they exit; and it deletes the WAL, the shared memory index and Litestream's
local generation state, all of which belong to the database that was replaced.
The restart is what makes uvicorn and Litestream reopen the new file — and
Litestream, finding no local state, takes a fresh snapshot of what is actually
there rather than continuing a generation that no longer matches.

Within ten seconds Litestream will have replicated it. Confirm:

```bash
fly logs -a hkrd | grep litestream
fly ssh console -a hkrd -C "litestream snapshots -config /app/ops/litestream.yml /data/hkrd.db"
```

### 6. Check it

```bash
fly open                              # the login form
curl https://hkrd.fly.dev/api/health  # {"ok":true} — open, says nothing else
```

Sign in, then `/api/ops/status` shows what is in the database, how old the
latest meeting is, and when the scrape last ran.

---

## Restoring from backup

This is the whole reason Litestream is there. It applies whether the volume was
lost, the machine was destroyed, or the database was corrupted by something you
did on purpose.

```bash
# 1. Stop writing. A restore into a live database races the scraper.
fly machine stop <id>

# 2. Move the bad file aside rather than deleting it — it is evidence, and it
#    is also the only copy of anything written since the last sync.
fly ssh console -a hkrd -C "mv /data/hkrd.db /data/hkrd.db.broken"

# 3. Restore. Litestream reads the replica URL from the environment.
fly ssh console -a hkrd -C \
  "litestream restore -config /app/ops/litestream.yml /data/hkrd.db"

# 4. Start, and check the row counts against what you expect.
fly machine start <id>
curl -b "$COOKIE" https://hkrd.fly.dev/api/ops/status
```

To restore to a moment before a bad write rather than to the latest state:

```bash
litestream restore -config /app/ops/litestream.yml \
  -timestamp 2026-08-27T14:00:00Z -o /data/hkrd.db
```

Retention is 30 days (`ops/litestream.yml`). Beyond that the generation is
gone, and the recovery is a fresh `bootstrap` from the legacy repo plus a
re-scrape of everything since.

**If a restore ever fails, the entrypoint refuses to start the app.** That is
deliberate. A machine that starts with an empty database begins replicating
that emptiness over the backup within ten seconds, which turns a recoverable
problem into an unrecoverable one. If you see `RESTORE FAILED. Refusing to
start.` in the logs, fix the credentials or the bucket — do not work around it
by deleting the replica config.

That guard rests on Litestream distinguishing two cases, which it does —
verified against the 0.3.13 binary, both branches:

| Situation | `restore -if-replica-exists` | What the entrypoint does |
|---|---|---|
| Replica reachable, no backups in it yet (a genuine first boot) | logs `no matching backups found`, **exit 0**, writes no file | starts with an empty database |
| Endpoint unreachable, or the credentials are wrong | logs `cannot fetch generations: ...`, **exit 1**, writes no file | refuses to start |

Without that distinction the flag would swallow an auth failure and the
protection would be decorative.

---

## When a scrape fails

### How you find out

Not from the logs. The dashboard tells you: `/api/ops/status` carries
`scrape_state`, and it has four values because the fix for each is different.

| `scrape_state` | What happened | What to do |
|---|---|---|
| `ok` | The last run finished and reported no errors. | Nothing. |
| `failed` | It ran and said what broke. `last_scrape.detail` names it. | Below. |
| `running` | A row was opened and never closed. Either it is running right now, or the process was killed mid-scrape. | Check `started_at`. More than ten minutes ago means it was killed; just re-run it. |
| `never` | Nothing has ever run on this machine. | The schedule is not wired up — check `fly logs` for the `schedule` line at boot. |

`stale: true` alongside `scrape_state: ok` means the scrapes are working and
there simply has not been a meeting for more than six days. That is a normal
summer. It never fails the health check, and Fly will not restart the machine
for it.

### Run it by hand

**From the dashboard.** Every source in the freshness strip is a button: click
`Card`, `Odds`, `Results`, `Trials` or `Vet` and that source is fetched now.
The chip then shows what the run wrote — never a bare tick, because a scrape
that succeeded and stored nothing is the failure the strip exists to catch.
This is the fastest path and needs no SSH.

The failure it will tell you about in words rather than a 500 is HKJC not being
reachable from the machine. An odds capture that HKJC answered about the wrong
meeting comes back 200 with the reason in the payload — the run happened, it
stored nothing, and it knows why. See **Live odds** below.

**Over SSH**, when you want the dry run or the whole nightly sweep:

```bash
fly ssh console -a hkrd
nice -n 19 python -m hkrd.jobs.nightly --db /data/hkrd.db --dry-run   # what would it do?
nice -n 19 python -m hkrd.jobs.nightly --db /data/hkrd.db             # do it
```

`--dry-run` makes no requests at all. It reads the database and prints the
window with a reason per date, so you can see what the job thinks is
outstanding before it fetches anything.

### The failures you will actually see

**`the database has this meeting but the scrape returned no races`**
The card was fetched on Tuesday, so we know Wednesday raced, and Wednesday
night came back with nothing. Usually HKJC published results late. Re-run it;
the window reaches four days back, so a meeting missed on the night is picked
up the next morning without any intervention.

**`all N probes returned a page that would not parse`**
Either HKJC changed the race card layout or the site is unreachable from Fly.
Check one date by hand in a browser before assuming the worst — a week with no
racing and a changed layout look identical from inside the job, which is why it
says so out loud rather than exiting quietly on an empty window.

If the layout has changed, the parser will name the column it could not find.
That is by design: every parser here maps columns by header text and raises on
a shape it does not recognise, because the alternative is a trainer's name
landing in the horse column and nothing looking wrong for three days.

**`dividends: ...` or `vet: ...` in the warnings**
Not failures. Dividends and vet records only exist after a race is run, and the
job reports what was absent rather than treating it as an error. They arrive on
the next run.

**`dividends 2026-12-23 HV R9: '2ND QUADRELLA' is not a pool this parser knows`**
HKJC has added a pool or renamed one. Everything else on the page was stored,
and that pool's rows were left out rather than put under the pool above it. Add
the label to `POOLS` in `ingest/dividends.py`, and to `LEGS` if it spans races;
the meeting is read again while it is inside the window. `could not be read` in
the same place is a combination or an amount written a new way.

**`could not read the trial day list`**
The trials job asks HKJC which trial days exist rather than guessing weekdays —
measured over the 2025-26 archive, trials fall on Tue, Thu and Fri equally
(26.4% of 159 days each), Mon 16.4%, and Sat and Wed a handful of times, so a
Tuesday/Thursday schedule would miss 47% of them. If the list itself cannot be
read the job exits 1 rather than reporting "nothing new", because that is the
one failure that would otherwise look like success forever.

### The schedule

`ops/crontab`, in Hong Kong time. Five `nightly` runs a day (07:00, 13:00,
19:00, 22:45, 23:45) and two trial runs (12:00, 20:00). On Monday and Thursday
at 09:15, `reread_meetings` reads the meetings just run again in full, with the
stewards' report, and then an extra `nightly` run fetches the next card, which
is what the Results and Card buttons were pressed for. No race calendar is
encoded anywhere: the job reads the database, works out what is outstanding,
and asks HKJC only about dates it cannot already answer. A quiet night is a
handful of requests and no writes, and it does not even run the derive pass.

```bash
fly logs -a hkrd | grep -A20 "window"     # what the last run decided
```

---

## Routine operations

```bash
fly deploy                                   # ship a change
fly logs -a hkrd                             # everything, including the scrapes
fly ssh console -a hkrd                      # a shell on the machine
fly machine restart <id>                     # after a config change

fly secrets set HKRD_PASSWORD="..."          # change the password (restarts)
```

**Any job started by hand on the machine starts with `nice -n 19`.** The web
server and the jobs share one shared vCPU, and a job at normal priority takes
the CPU from every page. On 2026-09-25 the post-deploy repair, rebuild_tempo and
scrape_meeting, run at normal priority, held the load at 1.5-1.6 and put every
page over ten seconds for more than an hour. At nice 19 the job gets only the
CPU no request wants. `ops/crontab` does the same for everything but the odds
capture. A job already running can be lowered in place with
`renice -n 19 -p <pid>`.

Changing `HKRD_PASSWORD` invalidates every existing session immediately — the
cookie is signed with the password as the key, so a changed password makes
every outstanding cookie fail its signature check. That is the logout-everywhere
button.

### The fund API

The HKTB fund app reads a small private API from this machine
(`docs/fund-api.md`). `hkrd.listen` serves it from the dashboard's own process
on `[::]:8081`, which Fly's private network reaches as `hkrd.internal:8081` and
the internet does not. It starts only when the token secret is set:

```bash
fly secrets set FUND_API_TOKEN="$(openssl rand -hex 32)" -a hkrd   # restarts
fly logs -a hkrd | grep "fund API"         # "[::]:8081, private network only"
```

Give the fund app the same value as its `HKRD_API_TOKEN`. Never list 8081 in
`[http_service]` or a `[[services]]` block. Don't deploy between two hours before
the fund's first leg and the last result: the fund app carries on from its copy,
but its odds and results stop moving.

### The race messenger

The minute job `hkrd.jobs.notify` sends the owner's Telegram what is broken
(`docs/notify.md`), through Telegram or ntfy. It sends nothing until one is set:

```bash
fly secrets set NTFY_TOPIC="hkrd-..." -a hkrd                            # ntfy, restarts
fly secrets set TELEGRAM_BOT_TOKEN="..." TELEGRAM_CHAT_ID="..." -a hkrd   # or Telegram
fly ssh console -a hkrd -C "python -m hkrd.jobs.notify --db /data/hkrd.db --dry-run"
```

`--dry-run` prints what would be sent now and sends nothing.

### After a deploy that changes the model

A deploy replaces the CODE. It does not touch the volume, so every derived row
stays exactly as the previous model wrote it and every page goes on showing
them without a word. Rebuilding one archive's `runner_sarr` from `sarr-1.0` to
`sarr-1.1` moved 99.8% of scores, 39.5% of ranks and the top-rated horse in
19.5% of races — and the only symptom was the ratings looking wrong while every
fix was committed.

So after a deploy carrying a model change, run these **in this order**, one line
each. Each is safe to re-run.

```bash
fly ssh console -a hkrd -C "nice -n 19 python -m hkrd.jobs.coverage --db /data/hkrd.db"
```

Read the `model generation of each derived table` section. Anything marked
BEHIND prints its own rebuild command, already carrying `--db /data/hkrd.db`.
Usually that is:

```bash
fly ssh console -a hkrd -C "nice -n 19 python -m hkrd.jobs.rebuild_sarr --db /data/hkrd.db"
```

Minutes, not seconds. Then re-run `coverage` and check nothing still says
BEHIND. Only once it is clean do the two jobs that read `runner_sarr` to
regenerate published constants:

```bash
fly ssh console -a hkrd -C "nice -n 19 python -m hkrd.jobs.fit_blend --db /data/hkrd.db"
fly ssh console -a hkrd -C "nice -n 19 python -m hkrd.jobs.fit_backtest --db /data/hkrd.db"
```

Neither writes anything. Each prints figures to compare against the constants
in `hkrd/model/blend.py` and `hkrd/model/backtest.py`; `fit_backtest` prints a
`MEASURED` block ready to paste over the one in the source. If the figures
differ materially, update the constants **and** the docstrings beside them that
quote them, then commit and deploy again.

**Order matters.** Both fits read `runner_sarr`, so running them against a table
a generation behind fits the wrong model and publishes constants that describe
something the page is not showing.

### Live odds

`hkrd.jobs.scrape_odds` runs **every minute**, all day. Almost every tick does
nothing: it reads the card, finds no meeting due a capture, and returns in
0.3 seconds without touching the network. Simulated against a real Sha Tin
card, 1,103 of the 1,501 ticks over a meeting's 25-hour cycle answer from the
database alone.

It needs no browser. Odds are rendered by JavaScript on `bet.hkjc.com`, but
that page is a single-page app reading `info.cld.hkjc.com/graphql` — declared
in the site's own `/Config/GlobalConfig.js` — and `ingest/odds.py` reads the
same endpoint with `requests`. A whole meeting is one request and under a
second. This is why the cron line is armed at all: the image carries no
Chromium and never did, so for as long as the capture drove Playwright the
line stayed commented out and the odds table held only what the legacy import
rescued.

**The schedule is dumb; the job decides.** How often a race is worth re-pricing
depends on how far it is from its off, and only the database knows that.
`scrape_odds.CADENCE_MINUTES` holds the ladder:

| Time to off | Win/place | Pair odds |
|---|---|---|
| more than 3 hours | hourly | every 3 hours |
| 3 hours – 30 min | every 15 min | every 15 min |
| 30 – 10 min | every 5 min | every 5 min |
| last 10 min, through the off | **every minute** | every 5 min |
| the tick that sees HKJC shut the pool | kept | **kept** |
| more than 30 min past the off | settled — dropped | settled — dropped |

The last band is the point. The money arrives in the final five to ten minutes;
a flat 15-minute schedule samples the only window that moves three times. The
band runs *through* the scheduled off rather than stopping at it, because a
delayed start is real and the price that settles the bet is the one at the
actual off.

Pairs are sampled more coarsely for a reason that is arithmetic, not taste. A
14-runner field has 14 win prices and 182 pair prices, so pairs are 88% of the
rows. Measured on disk at 106 bytes a row, pairs on the win ladder would be
0.93 GB a season against a 1 GB volume that nothing ever deletes from. The two
ladders differ overnight, where the market barely moves, and in the last ten
minutes, where it moves most. So the tick that sees the shut keeps the pairs
whatever their ladder says, and the last pair price is the one a ticket was paid
at (28 Dec 2026, `docs/decisions.md`).

**The day before counts.** HKJC opens a market at 13:00 the day *before*
racing. The job looks at today's meeting first and falls through to tomorrow's,
so the overnight market is recorded rather than lost — before this it was
picked up from noon on the day, by which time race 1 was thirty minutes from
the off.

**Size.** Measured, not estimated: ~63,000 rows and ~6.7 MB per meeting, so
roughly **0.6 GB a season**, and `odds_snapshots` is the one table nothing
prunes. The volume was extended from 1 GB to **5 GB** on 2026-09-05 — about
eight seasons of headroom for US$0.75/month against US$0.15. It grew in place,
with no restart and no downtime:

```bash
fly volumes list -a hkrd
fly volumes extend <volume-id> -s 5
```

Fly volumes can be grown but never shrunk, and they go to 500 GB, so running
out of room is a one-command problem for as long as this app exists.

### Why not a second machine for the scraper

Because a Fly volume attaches to **exactly one machine**, and the database is a
file on it. A second machine would either have no data or a second copy of it,
and two SQLite files both taking writes diverge within one meeting — the
scraper would be writing odds the dashboard could not see, and the dashboard
would be settling bets the scraper did not know about. There is no merge back
from that.

It also would not buy anything. The whole reason to split a scraper off is that
it is heavy, and this one is not: reading a meeting's odds is one HTTP request
and 0.6 seconds, and ~73% of the one-minute ticks never leave the machine at
all. The measured constraint was never CPU or memory — it was **disk**, and
disk is a volume setting, not a machine count.

The same answer applies to a separate analysis machine. The derive pass is the
heaviest thing here (it holds a season in memory, which is why the VM has 1 GB
rather than 512 MB), but it *writes* — `runner_et`, `runner_sarr`,
`runner_pace` — so it has to run where the volume is for the same reason.

If a second machine ever becomes genuinely necessary, the thing that changes
first is the database: Postgres or LiteFS, not a second SQLite file. That is a
much larger change than this app has earned, and `fly.toml` explains why one
machine and a local file is the right trade for a dashboard read between races
where every query measures 0.000s.

One failure mode is worth knowing, because it is the reason this capture has a
guard at all:

**A reply about the wrong meeting.** `raceMeetings(date:, venueCode:)` does not
answer "no such meeting". Measured against the live endpoint: asking on
2026-09-04 for 2026-09-08 ST returned the 2026-09-05 S1 simulcast card, with
nothing to say the filter had been ignored. Storing that would file one
meeting's prices under another's race numbers, forever. So the job asks HKJC
which meeting id it files this date and venue under, and refuses the whole
capture if any pool does not carry that id as a prefix. The refusal is recorded
as a failed run with the reason on it, not raised as a traceback — the next
tick is a minute away. This replaces the old stale-DOM fingerprint guard, which
existed for the same reason against a different mechanism.

Run it by hand for one meeting. Naming a date bypasses the ladder and captures
every race:

```powershell
.\.venv\Scripts\python -m hkrd.jobs.scrape_odds --date 2026-09-06 --venue ST
```

---

## Deploying a release that changes the schema

The Blackbook release (`closed_date`, `blackbook_trigger`) is the first one
that does. Two things about it are worth knowing before pressing deploy, and
both were found by measurement rather than reasoning.

### The migration runs on the machine, not on your laptop

`ops/entrypoint.sh` starts `uvicorn`, which runs `api.app._warm`, which calls
`init_store.run()` → `store/connect.init_db` → `_migrate`. `fly.toml` sets
`HKRD_DB=/data/hkrd.db`, so it migrates the real file on the volume.

Nothing needs to be run by hand, and the database does **not** need to be
rebuilt or re-uploaded. `ops/install-db.sh` is for replacing a database, which
this is not.

### `init_store` is no longer a no-op

It used to be only `CREATE ... IF NOT EXISTS`, and its own docstring said so.
A release that REPLACES a column cannot be additive: `_migrate` moves the
meaning across and then `ALTER TABLE ... DROP COLUMN`. It is idempotent — every
step checks the schema before touching it — but the first boot after such a
release is the moment the production file changes shape.

### The concurrency, which nearly broke this deploy

`ops/entrypoint.sh` starts **supercronic before uvicorn**, and `scrape_odds`
runs every minute and also calls `init_db`. So the first boot after a schema
change is two processes racing to migrate one file.

With a deferred `BEGIN` that fails. A transaction that reads the schema and
then writes takes a read lock and tries to upgrade it, and in WAL mode SQLite
refuses to WAIT on that upgrade — it returns `SQLITE_BUSY` immediately, so
`busy_timeout = 30000` never gets a chance. Measured: **12 failures in 12
attempts**, and the failing side would have been the API's startup hook, so the
machine would have failed its health check and the deploy would have rolled.

`_migrate` now runs under `BEGIN IMMEDIATE`, which takes the write lock before
the read. The loser waits out the busy timeout, re-reads a schema the winner
has already migrated, and does nothing. 0 failures in 12.
`tests/test_store.py` pins it.

### What to do if it goes wrong

Litestream replicates within `sync-interval: 10s`, so the migrated schema
reaches R2 almost immediately — the pre-migration state is recoverable only
from the retention window, which is **168h (7 days)**. That is the real safety
net and it is not indefinite.

```powershell
fly logs -a hkrd                    # the startup hook reports what it did
```

A restore to a point in time before the release is
`litestream restore -timestamp <RFC3339>`; see the restore section above.
