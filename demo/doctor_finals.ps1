# doctor_finals.ps1 - read-only finals preflight. Keep ASCII for Windows PowerShell 5.1.
param([switch]$SkipTests)
$ErrorActionPreference = "Stop"
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$stateDir = Join-Path $root ".local\demo"
$runtimeFile = Join-Path $stateDir "finals-runtime.json"
$hardFailures = 0

function Write-Pass([string]$Name, [string]$Detail = "") {
    if ($Detail) { Write-Host "[PASS] $Name - $Detail" } else { Write-Host "[PASS] $Name" }
}
function Write-Wait([string]$Name, [string]$Detail = "") {
    if ($Detail) { Write-Host "[WAIT] $Name - $Detail" } else { Write-Host "[WAIT] $Name" }
}
function Write-Fail([string]$Name, [string]$Detail = "") {
    $script:hardFailures++
    if ($Detail) { Write-Host "[FAIL] $Name - $Detail" } else { Write-Host "[FAIL] $Name" }
}
function Test-Http([string]$Url) {
    try {
        $request = [System.Net.HttpWebRequest]::Create($Url)
        $request.Proxy = $null
        $request.Timeout = 800
        $response = $request.GetResponse()
        $code = [int]$response.StatusCode
        $response.Close()
        return ($code -ge 200 -and $code -lt 500)
    } catch { return $false }
}
function Test-HttpBearer([string]$Url, [string]$Token) {
    try {
        $request = [System.Net.HttpWebRequest]::Create($Url)
        $request.Proxy = $null
        $request.Timeout = 800
        $request.Headers.Add("Authorization", "Bearer $Token")
        $response = $request.GetResponse()
        $code = [int]$response.StatusCode
        $response.Close()
        return ($code -ge 200 -and $code -lt 500)
    } catch { return $false }
}
function Test-Tcp([string]$HostName, [int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $ar = $client.BeginConnect($HostName, $Port, $null, $null)
        if (-not $ar.AsyncWaitHandle.WaitOne(300)) { return $false }
        $client.EndConnect($ar)
        return $true
    } catch { return $false } finally { $client.Close() }
}
function Resolve-AgentToken() {
    if ($env:JBG_AGENT_API_TOKEN) { return $env:JBG_AGENT_API_TOKEN }
    $tokenFile = Join-Path $stateDir "finals-agent-token.txt"
    if (Test-Path -LiteralPath $tokenFile -PathType Leaf) {
        return (Get-Content -LiteralPath $tokenFile -Raw).Trim()
    }
    return ""
}
function Get-AgentAutonomy([string]$Token) {
    $request = [System.Net.HttpWebRequest]::Create("http://127.0.0.1:8790/api/v1/autonomy")
    $request.Proxy = $null
    $request.Timeout = 1000
    $request.Headers.Add("Authorization", "Bearer $Token")
    $response = $request.GetResponse()
    try {
        $reader = New-Object IO.StreamReader($response.GetResponseStream())
        return ($reader.ReadToEnd() | ConvertFrom-Json)
    } finally { $response.Close() }
}

$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) {
    Write-Fail "Python" "python not found"
} else {
    $version = (& $python.Source --version 2>&1 | Out-String).Trim()
    Write-Pass "Python" $version
}

if (-not $SkipTests -and $python) {
    Push-Location $root
    try {
        & $python.Source -m unittest discover -s demo/tests -v
        if ($LASTEXITCODE -eq 0) { Write-Pass "Demo regression" } else { Write-Fail "Demo regression" "unit tests failed" }
    } finally { Pop-Location }
} else {
    Write-Wait "Demo regression" "skipped"
}

$agentExe = Join-Path $root "agent\build\bin\agent.exe"
if (Test-Path -LiteralPath $agentExe -PathType Leaf) { Write-Pass "Product Agent binary" } else { Write-Wait "Product Agent binary" "build with agent/build.ps1 -Tests" }

$agentRunning = Test-Http "http://127.0.0.1:8790/health"
if ($agentRunning) { Write-Pass "Product Agent" "localhost:8790" } else { Write-Wait "Product Agent" "not running on localhost:8790" }
if (Test-Http "http://127.0.0.1:8795/health") { Write-Pass "LLM gateway" "localhost:8795 (compat name: Semantic bridge)" } else { Write-Wait "LLM gateway" "not running on localhost:8795" }

