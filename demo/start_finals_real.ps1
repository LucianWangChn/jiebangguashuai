[CmdletBinding()]
param(
    [string]$GatewayCredentialDir = $env:JBG_GATEWAY_CREDENTIAL_DIR,
    [string]$SisCredentialCsv = $env:JBG_SIS_CREDENTIAL_CSV,
    [string]$SisProjectId = $env:PROJECT_ID,
    [string]$SisRegion = 'cn-north-4',
    [ValidateRange(200, 2000)] [int]$SisVadTailMs = 1200,
    [string]$HdcTarget = '',
    [switch]$UseHdc,
    [switch]$InstallHap,
    [switch]$SkipCodeArtsCheck,
    [switch]$SkipTtsWarmup,
    [switch]$SkipBaselineReset
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
# This script is also launched by the double-clickable file in ``demo``.
# Python's ``-m voice...`` resolves the package from the working directory,
# not from this script's path, so always pin the process to the repository.
Set-Location -LiteralPath $root
$stateDir = Join-Path $root '.local\demo'
$stateFile = Join-Path $stateDir 'finals-real-state.json'
$secretsFile = Join-Path $stateDir 'finals-secrets.json'
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null

function Get-LocalLanIp() {
    $addrs = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' })
    $wlan = $addrs | Where-Object { $_.InterfaceAlias -like '*WLAN*' -or $_.IPAddress -like '192.168.43.*' } | Select-Object -First 1
    if ($null -ne $wlan) { return $wlan.IPAddress }
    if ($addrs.Count -gt 0) { return $addrs[0].IPAddress }
    return '127.0.0.1'
}

function Write-Pass([string]$Name, [string]$Detail = '') {
    if ($Detail) { Write-Host "[PASS] $Name - $Detail" -ForegroundColor Green }
    else { Write-Host "[PASS] $Name" -ForegroundColor Green }
}
function Write-Step([string]$Name, [string]$Detail = '') {
    if ($Detail) { Write-Host "[....] $Name - $Detail" -ForegroundColor Cyan }
    else { Write-Host "[....] $Name" -ForegroundColor Cyan }
}
function Fail([string]$Message) { throw $Message }

function Test-Tcp([string]$HostName, [int]$Port) {
    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        $ar = $client.BeginConnect($HostName, $Port, $null, $null)
        if (-not $ar.AsyncWaitHandle.WaitOne(500)) { return $false }
        $client.EndConnect($ar)
        return $true
    } catch { return $false } finally { $client.Dispose() }
}

function Wait-Tcp([string]$Name, [int]$Port, [int]$Seconds = 20) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-Tcp '127.0.0.1' $Port) { Write-Pass $Name "127.0.0.1:$Port"; return }
        Start-Sleep -Milliseconds 250
    }
    Fail "$Name did not become ready on port $Port"
}

function Resolve-Python([string[]]$Candidates) {
    foreach ($candidate in $Candidates) {
        if ([string]::IsNullOrWhiteSpace($candidate)) { continue }
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { return [IO.Path]::GetFullPath($candidate) }
    }
    $command = Get-Command python -ErrorAction SilentlyContinue
    if ($null -ne $command) { return $command.Source }
    Fail 'Python runtime was not found.'
}

function Resolve-Hdc() {
    $command = Get-Command hdc -ErrorAction SilentlyContinue
    if ($null -ne $command) { return $command.Source }
    $candidate = Join-Path $env:LOCALAPPDATA 'OpenHarmony\Sdk\23\toolchains\hdc.exe'
    if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
    $sdkRoot = Join-Path $env:LOCALAPPDATA 'OpenHarmony\Sdk'
    if (Test-Path -LiteralPath $sdkRoot -PathType Container) {
        $found = Get-ChildItem -LiteralPath $sdkRoot -Filter hdc.exe -File -Recurse -ErrorAction SilentlyContinue |
            Sort-Object FullName -Descending | Select-Object -First 1
        if ($null -ne $found) { return $found.FullName }
    }
    Fail 'hdc.exe was not found. Put hdc on PATH or install the OpenHarmony SDK.'
}

