[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Goal,

    [ValidateSet("device-r1r2", "cloud-gateway")]
    [string]$Profile = "device-r1r2",

    [string]$TargetDevice = "room_node_01",

    [string]$TaskId = "",

    [string[]]$RequestedCapability = @(),

    [switch]$AllowR3Cloud,

    [string]$CredentialDir = "",

    [string[]]$ForbidPath = @(),

    [switch]$BindActiveTask,

    [switch]$ReplaceExamples,

    [switch]$KeepExamples,

    [switch]$PrepareOnly
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$scriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent (Split-Path -Parent $scriptRoot)
$prepareScript = Join-Path $repoRoot "engineering\scripts\prepare_codearts_r1r2.py"

$prepareArgs = @($prepareScript, "--goal", $Goal, "--target-device", $TargetDevice, "--profile", $Profile)
if ($AllowR3Cloud) { $prepareArgs += "--allow-r3-cloud" }
if (-not [string]::IsNullOrWhiteSpace($TaskId)) { $prepareArgs += @("--task-id", $TaskId) }
foreach ($capability in $RequestedCapability) {
    if (-not [string]::IsNullOrWhiteSpace($capability)) {
        $prepareArgs += @("--requested-capability", $capability)
    }
}
foreach ($path in $ForbidPath) {
    if (-not [string]::IsNullOrWhiteSpace($path)) {
        $prepareArgs += @("--forbid-path", $path)
    }
}
if ($BindActiveTask) { $prepareArgs += "--bind-active-task" }
$autoReplaceExamples = $BindActiveTask -and $Profile -eq "cloud-gateway" -and -not $KeepExamples
if ($ReplaceExamples -or $autoReplaceExamples) { $prepareArgs += "--replace-examples" }

Push-Location $repoRoot
try {
    $prepareOutput = & python @prepareArgs
    $prepareExit = $LASTEXITCODE
    $prepareOutput | ForEach-Object { Write-Host $_ }
    if ($prepareExit -ne 0) {
        exit $prepareExit
    }

    $commandsLine = ""
    foreach ($line in $prepareOutput) {
        if ($line -like "commands=*") {
            $commandsLine = $line
            break
        }
    }
    if ([string]::IsNullOrWhiteSpace($commandsLine)) {
        throw "prepare_codearts_r1r2.py did not print a commands=... line."
    }
    $commandsRel = $commandsLine.Substring("commands=".Length)
    $commandsPath = Join-Path $repoRoot $commandsRel

    if ($PrepareOnly) {
        Write-Host "CODEARTS_R1R2_PREPARE_ONLY commands=$commandsRel"
        exit 0
    }

    $oldCredentialDir = $env:HUAWEI_CREDENTIAL_DIR
    if (-not [string]::IsNullOrWhiteSpace($CredentialDir)) {
        $env:HUAWEI_CREDENTIAL_DIR = $CredentialDir
    }
    try {
        powershell -NoProfile -ExecutionPolicy Bypass -File $commandsPath
        exit $LASTEXITCODE
    }
    finally {
        if ($null -eq $oldCredentialDir) {
            Remove-Item Env:HUAWEI_CREDENTIAL_DIR -ErrorAction SilentlyContinue
        } else {
            $env:HUAWEI_CREDENTIAL_DIR = $oldCredentialDir
        }
    }
}
finally {
    Pop-Location
}
