[CmdletBinding()]
param()

. (Join-Path $PSScriptRoot 'common.ps1')

$gatewayStatus = & (Join-Path $script:GatewayRoot 'run.ps1') -Action Status | Out-String
$agent = Get-TrackedProcess $script:AgentPidPath
$tunnel = Get-TrackedProcess $script:TunnelPidPath
[pscustomobject]@{
    gateway_status_available = -not [string]::IsNullOrWhiteSpace($gatewayStatus)
    product_agent_process = ($null -ne $agent)
    product_agent_health = Test-HttpHealth 'http://127.0.0.1:8790/health'
    cloudflared_process = ($null -ne $tunnel)
    public_agent_health = Test-HttpHealth 'https://agent.mmwavecare.cn/health'
} | ConvertTo-Json
