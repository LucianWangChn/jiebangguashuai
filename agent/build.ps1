# build.ps1 - agent package build script
#
# Why not cjpm: on a workspace path containing non-ASCII characters (e.g. this
# repo), cjpm fails with "Invalid utf8 byte sequence" because the cjc child
# process output is decoded with the GBK console codepage (see cjpm.toml).
# This script performs the equivalent cjc three-step build and produces the
# same layout as cjpm (build/cjo, build/bin).
#
# Package build order (dependencies first):
#   agent.internal -> agent.contract -> agent.adapter -> agent.api
#                 -> agent.memory / agent.failure -> agent.tool -> agent.planner -> agent.runtime -> agent.service
#   link order (dependents first): service, runtime, planner, tool, failure, memory, api, adapter, contract, internal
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

function Resolve-StdxPath {
    $candidates = @()
    if ($env:CANGJIE_STDX_PATH) {
        $candidates += $env:CANGJIE_STDX_PATH
    }

    $localLibRoot = [IO.Path]::GetFullPath((Join-Path $root "..\..\tools\CangjieMagic\libs"))
    if (Test-Path -LiteralPath $localLibRoot) {
        $httpCjo = Get-ChildItem -LiteralPath $localLibRoot -Recurse -Filter "stdx.net.http.cjo" -File |
            Select-Object -First 1
        if ($httpCjo) {
            $candidates += $httpCjo.DirectoryName
        }
    }

    foreach ($candidate in $candidates) {
        if (-not $candidate) {
            continue
        }
        $resolved = [IO.Path]::GetFullPath($candidate)
        $cjo = Join-Path $resolved "stdx.net.http.cjo"
        $dll = Join-Path $resolved "libstdx.net.http.dll"
        if ((Test-Path -LiteralPath $cjo -PathType Leaf) -and
            (Test-Path -LiteralPath $dll -PathType Leaf)) {
            return $resolved
        }
    }

    throw "CANGJIE_STDX_PATH is missing or invalid; stdx.net.http.cjo and libstdx.net.http.dll are required"
}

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
$stdxPath = Resolve-StdxPath
Write-Host "==> stdx $stdxPath"
$stdxPackages = @(
    "stdx.net.http",
    "stdx.net.tls",
    "stdx.encoding.url",
    "stdx.encoding.base64",
    "stdx.logger",
    "stdx.log",
    "stdx.crypto.x509",
    "stdx.crypto.keys",
    "stdx.crypto.digest",
    "stdx.crypto.crypto",
    "stdx.crypto"
)
foreach ($package in $stdxPackages) {
    $packageCjo = Join-Path $stdxPath "$package.cjo"
    $packageDll = Join-Path $stdxPath "lib$package.dll"
    if (-not (Test-Path -LiteralPath $packageCjo -PathType Leaf) -or
        -not (Test-Path -LiteralPath $packageDll -PathType Leaf)) {
        throw "required stdx package is missing: $package"
    }
}
$stdxLinkArgs = ($stdxPackages | ForEach-Object { "-l $_" }) -join " "

# 1) agent.internal (no dependencies)
Invoke-Cjc "-p $root\src\internal --output-type staticlib -o $root\build\cjo"

# 2) agent.contract (depends on agent.internal)
Invoke-Cjc "-p $root\src\contract --output-type staticlib -o $root\build\cjo --import-path $root\build\cjo"

# 3) agent.adapter (depends on agent.contract / agent.internal)
Invoke-Cjc "-p $root\src\adapter --output-type staticlib -o $root\build\cjo --import-path $root\build\cjo --import-path $stdxPath"

# 3b) agent.api (depends on agent.adapter / agent.contract / agent.internal / stdx)
Invoke-Cjc "-p $root\src\api --output-type staticlib -o $root\build\cjo --import-path $root\build\cjo --import-path $stdxPath"

# 4) agent.memory (no agent dependencies)
Invoke-Cjc "-p $root\src\memory --output-type staticlib -o $root\build\cjo"