function Get-HdcTarget([string]$Hdc, [string]$Requested) {
    if (-not [string]::IsNullOrWhiteSpace($Requested)) { return $Requested }
    $lines = @(& $Hdc list targets 2>&1 | ForEach-Object { $_.ToString().Trim() } |
        Where-Object { $_ -and $_ -ne '[Empty]' })
    if ($lines.Count -ne 1) {
        Fail "Expected exactly one hdc target, observed $($lines.Count). Pass -HdcTarget explicitly if needed."
    }
    return $lines[0]
}

function Invoke-AgentRequest([string]$Text, [string]$AgentToken, [int]$Retries = 2) {
    for ($attempt = 1; $attempt -le $Retries; $attempt++) {
        $rid = 'finals-reset-' + [Guid]::NewGuid().ToString('N')
        $headers = @{ Authorization = 'Bearer ' + $AgentToken }
        $body = @{
            request_id = $rid
            device_id = 'room_node_01'
            principal = 'finals-starter'
            text = $Text
        } | ConvertTo-Json -Compress
        $task = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8790/api/v1/requests' `
            -Headers $headers -ContentType 'application/json' -Body $body
        if ($task.status -eq 'PENDING_AUTHORIZATION') {
            $auth = @{
                request_id = $rid
                approved = $true
                principal = 'finals-starter'
            } | ConvertTo-Json -Compress
            $task = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8790/api/v1/authorizations' `
                -Headers $headers -ContentType 'application/json' -Body $auth
        }
        for ($i = 0; $i -lt 30 -and $task.status -in @('RUNNING','UNKNOWN','PENDING_AUTHORIZATION'); $i++) {
            Start-Sleep -Milliseconds 700
            $encoded = [uri]::EscapeDataString($rid)
            $task = Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8790/api/v1/tasks?request_id=$encoded" -Headers $headers
        }
        if ($task.status -eq 'SUCCESS') {
            return $task
        }
        if ($attempt -lt $Retries) {
            Write-Host "[WARN] Action '$Text' returned $($task.status); waiting 2s for device report and retrying..." -ForegroundColor Yellow
            Start-Sleep -Seconds 2
        }
    }
    Fail "Baseline Agent action failed: '$Text' status=$($task.status) detail=$($task.detail)"
}

function Get-AgentSnapshot([string]$DeviceId, [string]$AgentToken) {
    $headers = @{ Authorization = 'Bearer ' + $AgentToken }
    $encoded = [uri]::EscapeDataString($DeviceId)
    return Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8790/api/v1/snapshot?device_id=$encoded" -Headers $headers
}

function Test-FinalsStatusPhrase([string]$AgentToken) {
    $rid = 'finals-preflight-' + [Guid]::NewGuid().ToString('N')
    $headers = @{ Authorization = 'Bearer ' + $AgentToken }
    $body = @{
        request_id = $rid
        device_id = 'room_node_01'
        principal = 'finals-starter'
        text = '现在屋里什么状态'
    } | ConvertTo-Json -Compress
    $task = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8795/api/v1/requests' `
        -Headers $headers -ContentType 'application/json' -Body $body
    if ($task.status -ne 'SUCCESS' -or [string]::IsNullOrWhiteSpace([string]$task.detail)) {
        Fail 'Finals live-room status phrase preflight failed.'
    }
    Write-Pass 'Live room summary' ([string]$task.detail)
}

Write-Host ''
Write-Host '=== Xingju AI / REAL FINALS START ===' -ForegroundColor Cyan
Write-Host ("repo: " + $root)

if ($PSVersionTable.PSVersion.Major -lt 7) {
    Fail 'Run start_finals_real.ps1 with PowerShell 7 (pwsh), not Windows PowerShell 5.1.'
}
foreach ($port in @(8787, 8790, 8795, 8796)) {
    if (Test-Tcp '127.0.0.1' $port) {
        Fail "Port $port is already in use. Run demo/stop_finals_real.ps1 or stop the old stack first."
    }
}

