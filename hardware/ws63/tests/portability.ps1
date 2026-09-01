$ErrorActionPreference = "Stop"
$moduleRoot = Split-Path $PSScriptRoot -Parent
$operationalRoots = @($moduleRoot)
$files = Get-ChildItem $operationalRoots -Recurse -File | Where-Object {
    $_.Name -ne "environment.local.json" -and ($_.Extension -in @(".ps1", ".json", ".c", ".h", ".md", ".txt") -or
        $_.Name -in @("CMakeLists.txt", "Kconfig"))
}

$absoluteMachinePaths = Select-String -Path $files.FullName -Pattern '[A-Z]:\\develop\\xingshan' -CaseSensitive:$false
if ($absoluteMachinePaths) {
    $absoluteMachinePaths | Format-Table Path,LineNumber,Line -AutoSize
    throw "Versioned operational files contain local workspace paths."
}

$parseFailed = $false
Get-ChildItem $moduleRoot -Recurse -Filter *.ps1 | ForEach-Object {
    $errors = $null
    [Management.Automation.Language.Parser]::ParseFile($_.FullName, [ref]$null, [ref]$errors) | Out-Null
    if ($errors.Count -gt 0) {
        $parseFailed = $true
        $errors | Format-List
    }
}
if ($parseFailed) { throw "PowerShell parse check failed." }

$workflowSource = Get-Content -LiteralPath (Join-Path $moduleRoot "workflow.ps1") -Raw -Encoding UTF8
$monitorSource = Get-Content -LiteralPath (Join-Path $moduleRoot "internal\monitor-serial.ps1") -Raw -Encoding UTF8
if ($workflowSource -notmatch 'PromptReset\s*=\s*\$PromptReset' -or
    $monitorSource -notmatch 'if\s*\(\$PromptReset\)\s*\{\s*Show-ResetNotice') {
    throw "Monitor RESET reminder is not wired through the public workflow."
}

Get-ChildItem $moduleRoot -Recurse -Filter *.json | Where-Object {
    $_.Name -ne "environment.local.json"
} | ForEach-Object {
    Get-Content -LiteralPath $_.FullName -Raw -Encoding UTF8 | ConvertFrom-Json | Out-Null
}
Write-Host "REPOSITORY_PORTABILITY_TEST PASS"
