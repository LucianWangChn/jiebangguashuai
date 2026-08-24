param(
    [string]$EvidenceRoot = (Join-Path (Split-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) -Parent) ".local\ws63\evidence\hil"),
    [int]$PollMilliseconds = 500,
    [switch]$Once
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$latestPath = Join-Path $EvidenceRoot "latest-run.json"
$lastStage = $null
$lastFlashLine = 0
while ($true) {
    try {
        $state = Get-Content -LiteralPath $latestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    } catch {
        if ($Once) { throw "Cannot read run state: $($_.Exception.Message)" }
        Start-Sleep -Milliseconds $PollMilliseconds
        continue
    }

    if ($state.stage -ne $lastStage) {
        Write-Host ("[{0}] {1}: {2}" -f $state.updated_at, $state.stage, $state.message) -ForegroundColor Cyan
        $lastStage = $state.stage
    }
    if ($state.flash_log -and (Test-Path -LiteralPath $state.flash_log -PathType Leaf)) {
        $lines = @(Get-Content -LiteralPath $state.flash_log)
        if ($lines.Count -gt $lastFlashLine) {
            $lines[$lastFlashLine..($lines.Count - 1)] | ForEach-Object { Write-Host $_ }
            $lastFlashLine = $lines.Count
        }
    }
    if ($Once -or $state.stage -eq "FINISHED") { break }
    Start-Sleep -Milliseconds $PollMilliseconds
}
