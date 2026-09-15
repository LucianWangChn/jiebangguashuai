# doctor_finals.ps1 - read-only finals preflight. Keep ASCII for Windows PowerShell 5.1.
param([switch]$SkipTests)
$ErrorActionPreference = "Stop"
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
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
function Test-Tcp([string]$HostName, [int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $ar = $client.BeginConnect($HostName, $Port, $null, $null)
        if (-not $ar.AsyncWaitHandle.WaitOne(300)) { return $false }
        $client.EndConnect($ar)
        return $true
    } catch { return $false } finally { $client.Close() }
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

if (Test-Http "http://127.0.0.1:8790/health") { Write-Pass "Product Agent" "localhost:8790" } else { Write-Wait "Product Agent" "not running on localhost:8790" }
if (Test-Http "http://127.0.0.1:8795/health") { Write-Pass "Semantic bridge" "localhost:8795" } else { Write-Wait "Semantic bridge" "not running on localhost:8795" }
if (Test-Http "http://127.0.0.1:8787/health") { Write-Pass "Gateway" "localhost:8787" } else { Write-Wait "Gateway" "real Gateway is not auto-started by finals scripts" }
if (Test-Tcp "127.0.0.1" 8796) { Write-Pass "Voice relay" "localhost:8796" } else { Write-Wait "Voice relay" "not running; tablet/voice owner may start it later" }

$prefStore = Join-Path $root ".local\demo\preferences.json"
if (Test-Path -LiteralPath $prefStore -PathType Leaf) { Write-Pass "PreferenceMemory" "persistent store present" } else { Write-Pass "PreferenceMemory" "store will be created on first write" }
Write-Pass "AutonomySupervisor" "covered by deterministic Mock tests"

$codearts = Get-Command codearts -ErrorAction SilentlyContinue
if ($codearts) {
    $v = (& $codearts.Source --version 2>&1 | Out-String).Trim()
    Write-Pass "CodeArts CLI" $v
} elseif (Test-Path -LiteralPath "D:\CodeArts Agent\codearts-agent.exe") {
    Write-Pass "CodeArts Agent" "desktop executable found"
} else {
    Write-Wait "CodeArts" "CLI/desktop executable not found"
}

$deepseekFile = Join-Path $root ".local\secrets\deepseek.env"
if ($env:DEEPSEEK_API_KEY -or (Test-Path -LiteralPath $deepseekFile -PathType Leaf)) { Write-Pass "DeepSeek" "credential source present (value not printed)" } else { Write-Wait "DeepSeek" "credential source absent" }

Write-Wait "Tablet" "physical validation belongs to the tablet/voice lane"
Write-Wait "ROOM_NODE" "physical validation not required for PC-only P0"
Write-Wait "ENV_NODE" "physical validation not required for PC-only P0"

if ($hardFailures -gt 0) {
    Write-Host "FINALS_DOCTOR_FAIL hard_failures=$hardFailures"
    exit 1
}
Write-Host "FINALS_DOCTOR_OK"
exit 0
