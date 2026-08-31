Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$script:RepoRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$script:EdgeHubRoot = Join-Path $script:RepoRoot '.local\edge-hub'
$script:GatewayRoot = Join-Path $script:RepoRoot 'gateway'
$script:AgentRoot = Join-Path $script:RepoRoot 'agent'
$script:GatewayTokenPath = Join-Path $script:EdgeHubRoot 'gateway-api-token.txt'
$script:AgentTokenPath = Join-Path $script:EdgeHubRoot 'agent-api-token.txt'
$script:AgentPidPath = Join-Path $script:EdgeHubRoot 'agent.pid'
$script:TunnelPidPath = Join-Path $script:EdgeHubRoot 'cloudflared.pid'
$script:AgentStdoutPath = Join-Path $script:EdgeHubRoot 'agent.stdout.log'
$script:AgentStderrPath = Join-Path $script:EdgeHubRoot 'agent.stderr.log'
$script:TunnelStdoutPath = Join-Path $script:EdgeHubRoot 'cloudflared.stdout.log'
$script:TunnelStderrPath = Join-Path $script:EdgeHubRoot 'cloudflared.stderr.log'
$script:TunnelConfigPath = Join-Path $script:EdgeHubRoot 'cloudflared.yml'

function New-EdgeHubToken {
    $bytes = [byte[]]::new(32)
    [System.Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
    ([Convert]::ToBase64String($bytes)).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

function Get-OrCreate-EdgeHubToken([string]$Path) {
    [IO.Directory]::CreateDirectory($script:EdgeHubRoot) | Out-Null
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        [IO.File]::WriteAllText($Path, (New-EdgeHubToken), [Text.UTF8Encoding]::new($false))
    }
    $value = (Get-Content -LiteralPath $Path -Raw).Trim()
    if ($value.Length -lt 24) {
        throw "Local token is invalid: $Path"
    }
    return $value
}

function Get-TrackedProcess([string]$PidPath) {
    if (-not (Test-Path -LiteralPath $PidPath -PathType Leaf)) { return $null }
    $raw = (Get-Content -LiteralPath $PidPath -Raw -ErrorAction SilentlyContinue).Trim()
    $pidValue = 0
    if (-not [int]::TryParse($raw, [ref]$pidValue)) { return $null }
    Get-Process -Id $pidValue -ErrorAction SilentlyContinue
}

function Write-TrackedPid([string]$PidPath, [int]$PidValue) {
    [IO.Directory]::CreateDirectory($script:EdgeHubRoot) | Out-Null
    [IO.File]::WriteAllText($PidPath, [string]$PidValue, [Text.UTF8Encoding]::new($false))
}

function Remove-TrackedPid([string]$PidPath) {
    Remove-Item -LiteralPath $PidPath -Force -ErrorAction SilentlyContinue
}

function Test-HttpHealth([string]$Url) {
    try {
        $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3
        return $response.StatusCode -ge 200 -and $response.StatusCode -lt 300
    } catch {
        return $false
    }
}

function Get-CloudflaredExecutable {
    $command = Get-Command cloudflared -ErrorAction SilentlyContinue
    if ($null -ne $command) { return $command.Source }

    $installedPath = Join-Path ${env:ProgramFiles(x86)} 'cloudflared\cloudflared.exe'
    if (Test-Path -LiteralPath $installedPath -PathType Leaf) { return $installedPath }
    return $null
}
