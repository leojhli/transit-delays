# Keep collecting without Docker, using Windows Task Scheduler (no administrator needed).
#   .\scripts\install_tasks.ps1             collect from logon on, process hourly, retrain daily
#   .\scripts\install_tasks.ps1 -Uninstall  remove all three tasks (collected data is kept)
param([switch]$Uninstall)
$ErrorActionPreference = "Stop"
$project = Split-Path $PSScriptRoot
$names = "Transit collector", "Transit hourly", "Transit daily"

foreach ($name in $names) {
    if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $name
        Unregister-ScheduledTask -TaskName $name -Confirm:$false
        Write-Output "Removed: $name"
    }
}
if ($Uninstall) { return }

$python = Join-Path $project ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $python)) { throw "Run 'uv sync' in $project first." }
$me = "$env:USERDOMAIN\$env:USERNAME"
$hourly = Join-Path $PSScriptRoot "hourly.ps1"
$shell = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$hourly`""

function Add-Task($Name, $Action, $Trigger, $Settings) {
    Register-ScheduledTask -TaskName $Name -Action $Action -Trigger $Trigger -Settings $Settings | Out-Null
    Write-Output "Added: $Name"
}

# Starts at logon. The second trigger tries again every 5 minutes, which does nothing while the
# collector is running and brings it back if it ever stopped. ExecutionTimeLimit 0 = no limit.
Add-Task $names[0] `
    (New-ScheduledTaskAction -Execute $python -Argument "-m transit_delays.cli collect" -WorkingDirectory $project) `
    @((New-ScheduledTaskTrigger -AtLogOn -User $me),
      (New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 5))) `
    (New-ScheduledTaskSettingsSet -ExecutionTimeLimit 0 -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries)

Add-Task $names[1] `
    (New-ScheduledTaskAction -Execute "powershell.exe" -Argument $shell -WorkingDirectory $project) `
    (New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddMinutes(10) -RepetitionInterval (New-TimeSpan -Hours 1)) `
    (New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 50) -StartWhenAvailable -AllowStartIfOnBatteries)

Add-Task $names[2] `
    (New-ScheduledTaskAction -Execute "powershell.exe" -Argument "$shell -Daily" -WorkingDirectory $project) `
    (New-ScheduledTaskTrigger -Daily -At "04:30") `
    (New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Hours 1) -StartWhenAvailable -AllowStartIfOnBatteries)

Start-ScheduledTask -TaskName $names[0]
Write-Output "Collecting now, and again each time you log in. While the computer is off, nothing is collected."
