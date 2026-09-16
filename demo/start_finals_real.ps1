[CmdletBinding()]
param(
    [string]$GatewayCredentialDir = $env:JBG_GATEWAY_CREDENTIAL_DIR,
    [string]$SisCredentialCsv = $env:JBG_SIS_CREDENTIAL_CSV,
    [string]$SisProjectId = $env:PROJECT_ID,
    [string]$SisRegion = 'cn-north-4',
    [string]$HdcTarget = '',
    [switch]$SkipCodeArtsCheck,
    [switch]$SkipTtsWarmup,
    [switch]$SkipBaselineReset
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$stateDir = Join-Path $root '.local\demo'
$stateFile = Join-Path $stateDir 'finals-real-state.json'
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null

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

function Invoke-AgentRequest([string]$Text, [string]$AgentToken) {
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
    if ($task.status -ne 'SUCCESS') {
        Fail "Baseline Agent action failed: '$Text' status=$($task.status) detail=$($task.detail)"
    }
    return $task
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
if ([string]::IsNullOrWhiteSpace($SisCredentialCsv) -or -not (Test-Path -LiteralPath $SisCredentialCsv -PathType Leaf)) {
    Fail 'SIS credential CSV missing. Pass -SisCredentialCsv or set JBG_SIS_CREDENTIAL_CSV.'
}
if ([string]::IsNullOrWhiteSpace($SisProjectId)) {
    Fail 'SIS project id missing. Pass -SisProjectId or set PROJECT_ID.'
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
    Write-Pass 'CodeArts CLI' '26.8.8 / PLAN_ONLY launcher ready'
}

$gatewayToken = [Guid]::NewGuid().ToString('N') + [Guid]::NewGuid().ToString('N')
$agentToken = [Guid]::NewGuid().ToString('N') + [Guid]::NewGuid().ToString('N')
$relayToken = [Guid]::NewGuid().ToString('N') + [Guid]::NewGuid().ToString('N')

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
    $env:SIS_SDK_PATH = Join-Path $root '.local\sis-sdk'
    $env:SHERPA_ONNX_PATH = Join-Path $root '.local\sherpa'
    $env:VOICE_RELAY_TOKEN = $relayToken
    $env:VOICE_WAKE_MODE = 'required'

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

    Write-Step 'Voice relay' 'fixed finals flow; KWS required; wake acknowledgement before ASR'
    $relayProcess = Start-Process -FilePath $kwsPython -ArgumentList @(
        '-m','voice.finals_relay','--host','127.0.0.1','--port','8796'
    ) -WorkingDirectory $root -WindowStyle Minimized -PassThru
    Wait-Tcp 'Voice relay' 8796 20
}
finally {
    Remove-Item Env:HUAWEICLOUD_SIS_AK,Env:HUAWEICLOUD_SIS_SK,Env:HUAWEICLOUD_SIS_PROJECT_ID,Env:HUAWEICLOUD_SIS_REGION -ErrorAction SilentlyContinue
    Remove-Item Env:SIS_SDK_PATH,Env:SHERPA_ONNX_PATH,Env:VOICE_RELAY_TOKEN,Env:VOICE_WAKE_MODE -ErrorAction SilentlyContinue
}

if (-not $SkipBaselineReset) {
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

Test-FinalsStatusPhrase $agentToken

Write-Step 'OpenHarmony tablet tunnel'
$hdc = Resolve-Hdc
$target = Get-HdcTarget $hdc $HdcTarget
& $hdc -t $target shell 'echo warmup' | Out-Null
if ($LASTEXITCODE -ne 0) { Fail 'hdc warmup failed.' }
foreach ($port in @(8795, 8796)) {
    & $hdc -t $target rport "tcp:$port" "tcp:$port" | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[WARN] hdc rport tcp:$port returned non-zero; it may already exist." -ForegroundColor Yellow
    }
}
Write-Pass 'Tablet tunnels' "target=$target 8795/8796"

Write-Step 'Launch Xingju AI on tablet'
$aa = 'aa start -a EntryAbility -b com.xingshan.jiebangguashuai' +
    ' --ps jbg.productAgent.baseUrl http://127.0.0.1:8795' +
    ' --ps jbg.productAgent.apiToken ' + $agentToken +
    ' --ps jbg.productAgent.principal harmony-user' +
    ' --ps jbg.productAgent.lightingDeviceId room_node_01' +
    ' --ps jbg.productAgent.environmentDeviceId env_node_01' +
    ' --ps jbg.voice.relayUrl ws://127.0.0.1:8796' +
    ' --ps jbg.voice.relayToken ' + $relayToken +
    ' --ps jbg.voice.tunneledRelay true' +
    ' --ps jbg.voice.manualWakeEnabled false' +
    ' --ps jbg.voice.commandTimeoutSeconds 20'
& $hdc -t $target shell $aa
if ($LASTEXITCODE -ne 0) { Fail 'Failed to launch Xingju AI on the tablet.' }
Write-Pass 'Tablet app' 'deployment parameters injected; voice auto-arms on page load'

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
Write-Host '   电脑：打开可见 CodeArts CLI，自动执行 PLAN_ONLY'
Write-Host '==============================================='
Write-Host ("state: " + $stateFile)
exit 0
