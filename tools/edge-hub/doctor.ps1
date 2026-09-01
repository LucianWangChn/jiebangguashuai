[CmdletBinding()]
param()

. (Join-Path $PSScriptRoot 'common.ps1')

$agentExe = Join-Path $script:AgentRoot 'build\bin\agent.exe'
$gatewayConfig = Join-Path $script:RepoRoot '.local\gateway\config.json'
$cloudflared = Get-CloudflaredExecutable
$service = Get-Service cloudflared -ErrorAction SilentlyContinue
$dnsOk = $false
$dnsDetail = 'resolution failed'
try {
    $dns = Resolve-DnsName agent.mmwavecare.cn -ErrorAction Stop
    $dnsOk = ($dns | Where-Object { $_.Type -in @('A', 'AAAA', 'CNAME') }).Count -gt 0
    $dnsDetail = (($dns | ForEach-Object { $_.Type }) | Select-Object -Unique) -join '/'
} catch { }
$publicOk = Test-HttpHealth 'https://agent.mmwavecare.cn/health'
$checks = @(
    [pscustomobject]@{ name = 'cloudflared_binary'; ok = ($null -ne $cloudflared); detail = if ($cloudflared) { $cloudflared } else { 'not installed' } },
    [pscustomobject]@{ name = 'cloudflared_service'; ok = ($null -ne $service); detail = if ($service) { "$($service.Status)/$($service.StartType)" } else { 'not installed' } },
    [pscustomobject]@{ name = 'cloudflared_service_running'; ok = ($service -and $service.Status -eq 'Running'); detail = if ($service) { $service.Status } else { 'n/a' } },
    [pscustomobject]@{ name = 'gateway_entry'; ok = Test-Path -LiteralPath (Join-Path $script:GatewayRoot 'run.ps1'); detail = 'gateway/run.ps1' },
    [pscustomobject]@{ name = 'gateway_config'; ok = Test-Path -LiteralPath $gatewayConfig; detail = '.local/gateway/config.json' },
    [pscustomobject]@{ name = 'agent_binary'; ok = Test-Path -LiteralPath $agentExe; detail = 'agent/build/bin/agent.exe' },
    [pscustomobject]@{ name = 'local_agent_health'; ok = Test-HttpHealth 'http://127.0.0.1:8790/health'; detail = '127.0.0.1:8790/health' },
    [pscustomobject]@{ name = 'public_dns'; ok = $dnsOk; detail = $dnsDetail },
    [pscustomobject]@{ name = 'public_https_health'; ok = $publicOk; detail = 'https://agent.mmwavecare.cn/health' }
)
$checks | Format-Table -AutoSize
if ($checks | Where-Object { -not $_.ok } | Where-Object { $_.name -in @('gateway_entry', 'agent_binary') }) {
    throw 'EDGE_HUB_DOCTOR failed: build the missing local component before starting Edge Hub.'
}
$failed = $checks | Where-Object { -not $_.ok } | ForEach-Object { $_.name }
if ($failed) {
    Write-Host "EDGE_HUB_DOCTOR DEGRADED: failing checks: $($failed -join ', ')"
} else {
    Write-Host 'EDGE_HUB_DOCTOR PASS.'
}
