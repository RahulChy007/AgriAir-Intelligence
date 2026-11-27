$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$logDirectory = Join-Path $projectRoot 'datasets\logs'
$logPath = Join-Path $logDirectory 'scheduled_refresh.log'
New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
Start-Transcript -Path $logPath -Append | Out-Null
try {
    Set-Location -LiteralPath $projectRoot
    python -m data_pipeline.ingestion.refresh_recent
    $refreshExitCode = $LASTEXITCODE
}
finally {
    Stop-Transcript | Out-Null
}
exit $refreshExitCode
