[CmdletBinding()]
param(
    [switch]$NoTunnel
)

. (Join-Path $PSScriptRoot 'common.ps1')

$gatewayConfig = Join-Path $script:RepoRoot '.local\gateway\config.json'
$agentExe = Join-Path $script:AgentRoot 'build\bin\agent.exe'
if (-not (Test-Path -LiteralPath $gatewayConfig -PathType Leaf)) {
    throw 'Edge Hub requires .local/gateway/config.json; no template or credential was generated.'
}
if (-not (Test-Path -LiteralPath $agentExe -PathType Leaf)) {
    throw 'Product Agent binary is missing; run agent/build.ps1 -Tests first.'
}

$gatewayToken = Get-OrCreate-EdgeHubToken $script:GatewayTokenPath
$agentToken = Get-OrCreate-EdgeHubToken $script:AgentTokenPath
if ($gatewayToken -eq $agentToken) { throw 'Gateway and Product Agent tokens must remain distinct.' }

$oldGatewayToken = $env:GATEWAY_API_TOKEN
$oldAgentToken = $env:JBG_AGENT_API_TOKEN
$oldGatewayUrl = $env:JBG_GATEWAY_BASE_URL
$oldAgentHost = $env:JBG_AGENT_BIND_HOST
$oldAgentPort = $env:JBG_AGENT_PORT
try {
    $env:GATEWAY_API_TOKEN = $gatewayToken
    $env:JBG_AGENT_API_TOKEN = $agentToken
    $env:JBG_GATEWAY_BASE_URL = 'http://127.0.0.1:8787'
    $env:JBG_AGENT_BIND_HOST = '127.0.0.1'
    $env:JBG_AGENT_PORT = '8790'

    $gatewayRunner = Join-Path $script:GatewayRoot 'run.ps1'
    $gatewayStatus = (& $gatewayRunner -Action Status | Out-String | ConvertFrom-Json)
    if (-not $gatewayStatus.process_running) {
        & $gatewayRunner -Action Serve -ControlOwner agent -Background
        if ($LASTEXITCODE -ne 0) { throw "Gateway start failed with exit code $LASTEXITCODE." }
    } else {
        Write-Host 'Gateway is already running; keeping its existing process under current control.'
    }

    $agentProcess = Get-TrackedProcess $script:AgentPidPath
    if ($null -eq $agentProcess) {
        $host_ = (Get-Command pwsh -ErrorAction SilentlyContinue).Source
        if (-not $host_) { $host_ = (Get-Command powershell -ErrorAction SilentlyContinue).Source }
        if (-not $host_) { throw 'No PowerShell host (pwsh or powershell) is available to launch the Product Agent.' }
        Remove-Item -LiteralPath $script:AgentStdoutPath, $script:AgentStderrPath -Force -ErrorAction SilentlyContinue
        $agentProcess = Start-Process -FilePath $host_ -ArgumentList @('-NoProfile', '-File', (Join-Path $script:AgentRoot 'run.ps1'), '--serve') `
            -WorkingDirectory $script:AgentRoot -WindowStyle Hidden -RedirectStandardOutput $script:AgentStdoutPath `
            -RedirectStandardError $script:AgentStderrPath -PassThru
        Write-TrackedPid $script:AgentPidPath $agentProcess.Id
    }
    $deadline = [DateTimeOffset]::Now.AddSeconds(20)
    while ([DateTimeOffset]::Now -lt $deadline) {
        if (Test-HttpHealth 'http://127.0.0.1:8790/health') { break }
        Start-Sleep -Milliseconds 250
    }
    if (-not (Test-HttpHealth 'http://127.0.0.1:8790/health')) {
        throw 'Product Agent did not become healthy. Inspect .local/edge-hub/agent.stderr.log.'
    }

    if (-not $NoTunnel -and (Test-Path -LiteralPath $script:TunnelConfigPath -PathType Leaf)) {
        $cloudflaredService = Get-Service cloudflared -ErrorAction SilentlyContinue
        if ($cloudflaredService -and $cloudflaredService.Status -eq 'Running') {
            Write-Host 'cloudflared Windows service is already running; managed tunnel stays under service control.'
        } else {
            $cloudflared = Get-CloudflaredExecutable
            if ($null -eq $cloudflared) { throw 'cloudflared is required when a tunnel configuration is present.' }
            if ($null -eq (Get-TrackedProcess $script:TunnelPidPath)) {
                Remove-Item -LiteralPath $script:TunnelStdoutPath, $script:TunnelStderrPath -Force -ErrorAction SilentlyContinue
                $tunnelProcess = Start-Process -FilePath $cloudflared -ArgumentList @('tunnel', '--config', $script:TunnelConfigPath, 'run', 'jbg-agent-windows') `
                    -WorkingDirectory $script:EdgeHubRoot -WindowStyle Hidden -RedirectStandardOutput $script:TunnelStdoutPath `
                    -RedirectStandardError $script:TunnelStderrPath -PassThru
                Write-TrackedPid $script:TunnelPidPath $tunnelProcess.Id
            }
        }
    }
} finally {
    $env:GATEWAY_API_TOKEN = $oldGatewayToken
    $env:JBG_AGENT_API_TOKEN = $oldAgentToken
    $env:JBG_GATEWAY_BASE_URL = $oldGatewayUrl
    $env:JBG_AGENT_BIND_HOST = $oldAgentHost
    $env:JBG_AGENT_PORT = $oldAgentPort
}

& (Join-Path $PSScriptRoot 'status.ps1')
