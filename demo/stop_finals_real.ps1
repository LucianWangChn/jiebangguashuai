[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$stateFile = Join-Path $root '.local\demo\finals-real-state.json'

function Stop-RecordedProcess([object]$State, [string]$Property, [string]$Label) {
    $raw = $State.$Property
    if ($null -eq $raw) { return }
    $pidValue = [int]$raw
    $process = Get-Process -Id $pidValue -ErrorAction SilentlyContinue
    if ($null -eq $process) {
        Write-Host "[PASS] $Label already stopped"
        return
    }
    $startedAt = [DateTimeOffset]::Parse([string]$State.started_at)
    $processStarted = [DateTimeOffset]$process.StartTime
    if ($processStarted -lt $startedAt.AddMinutes(-2)) {
        Write-Warning "$Label pid=$pidValue predates this finals run; refusing to kill a possibly unrelated process."
        return
    }
    Stop-Process -Id $pidValue -Force
    Write-Host "[PASS] stopped $Label pid=$pidValue"
}

if (Test-Path -LiteralPath $stateFile -PathType Leaf) {
    $state = Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json
    Stop-RecordedProcess $state 'relay_pid' 'voice relay'
    Stop-RecordedProcess $state 'bridge_pid' 'semantic bridge'
    Stop-RecordedProcess $state 'agent_pid' 'Product Agent launcher'
} else {
    Write-Warning 'No finals-real-state.json found; only the Gateway stop will be attempted.'
}

# Gateway has its own transactional shutdown and restores AUTO; never force-kill it.
& pwsh -NoProfile -File (Join-Path $root 'gateway\run.ps1') -Action Stop
if ($LASTEXITCODE -ne 0) {
    throw 'Gateway stop did not confirm safe AUTO restoration.'
}

Remove-Item -LiteralPath $stateFile -Force -ErrorAction SilentlyContinue
Write-Host 'FINALS_REAL_STOPPED'
