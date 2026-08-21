# build.ps1 - agent package build script
#
# Why not cjpm: on a workspace path containing non-ASCII characters (e.g. this
# repo), cjpm fails with "Invalid utf8 byte sequence" because the cjc child
# process output is decoded with the GBK console codepage (see cjpm.toml).
# This script performs the equivalent cjc three-step build and produces the
# same layout as cjpm (build/cjo, build/bin).
#
# Package build order (dependencies first):
#   agent.internal -> agent.contract -> agent.adapter
#                 -> agent.memory / agent.failure -> agent.tool -> agent.planner
#   link order (dependents first): planner, tool, failure, memory, adapter, contract, internal
#
# NOTE: this file intentionally contains only ASCII characters. PowerShell 5.1
# parses .ps1 files without a BOM using the system ANSI codepage (GBK), and
# multi-byte UTF-8 comments can swallow following lines during parsing.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File .\build.ps1           # build + run self-check
#   powershell -ExecutionPolicy Bypass -File .\build.ps1 -SkipRun  # build only
#   powershell -ExecutionPolicy Bypass -File .\build.ps1 -Tests   # also build + run agent tests (agent/tests)

param(
    [switch]$SkipRun,
    [switch]$Tests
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

# 4) agent.memory (no agent dependencies)
Invoke-Cjc "-p $root\src\memory --output-type staticlib -o $root\build\cjo"

# 5) agent.failure (depends on agent.contract / agent.internal)
Invoke-Cjc "-p $root\src\failure --output-type staticlib -o $root\build\cjo --import-path $root\build\cjo"

# 6) agent.tool (depends on agent.adapter / agent.contract / agent.internal)
Invoke-Cjc "-p $root\src\tool --output-type staticlib -o $root\build\cjo --import-path $root\build\cjo"

# 7) agent.planner (depends on agent.tool / agent.failure / agent.memory / agent.contract / agent.internal)
Invoke-Cjc "-p $root\src\planner --output-type staticlib -o $root\build\cjo --import-path $root\build\cjo"

# 8) entry + link (static libs in dependency order: dependents first)
Invoke-Cjc "$root\src\main.cj --import-path $root\build\cjo -L $root\build\cjo -l agent.planner -l agent.tool -l agent.failure -l agent.memory -l agent.adapter -l agent.contract -l agent.internal -o $root\build\bin\agent.exe"

# 9) agent tests (package agent.test, executable; DEVICE_CONTRACT section 18 scenarios)
Invoke-Cjc "-p $root\tests --output-type exe -o $root\build\bin\agent_tests.exe --import-path $root\build\cjo -L $root\build\cjo -l agent.planner -l agent.tool -l agent.failure -l agent.memory -l agent.adapter -l agent.contract -l agent.internal"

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

if ($Tests) {
    Write-Host "==> run agent_tests.exe"
    & "$root\build\bin\agent_tests.exe"
    if ($LASTEXITCODE -ne 0) {
        throw "agent tests failed (exit $LASTEXITCODE)"
    }
    Write-Host "agent tests OK"
}
exit 0
