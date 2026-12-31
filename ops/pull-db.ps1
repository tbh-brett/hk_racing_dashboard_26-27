<#
.SYNOPSIS
    Pull a consistent copy of the production database to this PC, for analysis.

.DESCRIPTION
    gbm-SPEC 14.9: the research copy is Fly's database. The PC's own hkrd.db
    stops wherever it was last synced (on 29 Sep 2026: 9 Sep, and no trials
    after 2 Sep), and an analysis run on it is an analysis of the past.

    Reads only, on the machine. The work is in ops\pull_db.py, which says how
    and why: SQLite's online backup at nice 19, then only the blocks that
    differ from the copy already here, in small checked pieces.

    Writes hkrd-fly.db in the folder it is run from (git-ignored, like every
    *.db). The copy it replaces is kept once, as hkrd-fly.prev.db. A pull that
    fails leaves both as they were.

    Never the other way round. Production holds bets, the blackbook and odds
    snapshots no local copy has; sending a database UP is ops/install-db.sh,
    and nothing here does it.

    Use it: python -m hkrd.jobs.replay_gbm --db hkrd-fly.db
            $env:HKRD_DB = "hkrd-fly.db"   (for the lab, claude\tools\model-lab)

.EXAMPLE
    .\ops\pull-db.ps1
#>
[CmdletBinding()]
param([string] $App = "hkrd", [string] $Out = "hkrd-fly.db")

# Any Python from 3.11 will do; nothing beyond the standard library is used.
# Each candidate is run, because Windows puts a python.exe on PATH that only
# opens the Store.
$candidates = @((Join-Path $PSScriptRoot "..\.venv\Scripts\python.exe"))
$candidates += @(Get-Command python, py -CommandType Application -All -ErrorAction SilentlyContinue |
                 ForEach-Object { $_.Source })
foreach ($py in $candidates) {
    if (-not (Test-Path $py)) { continue }
    & $py -c "import sys; sys.exit(sys.version_info < (3, 11))"
    if ($LASTEXITCODE -ne 0) { continue }
    & $py (Join-Path $PSScriptRoot "pull_db.py") --app $App --out $Out
    exit $LASTEXITCODE
}
Write-Host "  No Python 3.11 or later was found on this PC." -ForegroundColor Red
exit 1
