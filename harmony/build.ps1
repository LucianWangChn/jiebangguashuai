# build.ps1 - build the Harmony Agent UI app with the local DevEco toolchain.
#
# This script runs OUTSIDE the DSH sandbox (DevEco hvigor/ohpm write caches to
# the user home directory, which the sandbox blocks). Open a normal PowerShell
# on this machine and run:
#
#   powershell -ExecutionPolicy Bypass -File .\harmony\build.ps1
#
# Requirements (auto-detected):
#   - DevEco Studio installed at D:\DevEco Studio (or set DEVECO_HOME)
#   - OpenHarmony SDK under $DEVECO_HOME\sdk\default\openharmony (API 24 here)
#
# Outputs: harmony\entry\build\default\outputs\default\entry-default-signed.hap
# (unsigned debug build unless you configure signing in build-profile.json5).

[CmdletBinding()]
param(
    [switch]$Clean
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot

$devecoHome = if ($env:DEVECO_HOME) { $env:DEVECO_HOME } else { "D:\DevEco Studio" }
$hvigorDir = Join-Path $devecoHome "tools\hvigor\bin"
$ohpmDir = Join-Path $devecoHome "tools\ohpm\bin"
$nodeDir = Join-Path $devecoHome "tools\node"

if (-not (Test-Path (Join-Path $hvigorDir "hvigorw.bat"))) {
    throw "hvigorw.bat not found under $hvigorDir; set DEVECO_HOME to your DevEco Studio root"
}
if (-not (Test-Path (Join-Path $nodeDir "node.exe"))) {
    throw "node.exe not found under $nodeDir"
}

$env:DEVECO_SDK_HOME = Join-Path $devecoHome "sdk"
$env:NODE_HOME = $nodeDir
if (Test-Path (Join-Path $devecoHome "jbr\bin\java.exe")) {
    $env:JAVA_HOME = Join-Path $devecoHome "jbr"
}
$env:PATH = "$nodeDir;$devecoHome\jbr\bin;$ohpmDir;$hvigorDir;$env:PATH"

Push-Location $root
try {
    Write-Host "==> ohpm install (project dependencies)"
    & (Join-Path $ohpmDir "ohpm.bat") install --all
    if ($LASTEXITCODE -ne 0) { throw "ohpm install failed (exit $LASTEXITCODE)" }

    if ($Clean) {
        Write-Host "==> clean build"
        & (Join-Path $hvigorDir "hvigorw.bat") clean --no-daemon
        if ($LASTEXITCODE -ne 0) { throw "hvigor clean failed (exit $LASTEXITCODE)" }
    }

    Write-Host "==> assembleHap (debug)"
    & (Join-Path $hvigorDir "hvigorw.bat") `
        --mode module `
        -p product=default `
        -p module=entry@default `
        -p buildMode=debug `
        assembleHap --no-daemon
    if ($LASTEXITCODE -ne 0) { throw "hvigor assembleHap failed (exit $LASTEXITCODE)" }

    $hap = Join-Path $root "entry\build\default\outputs\default\entry-default-signed.hap"
    if (-not (Test-Path $hap)) {
        $hap = Join-Path $root "entry\build\default\outputs\default\entry-default-unsigned.hap"
    }
    if (Test-Path $hap) {
        Write-Host "==> HAP ready: $hap"
    } else {
        Write-Host "==> build succeeded; locate the HAP under entry\build\default\outputs\default\"
    }
} finally {
    Pop-Location
}