if ([string]::IsNullOrWhiteSpace($GatewayCredentialDir)) {
    $candidates = @(
        $env:JBG_GATEWAY_CREDENTIAL_DIR,
        $env:HUAWEI_CREDENTIAL_DIR
    )
    foreach ($cand in $candidates) {
        if (-not [string]::IsNullOrWhiteSpace($cand) -and (Test-Path -LiteralPath $cand -PathType Container)) {
            $GatewayCredentialDir = $cand
            break
        }
    }
}
if ([string]::IsNullOrWhiteSpace($GatewayCredentialDir)) {
    Fail 'Gateway credential directory missing. Pass -GatewayCredentialDir or set JBG_GATEWAY_CREDENTIAL_DIR.'
}
$GatewayCredentialDir = [IO.Path]::GetFullPath($GatewayCredentialDir)
if (-not (Test-Path -LiteralPath $GatewayCredentialDir -PathType Container)) {
    Fail "Gateway credential directory not found: $GatewayCredentialDir"
}
if (-not (Test-Path -LiteralPath (Join-Path $root '.local\gateway\config.json') -PathType Leaf)) {
    Fail 'Missing .local\gateway\config.json. Prepare the real IoTDA device mapping first.'
}
if (-not (Test-Path -LiteralPath (Join-Path $root '.local\secrets\deepseek.env') -PathType Leaf)) {
    Fail 'Missing .local\secrets\deepseek.env for the finals semantic bridge.'
}

if ([string]::IsNullOrWhiteSpace($SisCredentialCsv)) {
    $csvCandidates = @(
        $env:JBG_SIS_CREDENTIAL_CSV,
        (Join-Path $GatewayCredentialDir '主账号key（绝密）.csv'),
        (Join-Path $GatewayCredentialDir '用户key.csv')
    )
    foreach ($cand in $csvCandidates) {
        if (-not [string]::IsNullOrWhiteSpace($cand) -and (Test-Path -LiteralPath $cand -PathType Leaf)) {
            $SisCredentialCsv = $cand
            break
        }
    }
}
if ([string]::IsNullOrWhiteSpace($SisCredentialCsv) -or -not (Test-Path -LiteralPath $SisCredentialCsv -PathType Leaf)) {
    Fail 'SIS credential CSV missing. Pass -SisCredentialCsv or set JBG_SIS_CREDENTIAL_CSV.'
}

if ([string]::IsNullOrWhiteSpace($SisProjectId)) {
    $SisProjectId = if ($env:PROJECT_ID) { $env:PROJECT_ID } elseif ($env:PROJECT_ID_CN_NORTH_4) { $env:PROJECT_ID_CN_NORTH_4 } else { '' }
}
if ([string]::IsNullOrWhiteSpace($SisProjectId)) {
    Fail 'SIS project ID missing. Pass -SisProjectId or set PROJECT_ID / PROJECT_ID_CN_NORTH_4.'
}

$appPython = Resolve-Python @(
    (Join-Path $root '.local\venv\Scripts\python.exe'),
    (Join-Path $root '.local\venv\bin\python.exe')
)
$kwsPython = Resolve-Python @(
    (Join-Path $root '.local\kws-venv\Scripts\python.exe'),
    (Join-Path $root '.local\kws-venv\bin\python.exe')
)
$agentExe = Join-Path $root 'agent\build\bin\agent.exe'
if (-not (Test-Path -LiteralPath $agentExe -PathType Leaf)) {
    Fail 'Product Agent binary missing. Run agent/build.ps1 -Tests first.'
}
Write-Pass 'Runtime assets' 'Agent + Python environments found'

if (-not $SkipCodeArtsCheck) {
    Write-Step 'CodeArts CLI preflight'
    & pwsh -NoProfile -File (Join-Path $root 'demo\codearts_plan_cli.ps1') -ValidateOnly -WorkDir $root
    if ($LASTEXITCODE -ne 0) { Fail 'CodeArts CLI preflight failed.' }
    Write-Pass 'CodeArts CLI' 'released 26.x / interactive PLAN_ONLY TUI launcher ready'
}

