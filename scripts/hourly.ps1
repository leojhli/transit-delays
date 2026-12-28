# The same steps as the Airflow "transit_hourly" DAG, for running without Docker.
# Add -Daily to also pick up timetable changes and retrain first.
param([switch]$Daily)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot)

function Invoke-Step([string[]]$Command) {
    Write-Output "== $($Command -join ' ')"
    & uv run --no-sync @Command
    if ($LASTEXITCODE -ne 0) { throw "Step failed: $($Command -join ' ')" }
}

# Scheduled runs have no window, so leave the outcome where it can be found.
$status = "data\last_run.txt"
# The database allows one writer, so the hourly and daily runs take turns.
$turn = New-Object Threading.Mutex($false, "TransitDelaysPipeline")
try {
    try { $mine = $turn.WaitOne([TimeSpan]::FromMinutes(30)) }
    catch [Threading.AbandonedMutexException] { $mine = $true }  # the last run was killed
    if (-not $mine) { throw "Another run did not finish within 30 minutes" }
    if ($Daily) { Invoke-Step transit, static }
    Invoke-Step transit, load
    Invoke-Step transit, weather, --days, 14
    Invoke-Step dbt, build, --project-dir, dbt, --profiles-dir, dbt
    if ($Daily) { Invoke-Step transit, train }
    Invoke-Step transit, dashboard
    "$(Get-Date -Format s) OK" | Out-File $status -Encoding utf8
} catch {
    "$(Get-Date -Format s) $_" | Out-File $status -Encoding utf8
    throw
} finally {
    if ($mine) { $turn.ReleaseMutex() }
}
