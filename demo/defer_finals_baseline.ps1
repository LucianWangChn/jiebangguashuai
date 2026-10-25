[CmdletBinding()]
param(
    [ValidateRange(30, 600)] [int]$WaitSeconds = 180
)

# Started by start_xingju_ai.ps1. It lets the laptop services boot before the
# StarFlash board is powered, then performs the same safe Agent-path baseline
# as start_finals_real.ps1 after both live snapshots become ONLINE.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$stateDir = Join-Path $root '.local\demo'
$secretsFile = Join-Path $stateDir 'finals-secrets.json'
$statusFile = Join-Path $stateDir 'deferred-baseline-status.json'

function Save-Status([string]$State, [string]$Detail) {
    [ordered]@{
        state = $State
        detail = $Detail
        updated_at = (Get-Date).ToString('o')
    } | ConvertTo-Json | Set-Content -LiteralPath $statusFile -Encoding UTF8
}

function Get-Snapshot([string]$DeviceId, [hashtable]$Headers) {
    $encoded = [uri]::EscapeDataString($DeviceId)
    return Invoke-RestMethod -Headers $Headers -Uri "http://127.0.0.1:8790/api/v1/snapshot?device_id=$encoded"
}

function Invoke-AgentAction([string]$Text, [hashtable]$Headers) {
    $requestId = 'deferred-baseline-' + [Guid]::NewGuid().ToString('N')
    $payload = @{
        request_id = $requestId
        device_id = 'room_node_01'
        principal = 'finals-starter'
        text = $Text
    } | ConvertTo-Json -Compress
    $task = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8790/api/v1/requests' `
        -Headers $Headers -ContentType 'application/json' -Body $payload
    if ($task.status -eq 'PENDING_AUTHORIZATION') {
        $approval = @{ request_id = $requestId; approved = $true; principal = 'finals-starter' } | ConvertTo-Json -Compress
        $task = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8790/api/v1/authorizations' `
            -Headers $Headers -ContentType 'application/json' -Body $approval
    }
    for ($i = 0; $i -lt 30 -and $task.status -in @('RUNNING', 'UNKNOWN', 'PENDING_AUTHORIZATION'); $i++) {
        Start-Sleep -Milliseconds 700
        $encoded = [uri]::EscapeDataString($requestId)
        $task = Invoke-RestMethod -Headers $Headers -Uri "http://127.0.0.1:8790/api/v1/tasks?request_id=$encoded"
    }
    if ($task.status -ne 'SUCCESS') {
        throw "Baseline action '$Text' ended as $($task.status): $($task.detail)"
    }
}

try {
    if (-not (Test-Path -LiteralPath $secretsFile -PathType Leaf)) {
        throw 'Finals secrets are missing; startup did not complete.'
    }
    $secrets = Get-Content -LiteralPath $secretsFile -Raw | ConvertFrom-Json
    $headers = @{ Authorization = 'Bearer ' + [string]$secrets.agent_token }
    Save-Status 'WAITING_FOR_DEVICES' 'Waiting for ROOM_NODE and ENV_NODE to report ONLINE.'
    $deadline = (Get-Date).AddSeconds($WaitSeconds)
    $online = $false
    while ((Get-Date) -lt $deadline) {
        try {
            $room = Get-Snapshot 'room_node_01' $headers
            $envNode = Get-Snapshot 'env_node_01' $headers
            if ($room.snapshot.gateway.availability -eq 'ONLINE' -and $envNode.snapshot.gateway.availability -eq 'ONLINE') {
                $online = $true
                break
            }
        } catch {
            # An unpowered board is expected at this point; do not make startup fail.
        }
        Start-Sleep -Seconds 2
    }
    if (-not $online) {
        Save-Status 'WAITING_TIMEOUT' 'Devices did not report ONLINE before the wait limit. Run this helper again after powering the board.'
        exit 0
    }
    Save-Status 'SETTING_BASELINE' 'Devices are online; setting REMOTE mode and light OFF through Product Agent.'
    Invoke-AgentAction '切换到 REMOTE 模式' $headers
    Invoke-AgentAction '关灯' $headers
    Save-Status 'READY' 'ROOM_NODE ONLINE / REMOTE / OFF; ENV_NODE ONLINE.'
} catch {
    Save-Status 'FAILED' $_.Exception.Message
    exit 1
}
