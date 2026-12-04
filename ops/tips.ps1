<#
.SYNOPSIS
    Fetch the week's tipster videos and put what they say on the dashboard.

.DESCRIPTION
    Runs on THIS PC, not the server: YouTube refuses the addresses cloud
    servers use, and answers a home connection. Three steps, each of which
    prints what it did:

      1. harvest   the newest Fact Check previews to raw\factcheck, the
                   newest Racing To Win previews and interviews to
                   raw\rtw, and Horse Detective's latest Threads posts
                   to raw\threads. (Racing & Sports and Ladbrokes' prices
                   are read by the server; Sportsbet was taken out on
                   30 Sep.)
      2. extract   quotes and picks for every upcoming meeting, to out\
      3. push      those to the dashboard, which replaces what each source
                   said before with what it says now

    WHEN: Fact Check publishes its preview at 20:00 two or three days before
    the meeting (Monday for a Wednesday, Thursday for a Sunday by Dec 2026);
    Racing To Win posts its interviews around 16:00 the day before. The
    server has the card and its Chinese names by then on its own (it looks
    four days ahead from 4 Dec 2026). The task "HKRD tips" runs this at
    10:00, 17:30 and 20:30, and a run missed while the PC was off runs when
    it is next on. Running it again later is safe: the dashboard replaces,
    never duplicates.

    Signs in with HKRD_PASSWORD from the repo's .env file.

    -ThreadsOnly reads Horse Detective's feed and any summary card saved
    into raw\threads\images, nothing else, and goes on to extract and push
    only when something it had not seen arrived; the videos already on disk
    go with it. Cheap enough to run every half hour, which is
    what the feed needs: Open RSS serves a copy cached for about half an
    hour and rebuilt from the request before, so each read is about one read
    behind (measured 4 Dec 2026; asking past the cache answers 503). The
    task "HKRD threads" runs it every 30 minutes from 09:00 to 23:00, logging
    to out\threads-run.log, and does not wake the PC. Summary cards are saved
    from the phone into OneDrive\Racing\Horse Detective (HKRD_IMAGES_DIR in
    .env), so one posted an hour before the first race is on the dashboard
    within half an hour of being saved.

.EXAMPLE
    .\ops\tips.ps1               # all three steps
    .\ops\tips.ps1 -DryRun       # harvest, then show what would be sent
    .\ops\tips.ps1 -ThreadsOnly  # Horse Detective alone, pushed if new
#>
[CmdletBinding()]
param(
    [switch] $DryRun,
    [switch] $ThreadsOnly,
    [string] $Base
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
# Horse names are Chinese; a console on a Chinese code page must not make
# Python fall over printing them.
$env:PYTHONUTF8 = "1"

$py = ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

# Every run appends to one log (the scheduled task's `>> out\tips-run.log`),
# so each says when it started: without it, which run missed what cannot be read.
Write-Host ""
$runName = if ($ThreadsOnly) { "threads run" } else { "tips run" }
Write-Host "  ===== $runName $(Get-Date -Format 'yyyy-MM-dd HH:mm') =====" -ForegroundColor Cyan

function Head ($t) { Write-Host ""; Write-Host "  $t" -ForegroundColor Cyan; Write-Host "  $('-' * $t.Length)" -ForegroundColor DarkGray }

# A Hong Kong season opens in September; the titles carry no year.
$now = Get-Date
$season = if ($now.Month -ge 8) { $now.Year } else { $now.Year - 1 }

$baseArgs = @()
if ($Base) { $baseArgs = @("--base", $Base) }

if (-not $ThreadsOnly) {
Head "1. harvest  Fact Check (UCNpEBQatm4NALFlS-HO1nzg)"
& $py tools\harvest_youtube.py --channel UCNpEBQatm4NALFlS-HO1nzg `
    --lang zh-HK yue --season-year $season --kinds preview_zh `
    --pages 2 --limit 6 --out raw\factcheck
if ($LASTEXITCODE -ne 0) {
    Write-Host "  harvest reported a problem; carrying on with what is on disk" -ForegroundColor Yellow
}

Head "1b. harvest  Racing To Win previews + interviews (PLK8zYRjJwINk)"
# Both kinds: the preview carries the pundits' picks race by race. Asking for
# interviews alone is how every preview this season went unfetched.
& $py tools\harvest_youtube.py --playlist PLK8zYRjJwINk `
    --lang en --season-year $season --kinds interview preview `
    --pages 1 --limit 6 --out raw\rtw
if ($LASTEXITCODE -ne 0) {
    Write-Host "  harvest reported a problem; carrying on with what is on disk" -ForegroundColor Yellow
}
}

function Measure-Lines ($f) {
    if (Test-Path $f) { (Get-Content $f -Encoding UTF8 | Measure-Object -Line).Lines } else { 0 }
}
function Count-Posts {
    (Measure-Lines "raw\threads\posts.jsonl") + (Measure-Lines "raw\threads\summaries.jsonl")
}
$postsBefore = Count-Posts

Head "1c. harvest  Horse Detective (Threads, via Open RSS)"
# The feed only ever shows the latest four posts, and nothing that has
# scrolled off can be fetched again, so every run reads it. Its picks go
# up on race-day morning (11:49 on 13 Sep): the 10:00 run can miss one.
& $py tools\harvest_threads.py --out raw\threads
if ($LASTEXITCODE -ne 0) {
    Write-Host "  Horse Detective reported a problem; carrying on without it" -ForegroundColor Yellow
}

Head "1d. read  Horse Detective's summary card (saved images)"
# The race-day card of four picks a race is an image, and nothing may fetch
# it from Threads unattended: it is saved by hand into raw\threads\images (or
# the folder HKRD_IMAGES_DIR names) and read here with Windows' own OCR.
& $py tools\read_threads_images.py --out raw\threads
if ($LASTEXITCODE -ne 0) {
    Write-Host "  summary card reader reported a problem; carrying on without it" -ForegroundColor Yellow
}

if ($ThreadsOnly -and (Count-Posts) -le $postsBefore) {
    Write-Host "  no new Horse Detective post or summary card; nothing to send"
    exit 0
}

Head "2. extract  upcoming meetings"
$extractArgs = @("tools\extract_tips.py", "--upcoming") + $baseArgs
if ($DryRun) { $extractArgs += "--dry-run" }
& $py @extractArgs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

if ($DryRun) {
    Write-Host ""
    Write-Host "  dry run: nothing sent" -ForegroundColor Yellow
    exit 0
}

Head "3. push  to the dashboard"
$pushArgs = @("tools\push_tips.py", "--upcoming") + $baseArgs
& $py @pushArgs
exit $LASTEXITCODE
