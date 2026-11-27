$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$envFile = Join-Path $projectRoot '.env.local'

function Test-ConfiguredValue([string]$name) {
    $processValue = [Environment]::GetEnvironmentVariable($name, 'Process')
    $userValue = [Environment]::GetEnvironmentVariable($name, 'User')
    if (-not [string]::IsNullOrWhiteSpace($processValue) -or -not [string]::IsNullOrWhiteSpace($userValue)) {
        return $true
    }
    if (-not (Test-Path -LiteralPath $envFile)) { return $false }
    $pattern = '^\s*' + [regex]::Escape($name) + '\s*=\s*(.*?)\s*$'
    foreach ($line in Get-Content -LiteralPath $envFile) {
        if ($line -match $pattern) {
            $value = $Matches[1].Trim().Trim([char[]]@([char]34, [char]39))
            if ($value -and $value -notmatch '^(your[-_ ]|replace[-_ ]|changeme|todo)') { return $true }
        }
    }
    return $false
}

$missing = @('OPENAQ_API_KEY', 'DATABASE_URL') | Where-Object { -not (Test-ConfiguredValue $_) }
if ($missing.Count -gt 0) {
    Write-Error "Daily refresh was not registered. Add the missing setting(s) to the ignored .env.local file: $($missing -join ', '). Values are never printed by this script."
}

$taskName = 'AgriAir Recent Data Refresh'
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
    Write-Error "A task named '$taskName' already exists. It was left unchanged; review it in Task Scheduler before choosing another name."
}
$launcher = Join-Path $PSScriptRoot 'run_scheduled_refresh.ps1'
$powershell = Join-Path $PSHOME 'powershell.exe'
$action = New-ScheduledTaskAction -Execute $powershell -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$launcher`"" -WorkingDirectory $projectRoot
$trigger = New-ScheduledTaskTrigger -Daily -At '11:15AM'
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description 'Refresh recent AgriAir station observations and ECMWF weather inputs; predictions remain disabled.' | Out-Null
Write-Output "Registered '$taskName' to run daily at 11:15 AM local time while this Windows user is logged in."
Write-Output "Logs: $(Join-Path $projectRoot 'datasets\logs\scheduled_refresh.log')"
