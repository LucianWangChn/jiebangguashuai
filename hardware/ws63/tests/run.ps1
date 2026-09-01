$ErrorActionPreference = "Stop"
$tests = @(
    "confirmation.ps1",
    "pnp.ps1",
    "link-map.ps1",
    "runtime-config.ps1",
    "peap-overlay.ps1",
    "security.ps1",
    "portability.ps1",
    "profile-variable-collision.ps1",
    "utf8-json-input.ps1"
)
foreach ($test in $tests) {
    Write-Host "=== $test ===" -ForegroundColor Cyan
    & pwsh -NoProfile -File (Join-Path $PSScriptRoot $test)
    if ($LASTEXITCODE -ne 0) { throw "$test failed with exit code $LASTEXITCODE." }
}
Write-Host "WS63_TEST_SUITE PASS" -ForegroundColor Green
