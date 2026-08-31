[CmdletBinding()]
param()

. (Join-Path $PSScriptRoot 'common.ps1')

$tunnel = Get-TrackedProcess $script:TunnelPidPath
if ($tunnel) {
    Stop-Process -Id $tunnel.Id -ErrorAction Stop
    Remove-TrackedPid $script:TunnelPidPath
}

$agent = Get-TrackedProcess $script:AgentPidPath
if ($agent) {
    Stop-Process -Id $agent.Id -ErrorAction Stop
    Remove-TrackedPid $script:AgentPidPath
}

& (Join-Path $script:GatewayRoot 'run.ps1') -Action Stop
if ($LASTEXITCODE -ne 0) { throw "Gateway stop failed with exit code $LASTEXITCODE." }
& (Join-Path $PSScriptRoot 'status.ps1')