$lanIp = Get-LocalLanIp
$gatewayToken = ''
$agentToken = ''
$relayToken = ''
if (Test-Path -LiteralPath $secretsFile -PathType Leaf) {
    try {
        $sec = Get-Content -LiteralPath $secretsFile -Raw | ConvertFrom-Json
        $gatewayToken = [string]$sec.gateway_token
        $agentToken = [string]$sec.agent_token
        $relayToken = [string]$sec.relay_token
    } catch {}
}
if ([string]::IsNullOrWhiteSpace($gatewayToken) -or [string]::IsNullOrWhiteSpace($agentToken) -or [string]::IsNullOrWhiteSpace($relayToken) -or $relayToken.Length -lt 24) {
    $gatewayToken = [Guid]::NewGuid().ToString('N') + [Guid]::NewGuid().ToString('N')
    $agentToken = 'finals-agent-' + [Guid]::NewGuid().ToString('N')
    $relayToken = 'finals-relay-' + [Guid]::NewGuid().ToString('N')
    [ordered]@{
        gateway_token = $gatewayToken
        agent_token = $agentToken
        relay_token = $relayToken
        created_at = (Get-Date).ToString('o')
    } | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $secretsFile -Encoding UTF8
    Write-Pass 'Durable tokens' "generated and saved to $secretsFile"
} else {
    Write-Pass 'Durable tokens' "reused from $secretsFile"
}

