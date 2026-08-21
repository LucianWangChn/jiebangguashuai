$ErrorActionPreference = "Stop"
$tests = @(
    "Test-Ws63ConfirmationGate.ps1",
    "Test-Ws63PnpFallback.ps1",
    "Test-Ws63LinkMapGuard.ps1",
    "Test-Ws63RepositoryPortability.ps1"
)
foreach ($test in $tests) {
    Write-Host "=== $test ===" -ForegroundColor Cyan
    & pwsh -NoProfile -File (Join-Path $PSScriptRoot $test)
    if ($LASTEXITCODE -ne 0) { throw "$test failed with exit code $LASTEXITCODE." }
}
Write-Host "WS63_TEST_SUITE PASS" -ForegroundColor Green