# 5) agent.failure (depends on agent.contract / agent.internal)
Invoke-Cjc "-p $root\src\failure --output-type staticlib -o $root\build\cjo --import-path $root\build\cjo"

# 6) agent.tool (depends on agent.adapter / agent.contract / agent.internal)
Invoke-Cjc "-p $root\src\tool --output-type staticlib -o $root\build\cjo --import-path $root\build\cjo --import-path $stdxPath"

# 7) agent.planner (depends on agent.tool / agent.failure / agent.memory / agent.contract / agent.internal)
Invoke-Cjc "-p $root\src\planner --output-type staticlib -o $root\build\cjo --import-path $root\build\cjo --import-path $stdxPath"

# 8) agent.runtime (reusable assembly used by CLI and Product Agent service)
Invoke-Cjc "-p $root\src\runtime --output-type staticlib -o $root\build\cjo --import-path $root\build\cjo --import-path $stdxPath"

# 9) agent.service (OpenHarmony-facing Product Agent application + HTTP server)
Invoke-Cjc "-p $root\src\service --output-type staticlib -o $root\build\cjo --import-path $root\build\cjo --import-path $stdxPath"

# 10) entry + link (static libs in dependency order: dependents first)
Invoke-Cjc "$root\src\main.cj --import-path $root\build\cjo --import-path $stdxPath -L $root\build\cjo -L $stdxPath -l agent.service -l agent.runtime -l agent.planner -l agent.tool -l agent.failure -l agent.memory -l agent.api -l agent.adapter -l agent.contract -l agent.internal $stdxLinkArgs -o $root\build\bin\agent.exe"

# 11) agent tests (package agent.test, executable; DEVICE_CONTRACT section 18 scenarios)
Invoke-Cjc "-p $root\tests --output-type exe -o $root\build\bin\agent_tests.exe --import-path $root\build\cjo --import-path $stdxPath -L $root\build\cjo -L $stdxPath -l agent.service -l agent.runtime -l agent.planner -l agent.tool -l agent.failure -l agent.memory -l agent.api -l agent.adapter -l agent.contract -l agent.internal $stdxLinkArgs"

if ($SkipRun) {
    Write-Host "build OK (skip run)"
    exit 0
}

