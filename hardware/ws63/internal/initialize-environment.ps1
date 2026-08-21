param(
    [string]$WorkspaceRoot = (Split-Path (Split-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) -Parent) -Parent),
    [string]$OutputPath = (Join-Path (Split-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) -Parent) ".local\ws63\environment.json"),
    [switch]$Force
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ((Test-Path -LiteralPath $OutputPath) -and -not $Force) {
    throw "Environment config already exists: $OutputPath. Use -Force to replace it."
}

$root = (Resolve-Path -LiteralPath $WorkspaceRoot -ErrorAction Stop).ProviderPath
$config = [ordered]@{
    schema_version = "1.0"
    sdk_root = Join-Path $root "fbb_ws63\src"
    python = Join-Path $root "tools\python\python.exe"
    ccache = Join-Path $root "tools\cfbb\thirdparty\ccache\ccache.exe"
    cmake = Join-Path $root "tools\python\Lib\site-packages\cmake\data\bin\cmake.exe"
    ninja = Join-Path $root "tools\Windows\ninja\ninja.exe"
    tool_env = Join-Path $root "tools\Windows\cc_riscv32_win_env"
    burn_tool = Join-Path $root "tools\BurnToolCmd\BurnToolCmd.exe"
}

$parent = Split-Path $OutputPath -Parent
if ($parent) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
$config | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $OutputPath -Encoding utf8
Write-Host "[environment] Wrote local config: $OutputPath"
Write-Host "[environment] Run workflow.ps1 -Action Doctor before building or flashing."