Write-Step 'Gateway' 'starting real IoTDA gateway with control_owner=agent'
$env:GATEWAY_API_TOKEN = $gatewayToken
& pwsh -NoProfile -File (Join-Path $root 'gateway\run.ps1') -Action Serve -ControlOwner agent `
    -CredentialDir $GatewayCredentialDir -Background
if ($LASTEXITCODE -ne 0) { Fail 'Gateway failed to start.' }
Wait-Tcp 'Gateway' 8787 30

Write-Step 'Product Agent'
$env:JBG_GATEWAY_BASE_URL = 'http://127.0.0.1:8787'
$env:JBG_AGENT_API_TOKEN = $agentToken
$agentProcess = Start-Process -FilePath 'powershell.exe' -ArgumentList @(
    '-NoProfile','-ExecutionPolicy','Bypass','-File',(Join-Path $root 'agent\run.ps1'),'--serve','127.0.0.1','8790'
) -WorkingDirectory $root -WindowStyle Minimized -PassThru
Wait-Tcp 'Product Agent' 8790 20

Write-Step 'Finals semantic bridge'
$oldNoProxy = $env:NO_PROXY
$env:NO_PROXY = '*'
$bridgeProcess = Start-Process -FilePath $appPython -ArgumentList @(
    (Join-Path $root 'tools\finals_semantic_bridge.py'),
    '--port','8795','--agent-base','http://127.0.0.1:8790','--agent-token',$agentToken
) -WorkingDirectory $root -WindowStyle Minimized -PassThru
Wait-Tcp 'Finals semantic bridge' 8795 20

$record = Import-Csv -LiteralPath $SisCredentialCsv |
    Where-Object { $_.'Access Key Id' -and $_.'Secret Access Key' } |
    Select-Object -First 1
if ($null -eq $record) { Fail 'No AK/SK row found in the SIS credential CSV.' }
try {
    $env:HUAWEICLOUD_SIS_AK = $record.'Access Key Id'
    $env:HUAWEICLOUD_SIS_SK = $record.'Secret Access Key'
    $env:HUAWEICLOUD_SIS_PROJECT_ID = $SisProjectId
    $env:HUAWEICLOUD_SIS_REGION = $SisRegion
    $env:SIS_VAD_TAIL_MS = $SisVadTailMs.ToString()
    $env:SIS_SDK_PATH = Join-Path $root '.local\sis-sdk'
    $env:SHERPA_ONNX_PATH = Join-Path $root '.local\sherpa'
    $env:VOICE_RELAY_TOKEN = $relayToken

    Write-Step 'Huawei SIS' 'opening a real short ASR session'
    & $kwsPython -m voice.doctor --cloud
    if ($LASTEXITCODE -ne 0) { Fail 'Huawei SIS live preflight failed.' }
    Write-Pass 'Huawei SIS' 'ASR cloud session verified'

    if (-not $SkipTtsWarmup) {
        Write-Step 'TTS warmup' '我在 / 已开灯 / 回家回复 / 正在启动码道'
        & $kwsPython -m voice.prefetch_finals_tts
        if ($LASTEXITCODE -ne 0) { Fail 'Finals TTS prefetch failed.' }
        Write-Pass 'TTS cache' 'fixed replies ready'
    }

    Write-Step 'Voice relay' 'fixed finals flow; native KWS on tablet; LAN relay ASR & TTS'
    $relayProcess = Start-Process -FilePath $kwsPython -ArgumentList @(
        '-m','voice.finals_relay','--host','0.0.0.0','--port','8796','--allow-lan'
    ) -WorkingDirectory $root -WindowStyle Minimized -PassThru
    Wait-Tcp 'Voice relay' 8796 20
}
finally {
    Remove-Item Env:HUAWEICLOUD_SIS_AK,Env:HUAWEICLOUD_SIS_SK,Env:HUAWEICLOUD_SIS_PROJECT_ID,Env:HUAWEICLOUD_SIS_REGION -ErrorAction SilentlyContinue
    Remove-Item Env:SIS_SDK_PATH,Env:SHERPA_ONNX_PATH,Env:VOICE_RELAY_TOKEN,Env:VOICE_WAKE_MODE,Env:SIS_VAD_TAIL_MS -ErrorAction SilentlyContinue
}

if (-not $SkipBaselineReset) {
    Write-Step 'Demo baseline' 'waiting for live devices ONLINE'
    for ($i = 0; $i -lt 15; $i++) {
        try {
            $r = Get-AgentSnapshot 'room_node_01' $agentToken
            $e = Get-AgentSnapshot 'env_node_01' $agentToken
            if ($r.snapshot.gateway.availability -eq 'ONLINE' -and $e.snapshot.gateway.availability -eq 'ONLINE') {
                break
            }
        } catch {}
        Start-Sleep -Seconds 1
    }
    Write-Step 'Demo baseline' 'REMOTE + light OFF through the real Product Agent path'
    Invoke-AgentRequest '切换到 REMOTE 模式' $agentToken | Out-Null
    Invoke-AgentRequest '关灯' $agentToken | Out-Null
    $room = Get-AgentSnapshot 'room_node_01' $agentToken
    $envNode = Get-AgentSnapshot 'env_node_01' $agentToken
    if ($room.snapshot.gateway.availability -ne 'ONLINE') { Fail 'ROOM_NODE is not ONLINE.' }
    if ($envNode.snapshot.gateway.availability -ne 'ONLINE') { Fail 'ENV_NODE is not ONLINE.' }
    if ($room.snapshot.device.control_mode -ne 'REMOTE') { Fail 'ROOM_NODE baseline is not REMOTE.' }
    if ($room.snapshot.device.actuators.light.reported.power -ne 'OFF') { Fail 'ROOM_NODE baseline light is not OFF.' }
    Write-Pass 'Demo baseline' 'ROOM_NODE ONLINE / REMOTE / OFF; ENV_NODE ONLINE'
}

if (-not $SkipBaselineReset) {
    Test-FinalsStatusPhrase $agentToken
} else {
    Write-Host '[INFO] Hardware-dependent room-summary preflight skipped; deferred baseline worker will run it after devices report ONLINE.' -ForegroundColor Yellow
}

$target = $null
if ($UseHdc -or $InstallHap -or -not [string]::IsNullOrWhiteSpace($HdcTarget)) {
    try {
        $hdc = Resolve-Hdc
        $target = Get-HdcTarget $hdc $HdcTarget
        & $hdc -t $target shell 'echo warmup' | Out-Null
        Write-Pass 'Tablet HDC connection' "target=$target"

        if ($InstallHap) {
            Write-Step 'Install HAP to tablet'
            $hap = Get-ChildItem -LiteralPath (Join-Path $root 'harmony\entry\build') -Recurse -File -Filter '*.hap' |
                Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1
            if ($null -ne $hap) {
                & $hdc -t $target install -r $hap.FullName
                Write-Pass 'HAP installation' $hap.Name
            }
        }

        Write-Step 'Inject initial deployment to tablet via HDC'
        & $hdc -t $target shell 'aa force-stop com.xingshan.jiebangguashuai' | Out-Null
        Start-Sleep -Milliseconds 500
        $aa = 'aa start -a EntryAbility -b com.xingshan.jiebangguashuai' +
            " --ps jbg.productAgent.baseUrl http://${lanIp}:8795" +
            ' --ps jbg.productAgent.apiToken ' + $agentToken +
            ' --ps jbg.productAgent.principal harmony-user' +
            ' --ps jbg.productAgent.lightingDeviceId room_node_01' +
            ' --ps jbg.productAgent.environmentDeviceId env_node_01' +
            " --ps jbg.voice.relayUrl ws://${lanIp}:8796" +
            ' --ps jbg.voice.relayToken ' + $relayToken +
            ' --ps jbg.voice.commandTimeoutSeconds 20'
        & $hdc -t $target shell $aa
        Write-Pass 'Tablet app' "launched via HDC with LAN IP: $lanIp"
    } catch {
        Write-Host "[WARN] HDC optional operation skipped: $($_.Exception.Message)" -ForegroundColor Yellow
    }
} else {
    Write-Pass 'LAN Direct' "Tablet connects directly to $lanIp (HDC bypassed, tablet loads private preferences)"
}

$state = [ordered]@{
    started_at = (Get-Date).ToString('o')
    branch = 'finals/integration'
    hdc_target = $target
    agent_pid = $agentProcess.Id
    bridge_pid = $bridgeProcess.Id
    relay_pid = $relayProcess.Id
    ports = [ordered]@{ gateway = 8787; agent = 8790; bridge = 8795; relay = 8796 }
    baseline = if ($SkipBaselineReset) { 'SKIPPED' } else { 'ROOM_NODE ONLINE REMOTE OFF; ENV_NODE ONLINE' }
}
$state | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $stateFile -Encoding UTF8

if ($null -eq $oldNoProxy) { Remove-Item Env:NO_PROXY -ErrorAction SilentlyContinue } else { $env:NO_PROXY = $oldNoProxy }
Remove-Item Env:GATEWAY_API_TOKEN,Env:JBG_GATEWAY_BASE_URL,Env:JBG_AGENT_API_TOKEN -ErrorAction SilentlyContinue

Write-Host ''
Write-Host '================ FINALS READY ================' -ForegroundColor Green
Write-Host '等待平板语音卡显示：等「小星」'
Write-Host ''
Write-Host '① 小星小星'
Write-Host '   小星：我在'
Write-Host '   你：现在屋里什么状态'
Write-Host '   小星：实时 ROOM_NODE + ENV_NODE 状态'
Write-Host '   （状态回答结束后，重新唤醒再发出控制指令）'
Write-Host '①b 小星小星'
Write-Host '   小星：我在'
Write-Host '   你：把灯打开'
Write-Host '   小星：已开灯'
Write-Host ''
Write-Host '② 小星小星'
Write-Host '   小星：我在'
Write-Host '   你：我马上回家'
Write-Host '   小星：按持久化习惯执行已注册能力，并说明其余已载入目标'
Write-Host ''
Write-Host '③ 小星小星'
Write-Host '   小星：我在'
Write-Host '   你：小星，我有一个新的空气质量传感器，帮我接进系统。'
Write-Host '   小星：正在启动码道'
Write-Host '   电脑：打开 CodeArts 交互式 TUI，展示 PLAN_ONLY 规划轨迹'
Write-Host '==============================================='
Write-Host ("state: " + $stateFile)
exit 0
