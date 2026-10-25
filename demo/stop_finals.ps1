# stop_finals.ps1 - stop only processes started by start_finals.ps1.
$ErrorActionPreference = "Stop"
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$stateFile = Join-Path $root ".local\demo\finals-pids.json"
if (-not (Test-Path -LiteralPath $stateFile -PathType Leaf)) {
    Write-Host "[WAIT] finals processes - no state file"
    exit 0
}

try {
    $items = Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json
} catch {
    Write-Host "[FAIL] finals state - invalid JSON; refusing to stop unknown processes"
    exit 1
}

foreach ($item in $items) {
    if (-not $item.pid) { continue }
    $process = Get-Process -Id ([int]$item.pid) -ErrorAction SilentlyContinue
    if ($null -eq $process) {
        Write-Host "[PASS] $($item.name) - already stopped"
        continue
    }
    try {
        Stop-Process -Id $process.Id -ErrorAction Stop
        Write-Host "[PASS] $($item.name) - stopped pid=$($process.Id)"
    } catch {
        Write-Host "[FAIL] $($item.name) - could not stop pid=$($process.Id)"
        exit 1
    }
}
Remove-Item -LiteralPath $stateFile -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath (Join-Path $root ".local\demo\finals-runtime.json") -Force -ErrorAction SilentlyContinue
Write-Host "FINALS_STOP_DONE"
exit 0