Write-Host "==> run agent.exe"
$originalPath = $env:PATH
try {
    $env:PATH = "$stdxPath;$originalPath"
    & "$root\build\bin\agent.exe"
    if ($LASTEXITCODE -ne 0) {
        throw "self-check failed (exit $LASTEXITCODE)"
    }
    Write-Host "self-check OK"

    if ($Tests) {
        $fixtureProcess = $null
        $fixtureReadyFile = $null
        $fixtureProxyCaptureFile = $null
        $oldTestBaseUrl = $env:JBG_TEST_GATEWAY_BASE_URL
        $oldTestToken = $env:JBG_TEST_GATEWAY_TOKEN
        $oldGatewayBaseUrl = $env:JBG_GATEWAY_BASE_URL
        $oldGatewayToken = $env:GATEWAY_API_TOKEN
        $oldHttpProxy = $env:HTTP_PROXY
        $oldHttpsProxy = $env:HTTPS_PROXY
        $oldAllProxy = $env:ALL_PROXY
        $oldNoProxy = $env:NO_PROXY
        try {
            $python = Get-Command python -ErrorAction Stop
            $fixtureReadyFile = [IO.Path]::GetTempFileName()
            $fixtureProxyCaptureFile = [IO.Path]::GetTempFileName()
            $fixtureScript = Join-Path $root "tests\fixture_gateway.py"
            $fixtureProcess = Start-Process -FilePath $python.Source `
                -ArgumentList @(
                    $fixtureScript,
                    "--ready-file", $fixtureReadyFile,
                    "--proxy-capture-file", $fixtureProxyCaptureFile
                ) `
                -WindowStyle Hidden -PassThru

            $fixtureInfo = $null
            for ($attempt = 0; $attempt -lt 50; $attempt++) {
                if ($fixtureProcess.HasExited) {
                    throw "localhost test fixture exited before becoming ready"
                }
                $readyContent = Get-Content -LiteralPath $fixtureReadyFile -Raw -ErrorAction SilentlyContinue
                if ($readyContent) {
                    try {
                        $candidateInfo = $readyContent | ConvertFrom-Json
                        if ($candidateInfo.gateway_port -and $candidateInfo.proxy_port) {
                            $fixtureInfo = $candidateInfo
                            break
                        }
                    } catch {}
                }
                Start-Sleep -Milliseconds 100
            }
            if (-not $fixtureInfo) {
                throw "localhost test fixture did not become ready"
            }

            $fixturePort = [int]$fixtureInfo.gateway_port
            $fixtureProxyPort = [int]$fixtureInfo.proxy_port
            $fixtureProxyUrl = "http://127.0.0.1:$fixtureProxyPort"
            $env:HTTP_PROXY = $fixtureProxyUrl
            $env:HTTPS_PROXY = $fixtureProxyUrl
            $env:ALL_PROXY = $fixtureProxyUrl
            $env:NO_PROXY = $null
            $env:JBG_TEST_GATEWAY_BASE_URL = "http://127.0.0.1:$fixturePort"
            $env:JBG_TEST_GATEWAY_TOKEN = "fixture-sentinel-token"

            $requestIdA = (& "$root\build\bin\agent.exe" "--diagnostic-request-id" | Out-String).Trim()
            $requestIdExitA = $LASTEXITCODE
            $requestIdB = (& "$root\build\bin\agent.exe" "--diagnostic-request-id" | Out-String).Trim()
            $requestIdExitB = $LASTEXITCODE
            if ($requestIdExitA -ne 0 -or $requestIdExitB -ne 0 -or
                -not $requestIdA -or -not $requestIdB -or $requestIdA -eq $requestIdB) {
                throw "cross-process request_id uniqueness check failed"
            }
            Write-Host "cross-process request_id guard OK"

            Write-Host "==> run agent_tests.exe (localhost stdx fixture $fixturePort)"
            & "$root\build\bin\agent_tests.exe"
            if ($LASTEXITCODE -ne 0) {
                throw "agent tests failed (exit $LASTEXITCODE)"
            }
            $proxyCapture = Get-Content -LiteralPath $fixtureProxyCaptureFile -Raw -ErrorAction SilentlyContinue
            if ($proxyCapture) {
                throw "localhost test traffic reached the configured proxy"
            }
            Write-Host "agent tests OK"

            $env:JBG_GATEWAY_BASE_URL = "http://127.0.0.1:$fixturePort"
            $env:GATEWAY_API_TOKEN = "fixture-sentinel-token"
            Write-Host "==> run Planner-to-HTTP command against localhost fixture"
            $commandOutput = (& "$root\build\bin\agent.exe" "--real-command" "open-light" "room_node_01" | Out-String)
            $commandExit = $LASTEXITCODE
            Write-Host $commandOutput.TrimEnd()
            if ($commandExit -ne 0 -or
                $commandOutput -notmatch "FINAL_OUTCOME=Completed" -or
                $commandOutput -notmatch '"control_mode":"REMOTE"' -or
                $commandOutput -notmatch '"power":"ON"') {
                throw "Planner-to-HTTP localhost fixture command failed"
            }
            $proxyCapture = Get-Content -LiteralPath $fixtureProxyCaptureFile -Raw -ErrorAction SilentlyContinue
            if ($proxyCapture) {
                throw "Planner-to-HTTP localhost traffic reached the configured proxy"
            }
            Write-Host "Planner-to-HTTP fixture command OK"

            $testControl = New-Object System.Net.WebClient
            try {
                $testControl.Proxy = $null
                $statsBefore = $testControl.DownloadString(
                    "http://127.0.0.1:$fixturePort/__test/stats") | ConvertFrom-Json
                $null = $testControl.DownloadString(
                    "http://127.0.0.1:$fixturePort/__test/health-mode/presence_policy")
                Write-Host "==> reject Planner command when Gateway control owner is not agent"
                $ownerOutput = (& "$root\build\bin\agent.exe" `
                    "--real-command" "close-light" "room_node_01" | Out-String)
                $ownerExit = $LASTEXITCODE
                Write-Host $ownerOutput.TrimEnd()
                $statsAfter = $testControl.DownloadString(
                    "http://127.0.0.1:$fixturePort/__test/stats") | ConvertFrom-Json
                if ($ownerExit -ne 2 -or
                    $ownerOutput -notmatch "control_owner=agent" -or
                    [int]$statsAfter.command_post_count -ne [int]$statsBefore.command_post_count) {
                    throw "Planner command ownership admission guard failed"
                }
                Write-Host "Planner command ownership admission guard OK"
            } finally {
                try {
                    $null = $testControl.DownloadString(
                        "http://127.0.0.1:$fixturePort/__test/health-mode/agent")
                } catch {}
                $testControl.Dispose()
            }

            $testControl = New-Object System.Net.WebClient
            try {
                $testControl.Proxy = $null
                $null = $testControl.DownloadString("http://127.0.0.1:$fixturePort/__test/fail-state-after/3")
            } finally {
                $testControl.Dispose()
            }
            Write-Host "==> run Planner command with final readback failure"
            $uncertainOutput = (& "$root\build\bin\agent.exe" "--real-command" "close-light" "room_node_01" | Out-String)
            $uncertainExit = $LASTEXITCODE
            Write-Host $uncertainOutput.TrimEnd()
            if ($uncertainExit -ne 2 -or
                $uncertainOutput -notmatch "FINAL_OUTCOME=Completed" -or
                $uncertainOutput -notmatch "FINAL_STATE=UNKNOWN" -or
                $uncertainOutput -notmatch "FINAL_WARNING=planner outcome preserved") {
                throw "Planner final-readback uncertainty mapping failed"
            }
            Write-Host "Planner final-readback uncertainty guard OK"

            $proxyCapture = Get-Content -LiteralPath $fixtureProxyCaptureFile -Raw -ErrorAction SilentlyContinue
            if ($proxyCapture) {
                throw "Planner uncertainty test traffic reached the configured proxy"
            }
            Write-Host "localhost proxy bypass guard OK"
        } finally {
            $env:JBG_TEST_GATEWAY_BASE_URL = $oldTestBaseUrl
            $env:JBG_TEST_GATEWAY_TOKEN = $oldTestToken
            $env:JBG_GATEWAY_BASE_URL = $oldGatewayBaseUrl
            $env:GATEWAY_API_TOKEN = $oldGatewayToken
            $env:HTTP_PROXY = $oldHttpProxy
            $env:HTTPS_PROXY = $oldHttpsProxy
            $env:ALL_PROXY = $oldAllProxy
            $env:NO_PROXY = $oldNoProxy
            if ($fixtureProcess -and -not $fixtureProcess.HasExited) {
                Stop-Process -Id $fixtureProcess.Id -Force -ErrorAction SilentlyContinue
            }
            if ($fixtureReadyFile -and (Test-Path -LiteralPath $fixtureReadyFile)) {
                Remove-Item -LiteralPath $fixtureReadyFile -Force
            }
            if ($fixtureProxyCaptureFile -and (Test-Path -LiteralPath $fixtureProxyCaptureFile)) {
                Remove-Item -LiteralPath $fixtureProxyCaptureFile -Force
            }
        }

        Write-Host "==> run Product Agent localhost HTTP black-box tests"
        $python = Get-Command python -ErrorAction Stop
        & $python.Source "$root\tests\test_product_agent_http.py" `
            "--agent-exe" "$root\build\bin\agent.exe" `
            "--stdx-path" $stdxPath
        if ($LASTEXITCODE -ne 0) {
            throw "Product Agent localhost HTTP black-box tests failed (exit $LASTEXITCODE)"
        }
        Write-Host "Product Agent localhost HTTP black-box tests OK"
    }
} finally {
    $env:PATH = $originalPath
}
exit 0
