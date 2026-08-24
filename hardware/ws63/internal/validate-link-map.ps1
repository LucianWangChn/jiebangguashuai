param(
    [Parameter(Mandatory = $true)][string]$MapPath,
    [string[]]$RequiredPatterns = @(),
    [string[]]$ForbiddenPatterns = @(),
    [string]$ResultPath
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$resolved = Resolve-Path -LiteralPath $MapPath -ErrorAction SilentlyContinue
if (-not $resolved -or -not (Test-Path -LiteralPath $resolved.ProviderPath -PathType Leaf)) {
    Write-Host "LINK_MAP_INVALID: map not found: $MapPath" -ForegroundColor Red
    exit 51
}

$text = [IO.File]::ReadAllText($resolved.ProviderPath, [Text.Encoding]::UTF8)
$missing = @($RequiredPatterns | Where-Object { $text -notmatch [string]$_ })
$forbidden = @($ForbiddenPatterns | Where-Object { $text -match [string]$_ })
$result = [ordered]@{
    schema_version = "1.0"
    map_path = $resolved.ProviderPath
    required_patterns = @($RequiredPatterns)
    forbidden_patterns = @($ForbiddenPatterns)
    missing_required = $missing
    matched_forbidden = $forbidden
    valid = ($missing.Count -eq 0 -and $forbidden.Count -eq 0)
    checked_at = [DateTimeOffset]::Now.ToString("o")
}

if ($ResultPath) {
    $result | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $ResultPath -Encoding utf8
}
if (-not $result.valid) {
    Write-Host "LINK_MAP_INVALID missing=[$($missing -join ', ')] forbidden=[$($forbidden -join ', ')]" -ForegroundColor Red
    exit 51
}
Write-Host "LINK_MAP_OK" -ForegroundColor Green
exit 0
