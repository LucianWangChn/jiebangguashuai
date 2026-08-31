[CmdletBinding()]
param()

. (Join-Path $PSScriptRoot 'common.ps1')

$agentExe = Join-Path $script:AgentRoot 'build\bin\agent.exe'
$gatewayConfig = Join-Path $script:RepoRoot '.local\gateway\config.json'
$cloudflared = Get-CloudflaredExecutable
$checks = @(
    [pscustomobject]@{ name = 'gateway_entry'; ok = Test-Path -LiteralPath (Join-Path $script:GatewayRoot 'run.ps1'); detail = 'gateway/run.ps1' },
    [pscustomobject]@{ name = 'gateway_config'; ok = Test-Path -LiteralPath $gatewayConfig; detail = '.local/gateway/config.json' },
    [pscustomobject]@{ name = 'agent_binary'; ok = Test-Path -LiteralPath $agentExe; detail = 'agent/build/bin/agent.exe' },
    [pscustomobject]@{ name = 'cloudflared'; ok = ($null -ne $cloudflared); detail = if ($cloudflared) { $cloudflared } else { 'not installed' } },
    [pscustomobject]@{ name = 'tunnel_config'; ok = Test-Path -LiteralPath $script:TunnelConfigPath; detail = '.local/edge-hub/cloudflared.yml' }
)
$checks | Format-Table -AutoSize
if ($checks | Where-Object { -not $_.ok } | Where-Object { $_.name -in @('gateway_entry', 'agent_binary') }) {
    throw 'EDGE_HUB_DOCTOR failed: build the missing local component before starting Edge Hub.'
}
Write-Host 'EDGE_HUB_DOCTOR PASS (optional runtime configuration is reported above).'