$runtime = $null
if (Test-Path -LiteralPath $runtimeFile -PathType Leaf) {
    try { $runtime = Get-Content -LiteralPath $runtimeFile -Raw | ConvertFrom-Json } catch {}
}
if ($runtime -and $runtime.gateway_url) {
    $gatewayToken = if ($runtime.gateway_mode -eq "localhost_fixture") { "fixture-sentinel-token" } else { $env:GATEWAY_API_TOKEN }
    $gatewayHealthy = if ($gatewayToken) {
        Test-HttpBearer ($runtime.gateway_url.TrimEnd('/') + "/health") $gatewayToken
    } else {
        Test-Http ($runtime.gateway_url.TrimEnd('/') + "/health")
    }
    if ($gatewayHealthy) { Write-Pass "Gateway" $runtime.gateway_url } else { Write-Wait "Gateway" "runtime endpoint not healthy or needs a token: $($runtime.gateway_url)" }
} elseif (Test-Http "http://127.0.0.1:8787/health") {
    Write-Pass "Gateway" "localhost:8787"
} else {
    Write-Wait "Gateway" "no active runtime endpoint; real Gateway is never auto-started by doctor"
}

if (Test-Tcp "127.0.0.1" 8796) { Write-Pass "Voice relay" "localhost:8796" } else { Write-Wait "Voice relay" "not running; tablet/voice lane still needs final integration" }

$prefStore = Join-Path $root ".local\demo\preferences.json"
if (Test-Path -LiteralPath $prefStore -PathType Leaf) { Write-Pass "PreferenceMemory" "persistent store present" } else { Write-Pass "PreferenceMemory" "store will be created on first write" }

if ($agentRunning) {
    $token = Resolve-AgentToken
    if ($token) {
        try {
            $a = Get-AgentAutonomy $token
            $detail = "running=$($a.running) enabled=$($a.enabled) state=$($a.autonomy) availability=$($a.availability) subscribed=$($a.subscription_active)"
            if ($a.running) { Write-Pass "AutonomySupervisor" $detail } else { Write-Wait "AutonomySupervisor" $detail }
        } catch {
            Write-Wait "AutonomySupervisor" "Product Agent is running but formal status query failed"
        }
    } else {
        Write-Wait "AutonomySupervisor" "Product Agent running but Agent API token source is unavailable"
    }
} elseif (Test-Path -LiteralPath $agentExe -PathType Leaf) {
    Write-Pass "AutonomySupervisor" "formal Cangjie runtime is built; start Product Agent to inspect live state"
} else {
    Write-Wait "AutonomySupervisor" "formal runtime requires Product Agent build"
}

$codearts = Get-Command codearts -ErrorAction SilentlyContinue
if ($codearts) {
    $v = (& $codearts.Source --version 2>&1 | Out-String).Trim()
    Write-Pass "CodeArts CLI" $v
} elseif (-not [string]::IsNullOrWhiteSpace($env:CODEARTS_AGENT_EXE) -and
          (Test-Path -LiteralPath $env:CODEARTS_AGENT_EXE -PathType Leaf)) {
    Write-Pass "CodeArts Agent" "desktop executable found"
} else {
    Write-Wait "CodeArts" "CLI not found; set CODEARTS_AGENT_EXE to check a desktop executable"
}

$deepseekFile = Join-Path $root ".local\secrets\deepseek.env"
if ($env:DEEPSEEK_API_KEY -or (Test-Path -LiteralPath $deepseekFile -PathType Leaf)) { Write-Pass "LLM" "DeepSeek credential source present (value not printed)" } else { Write-Wait "LLM" "DeepSeek credential source absent" }

Write-Wait "Tablet" "finalText -> conversation/Agent -> speech playback still needs physical integration"
Write-Wait "ROOM_NODE" "physical validation not required for PC-only P0"
Write-Wait "ENV_NODE" "physical validation not required for PC-only P0"

if ($hardFailures -gt 0) {
    Write-Host "FINALS_DOCTOR_FAIL hard_failures=$hardFailures"
    exit 1
}
Write-Host "FINALS_DOCTOR_OK"
exit 0
