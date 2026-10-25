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

function Stop-OwnedPortProcess([int]$Port, [string]$RequiredFragment, [string]$Label) {
    # The launcher process can exit before the service it spawned.  Recover the
    # real listener only when both its command line and repository path prove
    # that it belongs to this finals stack; never kill an unrelated program
    # that merely happens to use the same port.
    $listeners = @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
    foreach ($listener in $listeners) {
        $pidValue = [int]$listener.OwningProcess
        $process = Get-CimInstance Win32_Process -Filter "ProcessId=$pidValue" -ErrorAction SilentlyContinue
        $command = if ($null -eq $process) { '' } else { [string]$process.CommandLine }
        $hasRepositoryPath = $command -like "*$root*"
        # The relay is launched as ``python -m voice.finals_relay``. Python
        # does not retain its working directory in CommandLine, so prove this
        # one special process by its module and its complete dedicated socket
        # signature instead of mistakenly treating it as unknown.
        $isDedicatedRelay = $RequiredFragment -eq 'voice.finals_relay' -and
            $command -like '*voice.finals_relay*' -and
            $command -like '*--host 0.0.0.0*' -and
            $command -like '*--port 8796*' -and
            $command -like '*--allow-lan*'
        if ($command -notlike "*$RequiredFragment*" -or (-not $hasRepositoryPath -and -not $isDedicatedRelay)) {
            Write-Warning "$Label is listening on $Port (pid=$pidValue), but it is not a verified finals process; refusing to stop it."
            continue
        }
        Stop-Process -Id $pidValue -Force -ErrorAction Stop
        Write-Host "[PASS] stopped $Label listener pid=$pidValue"
    }
}

function Stop-OwnedCommandProcess([string]$RequiredFragment, [string]$Label) {
    $processes = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object { ([string]$_.CommandLine) -like "*$root*" -and ([string]$_.CommandLine) -like "*$RequiredFragment*" })
    foreach ($process in $processes) {
        Stop-Process -Id ([int]$process.ProcessId) -Force -ErrorAction Stop
        Write-Host "[PASS] stopped $Label pid=$($process.ProcessId)"
    }
}

if (Test-Path -LiteralPath $stateFile -PathType Leaf) {
    $state = Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json
    Stop-RecordedProcess $state 'relay_pid' 'voice relay'
    Stop-RecordedProcess $state 'bridge_pid' 'semantic bridge'
    Stop-RecordedProcess $state 'agent_pid' 'Product Agent launcher'
    Stop-RecordedProcess $state 'baseline_worker_pid' 'deferred baseline worker'
} else {
    Write-Warning 'No finals-real-state.json found; only the Gateway stop will be attempted.'
}

# Also catch child processes left behind by an interrupted launcher. The checks
# above make this precise and safe even if the JSON state file was removed.
Stop-OwnedPortProcess 8796 'voice.finals_relay' 'voice relay'
Stop-OwnedPortProcess 8795 'finals_semantic_bridge.py' 'semantic bridge'
Stop-OwnedPortProcess 8790 'agent.exe' 'Product Agent'
Stop-OwnedCommandProcess 'defer_finals_baseline.ps1' 'deferred baseline worker'

# Gateway has its own transactional shutdown and restores AUTO; never force-kill it.
& pwsh -NoProfile -File (Join-Path $root 'gateway\run.ps1') -Action Stop
if ($LASTEXITCODE -ne 0) {
    throw 'Gateway stop did not confirm safe AUTO restoration.'
}

Remove-Item -LiteralPath $stateFile -Force -ErrorAction SilentlyContinue
Write-Host 'FINALS_REAL_STOPPED'
