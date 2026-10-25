[CmdletBinding()]
param(
    [switch]$CleanDesktop,
    [switch]$UseHdc,
    [switch]$SkipCodeArtsCheck
)

# One entry point for a fresh demonstration day. It deliberately does not
# install the HAP: the tested tablet build stays installed, while its saved LAN
# configuration lets the presenter simply open the app after this script ends.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$stateFile = Join-Path $root '.local\demo\finals-real-state.json'

function Test-LocalPort([int]$Port) {
    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        $wait = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
        if (-not $wait.AsyncWaitHandle.WaitOne(250)) { return $false }
        $client.EndConnect($wait)
        return $true
    } catch { return $false } finally { $client.Dispose() }
}

function Test-VerifiedFinalsListener([int]$Port, [string]$RequiredFragment) {
    $listeners = @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
    if ($listeners.Count -eq 0) { return $false }
    foreach ($listener in $listeners) {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)" -ErrorAction SilentlyContinue
        $command = if ($null -eq $proc) { '' } else { [string]$proc.CommandLine }
        $hasRepositoryPath = $command -like "*$root*"
        $isDedicatedRelay = $RequiredFragment -eq 'voice.finals_relay' -and
            $command -like '*voice.finals_relay*' -and
            $command -like '*--host 0.0.0.0*' -and
            $command -like '*--port 8796*' -and
            $command -like '*--allow-lan*'
        if ($command -notlike "*$RequiredFragment*" -or (-not $hasRepositoryPath -and -not $isDedicatedRelay)) {
            return $false
        }
    }
    return $true
}

if ($CleanDesktop) {
    & pwsh -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'open_clean_demo_desktop.ps1')
}

$ports = @(8787, 8790, 8795, 8796)
$occupied = @($ports | Where-Object { Test-LocalPort $_ })
$requiredByPort = @{ 8787 = 'iot_gateway'; 8790 = 'agent.exe'; 8795 = 'finals_semantic_bridge.py'; 8796 = 'voice.finals_relay' }
$unverified = @($occupied | Where-Object { -not (Test-VerifiedFinalsListener $_ $requiredByPort[$_]) })
if ($occupied.Count -eq $ports.Count -and $unverified.Count -eq 0) {
    Write-Host '[PASS] Xingju AI services are already ready; no restart was needed.' -ForegroundColor Green
    exit 0
}
if ($occupied.Count -gt 0) {
    if ($unverified.Count -gt 0) {
        throw "Ports already occupied by an unverified service ($($unverified -join ', ')); refusing to stop it."
    }
    Write-Host '[....] Recovering an incomplete previous Xingju AI run' -ForegroundColor Cyan
    & pwsh -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'stop_finals_real.ps1')
    if ($LASTEXITCODE -ne 0) { throw 'The previous finals stack could not be stopped safely.' }
}

$startArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $PSScriptRoot 'start_finals_real.ps1'), '-SkipBaselineReset')
if ($UseHdc) { $startArgs += '-UseHdc' }
if ($SkipCodeArtsCheck) { $startArgs += '-SkipCodeArtsCheck' }
& pwsh @startArgs
if ($LASTEXITCODE -ne 0) { throw 'Xingju AI did not finish startup. Read the error above; services were not marked ready.' }

$worker = Start-Process -FilePath 'pwsh.exe' -ArgumentList @(
    '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $PSScriptRoot 'defer_finals_baseline.ps1')
) -WorkingDirectory $root -WindowStyle Minimized -PassThru
$state = Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json
$state | Add-Member -NotePropertyName baseline_worker_pid -NotePropertyValue $worker.Id -Force
$state | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $stateFile -Encoding UTF8
Write-Host "[....] Deferred device baseline worker started (pid=$($worker.Id)); it will finish after the StarFlash board reports ONLINE." -ForegroundColor Cyan

Write-Host ''
Write-Host '[READY] Now open the already-installed tablet app, then power the StarFlash board.' -ForegroundColor Green
Write-Host '        For the CodeArts segment, say the new-device sentence; the interactive CodeArts window opens automatically.'
