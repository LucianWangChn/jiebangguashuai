# build.ps1 - agent package build script
#
# Why not cjpm: on a workspace path containing non-ASCII characters (e.g. this
# repo), cjpm fails with "Invalid utf8 byte sequence" because the cjc child
# process output is decoded with the GBK console codepage (see cjpm.toml).
# This script performs the equivalent cjc three-step build and produces the
# same layout as cjpm (build/cjo, build/bin).
#
# NOTE: this file intentionally contains only ASCII characters. PowerShell 5.1
# parses .ps1 files without a BOM using the system ANSI codepage (GBK), and
# multi-byte UTF-8 comments can swallow following lines during parsing.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File .\build.ps1           # build + run self-check
#   powershell -ExecutionPolicy Bypass -File .\build.ps1 -SkipRun  # build only

param(
    [switch]$SkipRun
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot

function Invoke-Cjc {
    param([string]$CjcArgs)
    Write-Host "==> cjc $CjcArgs"
    $argList = @($CjcArgs -split ' ' | Where-Object { $_ -ne '' })
    & cjc @argList
    if ($LASTEXITCODE -ne 0) {
        throw "cjc failed (exit $LASTEXITCODE): $CjcArgs"
    }
}

New-Item -ItemType Directory -Force -Path "$root\build\cjo" | Out-Null
New-Item -ItemType Directory -Force -Path "$root\build\bin" | Out-Null

# 1) agent.internal (no dependencies)
Invoke-Cjc "-p $root\src\internal --output-type staticlib -o $root\build\cjo"

# 2) agent.contract (depends on agent.internal)
Invoke-Cjc "-p $root\src\contract --output-type staticlib -o $root\build\cjo --import-path $root\build\cjo"

# 3) agent.adapter (depends on agent.contract / agent.internal)
Invoke-Cjc "-p $root\src\adapter --output-type staticlib -o $root\build\cjo --import-path $root\build\cjo"

# 4) entry + link (static libs in dependency order: dependents first)
Invoke-Cjc "$root\src\main.cj --import-path $root\build\cjo -L $root\build\cjo -l agent.adapter -l agent.contract -l agent.internal -o $root\build\bin\agent.exe"

if ($SkipRun) {
    Write-Host "build OK (skip run)"
    exit 0
}

Write-Host "==> run agent.exe"
& "$root\build\bin\agent.exe"
if ($LASTEXITCODE -ne 0) {
    throw "self-check failed (exit $LASTEXITCODE)"
}
Write-Host "self-check OK"
exit 0
