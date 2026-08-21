$ErrorActionPreference = "Stop"
$repoRoot = Split-Path $PSScriptRoot -Parent
$operationalRoots = @(
    (Join-Path $repoRoot "tools"),
    (Join-Path $repoRoot "firmware")
)
$files = Get-ChildItem $operationalRoots -Recurse -File | Where-Object {
    $_.Name -ne "environment.local.json" -and $_.Extension -in @(".ps1", ".json", ".c", ".md", ".txt")
}

$absoluteMachinePaths = Select-String -Path $files.FullName -Pattern '[A-Z]:\\develop\\xingshan' -CaseSensitive:$false
if ($absoluteMachinePaths) {
    $absoluteMachinePaths | Format-Table Path,LineNumber,Line -AutoSize
    throw "Versioned operational files contain local workspace paths."
}

$parseFailed = $false
Get-ChildItem (Join-Path $repoRoot "tools") -Recurse -Filter *.ps1 | ForEach-Object {
    $errors = $null
    [Management.Automation.Language.Parser]::ParseFile($_.FullName, [ref]$null, [ref]$errors) | Out-Null
    if ($errors.Count -gt 0) {
        $parseFailed = $true
        $errors | Format-List
    }
}
if ($parseFailed) { throw "PowerShell parse check failed." }

Get-ChildItem (Join-Path $repoRoot "tools") -Recurse -Filter *.json | Where-Object {
    $_.Name -ne "environment.local.json"
} | ForEach-Object {
    Get-Content -LiteralPath $_.FullName -Raw | ConvertFrom-Json | Out-Null
}
Write-Host "REPOSITORY_PORTABILITY_TEST PASS"
