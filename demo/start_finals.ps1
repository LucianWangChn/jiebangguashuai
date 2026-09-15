# start_finals.ps1 - safe PC-side finals starter. Keep ASCII for Windows PowerShell 5.1.
param(
    [switch]$SkipDoctor,
    [switch]$StartVoiceRelay,
    [switch]$UseConfiguredGateway
)
$ErrorActionPreference = "Stop"
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$stateDir = Join-Path $root ".local\demo"
$stateFile = Join-Path $stateDir "finals-pids.json"
$readyFile = Join-Path $stateDir "mock-gateway-ready.json"
$proxyCapture = Join-Path $stateDir "mock-proxy-capture.txt"
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null

function Test-Http([string]$Url) {
    try {
        $request = [System.Net.HttpWebRequest]::Create($Url)
        $request.Proxy = $null
        $request.Timeout = 800
        $response = $request.GetResponse(); $response.Close(); return $true
    } catch { return $false }
}
function Add-Started([System.Collections.ArrayList]$Items, [string]$Name, [System.Diagnostics.Process]$Process) {
    $null = $Items.Add([ordered]@{ name=$Name; pid=$Process.Id; started_at=(Get-Date).ToString("o") })
    Write-Host "[PASS] $Name - started pid=$($Process.Id)"
}
function Write-Wait([string]$Name, [string]$Detail) { Write-Host "[WAIT] $Name - $Detail" }

if (-not $SkipDoctor) {
    & (Join-Path $PSScriptRoot "doctor_finals.ps1")
    if ($LASTEXITCODE -ne 0) { throw "doctor_finals failed; startup aborted" }
}

$started = New-Object System.Collections.ArrayList

# Default finals mode is fully local: a localhost fixture stands in for Gateway.
# Nothing here touches IoTDA, serial ports, firmware, tablets, or real devices.
if (-not $UseConfiguredGateway) {
    Remove-Item -LiteralPath $readyFile -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $proxyCapture -Force -ErrorAction SilentlyContinue
    $fixture = Join-Path $root "agent\tests\fixture_gateway.py"
    $p = Start-Process -FilePath "python" -ArgumentList @($fixture, "--ready-file", $readyFile, "--proxy-capture-file", $proxyCapture) -WorkingDirectory $root -WindowStyle Hidden -PassThru
    Add-Started $started "Mock Gateway" $p
    $info = $null
    for ($i = 0; $i -lt 50; $i++) {
        if ($p.HasExited) { throw "mock Gateway exited before ready" }
        if (Test-Path -LiteralPath $readyFile -PathType Leaf) {
            try {
                $candidate = Get-Content -LiteralPath $readyFile -Raw | ConvertFrom-Json
                if ($candidate.gateway_port) { $info = $candidate; break }
            } catch {}
        }
        Start-Sleep -Milliseconds 100
    }
    if (-not $info) { throw "mock Gateway did not become ready" }
    $env:JBG_GATEWAY_BASE_URL = "http://127.0.0.1:$([int]$info.gateway_port)"
    $env:GATEWAY_API_TOKEN = "fixture-sentinel-token"
    Write-Host "[PASS] Gateway - localhost fixture $env:JBG_GATEWAY_BASE_URL (E1 software only)"
} elseif (-not $env:JBG_GATEWAY_BASE_URL -or -not $env:GATEWAY_API_TOKEN) {
    throw "-UseConfiguredGateway requires JBG_GATEWAY_BASE_URL and GATEWAY_API_TOKEN"
} else {
    Write-Host "[PASS] Gateway config - using caller-provided endpoint; script does not start it"
}

if (-not $env:JBG_AGENT_API_TOKEN) {
    $tokenFile = Join-Path $stateDir "finals-agent-token.txt"
    if (Test-Path -LiteralPath $tokenFile -PathType Leaf) {
        $env:JBG_AGENT_API_TOKEN = (Get-Content -LiteralPath $tokenFile -Raw).Trim()
    } else {
        $env:JBG_AGENT_API_TOKEN = ([Guid]::NewGuid().ToString("N") + [Guid]::NewGuid().ToString("N"))
        [IO.File]::WriteAllText($tokenFile, $env:JBG_AGENT_API_TOKEN, [Text.UTF8Encoding]::new($false))
    }
}

$agentExe = Join-Path $root "agent\build\bin\agent.exe"
$agentRun = Join-Path $root "agent\run.ps1"
if (-not (Test-Path -LiteralPath $agentExe -PathType Leaf)) {
    throw "Product Agent binary missing; run agent/build.ps1 -Tests first"
}
if (Test-Http "http://127.0.0.1:8790/health") {
    Write-Host "[PASS] Product Agent - already running"
} else {
    $p = Start-Process -FilePath "powershell" -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $agentRun, "--serve", "127.0.0.1", "8790"
    ) -WorkingDirectory $root -WindowStyle Minimized -PassThru
    Add-Started $started "Product Agent" $p
    for ($i = 0; $i -lt 30 -and -not (Test-Http "http://127.0.0.1:8790/health"); $i++) { Start-Sleep -Milliseconds 100 }
    if (-not (Test-Http "http://127.0.0.1:8790/health")) { throw "Product Agent did not become healthy" }
}

if (Test-Http "http://127.0.0.1:8795/health") {
    Write-Host "[PASS] Semantic bridge - already running"
} else {
    $bridge = Join-Path $root "tools\finals_semantic_bridge.py"
    $p = Start-Process -FilePath "python" -ArgumentList @($bridge, "--port", "8795") -WorkingDirectory $root -WindowStyle Minimized -PassThru
    Add-Started $started "Semantic bridge" $p
    for ($i = 0; $i -lt 40 -and -not (Test-Http "http://127.0.0.1:8795/health"); $i++) { Start-Sleep -Milliseconds 100 }
    if (-not (Test-Http "http://127.0.0.1:8795/health")) { Write-Wait "Semantic bridge" "process started but health is not ready; check DeepSeek/local config" }
}

$autonomy = Join-Path $root "demo\autonomy_supervisor.py"
& python $autonomy | Out-Null
if ($LASTEXITCODE -ne 0) { throw "AutonomySupervisor mock self-check failed" }
Write-Host "[PASS] AutonomySupervisor - Mock startup/suspend/resume self-check"
Write-Host "[PASS] PreferenceMemory - durable finals wrapper enabled"
Write-Host "[PASS] CodeArts PLAN_ONLY - use demo/codearts_plan_only.ps1; Enter remains manual"

if ($StartVoiceRelay) {
    if (-not $env:VOICE_RELAY_TOKEN) {
        Write-Wait "Voice relay" "VOICE_RELAY_TOKEN is missing"
    } else {
        $p = Start-Process -FilePath "python" -ArgumentList @("-m", "voice.relay", "--host", "0.0.0.0", "--port", "8796", "--allow-lan") -WorkingDirectory $root -WindowStyle Minimized -PassThru
        Add-Started $started "Voice relay" $p
    }
} else {
    Write-Wait "Voice relay" "use -StartVoiceRelay when the tablet/voice lane is ready"
}

$started | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $stateFile -Encoding UTF8
Write-Host "FINALS_START_DONE state=.local/demo/finals-pids.json"
exit 0
