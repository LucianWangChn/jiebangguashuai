# codearts_plan_only.ps1 - deterministic finals planning demo, no automatic Enter.
param(
    [int]$Count = 5,
    [switch]$Launch
)
$ErrorActionPreference = "Stop"
if ($Count -lt 1 -or $Count -gt 20) { throw "Count must be 1..20" }
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$local = Join-Path $root ".local\demo"
$promptFile = Join-Path $local "codearts_plan_only_prompt.md"
New-Item -ItemType Directory -Force -Path $local | Out-Null
Push-Location $root
try {
    $hashes = @()
    $finalPrompt = ""
    for ($i = 1; $i -le $Count; $i++) {
        $text = (& python -m demo.plan_only | Out-String)
        if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($text)) { throw "PLAN_ONLY render failed at run $i" }
        $bytes = [Text.Encoding]::UTF8.GetBytes($text)
        $sha = [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($bytes)).Replace("-", "").ToLowerInvariant()
        $hashes += $sha
        $finalPrompt = $text
        Write-Host "[PASS] PLAN_ONLY render $i/$Count sha256=$sha"
    }
    if (($hashes | Select-Object -Unique).Count -ne 1) { throw "PLAN_ONLY prompt is not deterministic" }
    [IO.File]::WriteAllText($promptFile, $finalPrompt, [Text.UTF8Encoding]::new($false))
    Write-Host "[PASS] PLAN_ONLY stable - prompt saved under .local/demo"

    if ($Launch) {
        $ui = Join-Path $root "tools\codearts_auto_dev.ps1"
        & pwsh -NoProfile -ExecutionPolicy Bypass -File $ui -PromptFile $promptFile -WorkDir $root
        if ($LASTEXITCODE -ne 0) { throw "CodeArts prompt preparation failed" }
        Write-Host "[PASS] CodeArts input prepared - review the prompt, then press Enter manually"
    } else {
        Write-Host "[WAIT] CodeArts UI - add -Launch to paste the PLAN_ONLY prompt; Enter remains manual"
    }
} finally {
    Pop-Location
}
exit 0
