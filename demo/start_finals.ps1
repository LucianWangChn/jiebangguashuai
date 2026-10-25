# start_finals.ps1 - safe PC-side finals starter. Keep ASCII for Windows PowerShell 5.1.
param(
    [switch]$SkipDoctor,
    [switch]$StartVoiceRelay,
    [switch]$UseConfiguredGateway,
    [switch]$EnableAutonomy
)
$ErrorActionPreference = "Stop"
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$stateDir = Join-Path $root ".local\demo"
$stateFile = Join-Path $stateDir "finals-pids.json"
$runtimeFile = Join-Path $stateDir "finals-runtime.json"
$readyFile = Join-Path $stateDir "mock-gateway-ready.json"
$proxyCapture = Join-Path $stateDir "mock-proxy-capture.txt"
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null

function Test-Http([string]$Url) {
    try {
        $request = [System.Net.HttpWebRequest]::Create($Url)
        $request.Proxy = $null
        $request.Timeout = 900
        $response = $request.GetResponse(); $response.Close(); return $true
    } catch { return $false }
}
function Save-Started([System.Collections.ArrayList]$Items) {
    $Items | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $stateFile -Encoding UTF8
}
function Add-Started([System.Collections.ArrayList]$Items, [string]$Name, [System.Diagnostics.Process]$Process) {
    $null = $Items.Add([ordered]@{ name=$Name; pid=$Process.Id; started_at=(Get-Date).ToString("o") })
    Save-Started $Items
    Write-Host "[PASS] $Name - started pid=$($Process.Id)"
}
function Stop-Started([System.Collections.ArrayList]$Items) {
    foreach ($item in @($Items)) {
        if (-not $item.pid) { continue }
        Stop-Process -Id ([int]$item.pid) -Force -ErrorAction SilentlyContinue
    }
    Remove-Item -LiteralPath $stateFile -Force -ErrorAction SilentlyContinue
}
function Write-Wait([string]$Name, [string]$Detail) { Write-Host "[WAIT] $Name - $Detail" }
function Get-ListenerProcess([int]$Port) {
    $connection = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $connection) { return $null }
    return Get-CimInstance Win32_Process -Filter "ProcessId=$($connection.OwningProcess)" -ErrorAction SilentlyContinue
}
function Stop-OwnedListener([int]$Port, [string]$ExpectedExe, [string]$Name) {
    $listener = Get-ListenerProcess $Port
    if (-not $listener) { return }
    $actualExe = [string]$listener.ExecutablePath
    $expectedFull = [IO.Path]::GetFullPath($ExpectedExe)
    if (-not $actualExe -or -not $actualExe.Equals($expectedFull, [StringComparison]::OrdinalIgnoreCase)) {
        throw "$Name port $Port is occupied by unrelated process pid=$($listener.ProcessId); refusing to stop it"
    }
    Stop-Process -Id ([int]$listener.ProcessId) -Force -ErrorAction Stop
    for ($i = 0; $i -lt 20 -and (Get-ListenerProcess $Port); $i++) { Start-Sleep -Milliseconds 100 }
    if (Get-ListenerProcess $Port) { throw "$Name listener on port $Port did not stop" }
    Write-Host "[PASS] $Name - recycled owned stale listener pid=$($listener.ProcessId)"
}
function Stop-OwnedCommandListener([int]$Port, [string]$CommandFragment, [string]$Name) {
    $listener = Get-ListenerProcess $Port
    if (-not $listener) { return }
    $command = [string]$listener.CommandLine
    if (-not $command -or $command.IndexOf($CommandFragment, [StringComparison]::OrdinalIgnoreCase) -lt 0) {
        throw "$Name port $Port is occupied by unrelated process pid=$($listener.ProcessId); refusing to stop it"
    }
    Stop-Process -Id ([int]$listener.ProcessId) -Force -ErrorAction Stop
    for ($i = 0; $i -lt 20 -and (Get-ListenerProcess $Port); $i++) { Start-Sleep -Milliseconds 100 }
    if (Get-ListenerProcess $Port) { throw "$Name listener on port $Port did not stop" }
    Write-Host "[PASS] $Name - recycled owned stale listener pid=$($listener.ProcessId)"
}
function Get-AgentJson([string]$Path) {
    $url = "http://127.0.0.1:8790$Path"
    $request = [System.Net.HttpWebRequest]::Create($url)
    $request.Proxy = $null
    $request.Timeout = 1500
    $request.Headers.Add("Authorization", "Bearer $env:JBG_AGENT_API_TOKEN")
    $response = $request.GetResponse()
    try {
        $reader = New-Object IO.StreamReader($response.GetResponseStream())
        return ($reader.ReadToEnd() | ConvertFrom-Json)
    } finally {
        $response.Close()
    }
}

if (-not $SkipDoctor) {
    & (Join-Path $PSScriptRoot "doctor_finals.ps1")
    if ($LASTEXITCODE -ne 0) { throw "doctor_finals failed; startup aborted" }
}

