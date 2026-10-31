[CmdletBinding()]
param(
    [ValidateRange(1024, 65535)] [int]$Port = 8798,
    [ValidateSet('local_rules', 'maas', 'agentarts')] [string]$Understanding = 'local_rules',
    [switch]$VirtualHome
)
$ErrorActionPreference = 'Stop'
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$python = $null
$bundledPython = Join-Path ([Environment]::GetFolderPath('UserProfile')) '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
if (Test-Path -LiteralPath $bundledPython -PathType Leaf) { $python = $bundledPython }
foreach ($relative in @('.local/personalization-runtime/Scripts/python.exe', '.local/kws-venv/Scripts/python.exe')) {
    $candidate = Join-Path $root $relative
    if (-not $python -and (Test-Path -LiteralPath $candidate -PathType Leaf)) { $python = $candidate; break }
}
if (-not $python) {
    $command = Get-Command python -ErrorAction Stop
    $python = $command.Source
}
Push-Location $root
$promptedMaaSKey = $false
try {
    if ($Understanding -eq 'maas' -and -not $env:JBG_MAAS_API_KEY) {
        $secureMaaSKey = Read-Host 'Enter MaaS API key (hidden; process memory only)' -AsSecureString
        $env:JBG_MAAS_API_KEY = ConvertFrom-SecureString $secureMaaSKey -AsPlainText
        $promptedMaaSKey = $true
    }
    Write-Host ('Xingju AI - local preview. Understanding: {0}. No device commands.' -f $Understanding)
    if ($Understanding -ne 'local_rules') { Write-Host 'Current inputs and owned scene settings are processed by the configured cloud model.' }
    Write-Host ('Open http://127.0.0.1:{0}/ ; Ctrl+C stops this preview.' -f $Port)
    $homeArgs = @()
    if ($VirtualHome) { $homeArgs += '--virtual-home'; Write-Host 'Software-only virtual home. Independent household data and explicit action authorization.' }
    & $python -B (Join-Path $root 'tools/finals_semantic_bridge.py') --personalized --port $Port --understanding $Understanding @homeArgs
    exit $LASTEXITCODE
}
finally {
    if ($promptedMaaSKey) {
        Remove-Item Env:JBG_MAAS_API_KEY -ErrorAction SilentlyContinue
        Remove-Variable secureMaaSKey -ErrorAction SilentlyContinue
    }
    Pop-Location
}
