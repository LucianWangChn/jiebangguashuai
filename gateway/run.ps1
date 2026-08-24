[CmdletBinding()]
param(
    [ValidateSet("Doctor", "PlanCloud", "ApplyCloud", "RegisterDevice", "Listen", "Verify", "Serve", "Status", "Stop")]
    [string]$Action = "Doctor",
    [string]$CredentialDir = $env:HUAWEI_CREDENTIAL_DIR,
    [string]$Config = "",
    [int]$Port = 8787,
    [int]$Duration = 0,
    [ValidateSet("presence_policy", "agent")]
    [string]$ControlOwner,
    [switch]$Background
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$gatewayRoot = $PSScriptRoot
$repoRoot = Split-Path $gatewayRoot -Parent
$localRoot = Join-Path $repoRoot ".local\gateway"
$pidPath = Join-Path $localRoot "gateway.pid"
$statusPath = Join-Path $localRoot "status.json"
$stopPath = Join-Path $localRoot "stop.request"
if ([string]::IsNullOrWhiteSpace($Config)) {
    $Config = Join-Path $localRoot "config.json"
}
$env:PYTHONPATH = $gatewayRoot

if (-not [string]::IsNullOrWhiteSpace($ControlOwner) -and $Action -ne "Serve") {
    throw "-ControlOwner is only valid with -Action Serve."
}

function Get-GatewayProcess {
    if (-not (Test-Path -LiteralPath $pidPath -PathType Leaf)) { return $null }
    $value = Get-Content -LiteralPath $pidPath -Raw -ErrorAction SilentlyContinue
    $pidValue = 0
    if (-not [int]::TryParse($value.Trim(), [ref]$pidValue)) { return $null }
    Get-Process -Id $pidValue -ErrorAction SilentlyContinue
}

function Write-GatewayStatus {
    $process = Get-GatewayProcess
    $runtime = if (Test-Path -LiteralPath $statusPath -PathType Leaf) {
        Get-Content -LiteralPath $statusPath -Raw | ConvertFrom-Json
    } else { $null }
    [ordered]@{
        process_running = ($null -ne $process)
        pid = if ($process) { $process.Id } else { $null }
        runtime = $runtime
        stdout = Join-Path $localRoot "gateway.stdout.log"
        stderr = Join-Path $localRoot "gateway.stderr.log"
    } | ConvertTo-Json -Depth 16
}

if ($Action -eq "Status") {
    Write-GatewayStatus
    exit 0
}

if ($Action -eq "Stop") {
    [IO.Directory]::CreateDirectory($localRoot) | Out-Null
    $process = Get-GatewayProcess
    if ($null -eq $process) {
        Write-Host "Gateway is not running."
        Write-GatewayStatus
        exit 0
    }
    [IO.File]::WriteAllText($stopPath, "stop", [Text.UTF8Encoding]::new($false))
    # Command execution can legitimately occupy the Gateway for the command
    # timeout plus shadow confirmation. Give API admission drain and AUTO
    # restoration a full safety window; never force-kill the process here.
    $deadline = [DateTimeOffset]::Now.AddSeconds(90)
    while (-not $process.HasExited -and [DateTimeOffset]::Now -lt $deadline) {
        Start-Sleep -Milliseconds 250
        $process.Refresh()
    }
    if (-not $process.HasExited) {
        throw "Gateway did not stop within 90 seconds. It was not killed; inspect $statusPath and gateway.stderr.log."
    }
    $status = if (Test-Path -LiteralPath $statusPath -PathType Leaf) {
        Get-Content -LiteralPath $statusPath -Raw | ConvertFrom-Json
    } else { $null }
    if ($null -eq $status -or $null -eq $status.restore_result -or
        $status.restore_result.status -ne "SUCCESS") {
        throw "Gateway stopped, but AUTO restoration is not confirmed in $statusPath."
    }
    Write-Host "Gateway stopped and AUTO restoration was confirmed."
    Write-GatewayStatus
    exit 0
}

$cliArgs = @("-m", "iot_gateway", "--config", $Config)
switch ($Action) {
    "Doctor" { $cliArgs += "doctor" }
    "PlanCloud" { $cliArgs += "sync-cloud" }
    "ApplyCloud" { $cliArgs += @("sync-cloud", "--apply") }
    "RegisterDevice" { $cliArgs += @("register-device", "--apply") }
    "Listen" { $cliArgs += @("listen", "--seconds", [string]$Duration) }
    "Verify" { $cliArgs += "verify" }
    "Serve" {
        $cliArgs += @("serve", "--port", [string]$Port, "--duration", [string]$Duration)
        if (-not [string]::IsNullOrWhiteSpace($ControlOwner)) {
            $cliArgs += @("--control-owner", $ControlOwner)
        }
    }
}

$python = (Get-Command python -ErrorAction Stop).Source
$program = $python
$arguments = $cliArgs
if (-not [string]::IsNullOrWhiteSpace($CredentialDir)) {
    $runner = Join-Path $repoRoot "tools\run_with_huawei_env.py"
    $arguments = @($runner, "--cred-dir", $CredentialDir, "--", $python) + $cliArgs
}

if ($Background) {
    if (Get-GatewayProcess) { throw "Gateway is already running. Use -Action Status or Stop." }
    [IO.Directory]::CreateDirectory($localRoot) | Out-Null
    Remove-Item -LiteralPath $stopPath -Force -ErrorAction SilentlyContinue
    $stdoutPath = Join-Path $localRoot "gateway.stdout.log"
    $stderrPath = Join-Path $localRoot "gateway.stderr.log"
    Remove-Item -LiteralPath $stdoutPath, $stderrPath -Force -ErrorAction SilentlyContinue
    $previousStartedAt = if (Test-Path -LiteralPath $statusPath -PathType Leaf) {
        (Get-Content -LiteralPath $statusPath -Raw | ConvertFrom-Json).started_at
    } else { "" }
    $process = Start-Process -FilePath $program -ArgumentList $arguments -WorkingDirectory $gatewayRoot `
        -WindowStyle Hidden -RedirectStandardOutput $stdoutPath -RedirectStandardError $stderrPath -PassThru
    [IO.File]::WriteAllText($pidPath, [string]$process.Id, [Text.UTF8Encoding]::new($false))
    $deadline = [DateTimeOffset]::Now.AddSeconds(30)
    while (-not $process.HasExited -and [DateTimeOffset]::Now -lt $deadline) {
        if (Test-Path -LiteralPath $statusPath -PathType Leaf) {
            $status = Get-Content -LiteralPath $statusPath -Raw | ConvertFrom-Json
            if ($status.started_at -and $status.started_at -ne $previousStartedAt -and
                $status.mqtt_connected) {
                Write-Host "Gateway ready in background, PID=$($process.Id), URL=http://127.0.0.1:$Port"
                Write-GatewayStatus
                exit 0
            }
        }
        Start-Sleep -Milliseconds 250
        $process.Refresh()
    }
    if ($process.HasExited) {
        $details = if (Test-Path -LiteralPath $stderrPath) {
            (Get-Content -LiteralPath $stderrPath -Tail 20) -join [Environment]::NewLine
        } else { "No stderr was captured." }
        throw "Gateway exited before becoming ready. $details"
    }
    [IO.File]::WriteAllText($stopPath, "stop", [Text.UTF8Encoding]::new($false))
    throw "Gateway did not become ready within 30 seconds; a safe stop was requested. Use -Action Status."
}

& $program @arguments
exit $LASTEXITCODE