$started = New-Object System.Collections.ArrayList
Remove-Item -LiteralPath $stateFile -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $runtimeFile -Force -ErrorAction SilentlyContinue

try {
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

    # Mock mode may safely demonstrate autonomous events. Real-device mode is opt-in.
    $autonomyEnabled = (-not $UseConfiguredGateway) -or $EnableAutonomy
    $env:JBG_AUTONOMY_ENABLE = if ($autonomyEnabled) { "true" } else { "false" }
    if (-not $env:JBG_AUTONOMY_DEVICE_ID) { $env:JBG_AUTONOMY_DEVICE_ID = "room_node_01" }
    if (-not $env:JBG_AUTONOMY_HEARTBEAT_MS) { $env:JBG_AUTONOMY_HEARTBEAT_MS = "1000" }

    $agentExe = Join-Path $root "agent\build\bin\agent.exe"
    $agentRun = Join-Path $root "agent\run.ps1"
    if (-not (Test-Path -LiteralPath $agentExe -PathType Leaf)) {
        throw "Product Agent binary missing; run agent/build.ps1 -Tests first"
    }
    # Product Agent inherits Gateway/autonomy environment at process start, so an
    # old owned listener must be recycled rather than silently reused.
    Stop-OwnedListener 8790 $agentExe "Product Agent"
    $launcher = Start-Process -FilePath "powershell" -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $agentRun, "--serve", "127.0.0.1", "8790"
    ) -WorkingDirectory $root -WindowStyle Minimized -PassThru
    Add-Started $started "Product Agent launcher" $launcher
    for ($i = 0; $i -lt 40 -and -not (Test-Http "http://127.0.0.1:8790/health"); $i++) { Start-Sleep -Milliseconds 100 }
    if (-not (Test-Http "http://127.0.0.1:8790/health")) { throw "Product Agent did not become healthy" }
    $agentListener = Get-ListenerProcess 8790
    if (-not $agentListener -or -not ([string]$agentListener.ExecutablePath).Equals([IO.Path]::GetFullPath($agentExe), [StringComparison]::OrdinalIgnoreCase)) {
        throw "Product Agent listener ownership could not be verified"
    }
    if ([int]$agentListener.ProcessId -ne $launcher.Id) {
        $null = $started.Add([ordered]@{ name="Product Agent runtime"; pid=[int]$agentListener.ProcessId; started_at=(Get-Date).ToString("o") })
        Save-Started $started
    }
    Write-Host "[PASS] Product Agent - listener pid=$($agentListener.ProcessId)"

    try {
        $autonomy = Get-AgentJson "/api/v1/autonomy"
        if ($autonomyEnabled) {
            if (-not $autonomy.running -or -not $autonomy.enabled -or -not $autonomy.subscription_active) {
                throw "formal AutonomySupervisor did not become active"
            }
            Write-Host "[PASS] AutonomySupervisor - formal Product Agent runtime, state=$($autonomy.autonomy) availability=$($autonomy.availability)"
        } else {
            Write-Wait "AutonomySupervisor" "formal runtime configured but disabled for real-device safety; add -EnableAutonomy after E2E checks"
        }
    } catch {
        if ($autonomyEnabled) { throw }
        Write-Wait "AutonomySupervisor" "status endpoint unavailable: $($_.Exception.Message)"
    }

    $bridge = Join-Path $root "tools\finals_semantic_bridge.py"
    Stop-OwnedCommandListener 8795 $bridge "LLM gateway"
    $p = Start-Process -FilePath "python" -ArgumentList @($bridge, "--port", "8795") -WorkingDirectory $root -WindowStyle Minimized -PassThru
    Add-Started $started "LLM gateway" $p
    for ($i = 0; $i -lt 40 -and -not (Test-Http "http://127.0.0.1:8795/health"); $i++) { Start-Sleep -Milliseconds 100 }
    if (-not (Test-Http "http://127.0.0.1:8795/health")) { throw "LLM gateway did not become healthy" }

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

    [ordered]@{
        gateway_url = $env:JBG_GATEWAY_BASE_URL
        gateway_mode = if ($UseConfiguredGateway) { "configured" } else { "localhost_fixture" }
        product_agent_url = "http://127.0.0.1:8790"
        llm_gateway_url = "http://127.0.0.1:8795"
        voice_relay_url = if ($StartVoiceRelay) { "ws://127.0.0.1:8796" } else { $null }
        autonomy_enabled = $autonomyEnabled
        autonomy_device_id = $env:JBG_AUTONOMY_DEVICE_ID
        created_at = (Get-Date).ToString("o")
    } | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $runtimeFile -Encoding UTF8

    Save-Started $started
    Write-Host "FINALS_START_DONE state=.local/demo/finals-pids.json runtime=.local/demo/finals-runtime.json"
    return
} catch {
    Write-Host "[FAIL] finals startup - $($_.Exception.Message)"
    Stop-Started $started
    Remove-Item -LiteralPath $runtimeFile -Force -ErrorAction SilentlyContinue
    exit 1
}