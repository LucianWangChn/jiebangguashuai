param(
    [ValidateSet("Init", "Doctor", "Prepare", "Build", "Preflight", "Flash", "BuildFlash", "Watch")]
    [string]$Action = "Doctor",
    [string]$Environment = (Join-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) ".local\ws63\environment.json"),
    [string]$DeviceConfig = (Join-Path $PSScriptRoot "config\device.json"),
    [string]$WorkspaceRoot,
    [string]$Port,
    [switch]$NoPopup
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$repoRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$internal = Join-Path $PSScriptRoot "internal"
$initializer = Join-Path $internal "initialize-environment.ps1"
$doctor = Join-Path $internal "test-environment.ps1"
$overlay = Join-Path $internal "install-overlay.ps1"
$builder = Join-Path $internal "build.ps1"
$flasher = Join-Path $internal "flash.ps1"
$watcher = Join-Path $internal "watch.ps1"

if ($Action -eq "Init") {
    $initParams = @{ OutputPath = $Environment; Force = $true }
    if ($WorkspaceRoot) { $initParams.WorkspaceRoot = $WorkspaceRoot }
    & $initializer @initParams
    exit 0
}
if ($Action -eq "Watch") {
    & $watcher
    exit 0
}

& $doctor -Environment $Environment
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
if ($Action -eq "Doctor") { exit 0 }

$envConfig = Get-Content -LiteralPath $Environment -Raw | ConvertFrom-Json
$device = Get-Content -LiteralPath $DeviceConfig -Raw | ConvertFrom-Json
$sdkRoot = [string]$envConfig.sdk_root
$firmware = Join-Path $sdkRoot ([string]$device.firmware.relative_to_sdk)
$flashParams = @{
    DeviceConfig = $DeviceConfig
    Firmware = $firmware
    BurnTool = [string]$envConfig.burn_tool
}
if ($Port) { $flashParams.Port = $Port }
if ($NoPopup) { $flashParams.NoPopup = $true }

if ($Action -in @("Prepare", "Build", "BuildFlash")) {
    & $overlay -SdkRoot $sdkRoot -SelectProfile
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    if ($Action -eq "Prepare") { exit 0 }
}

if ($Action -in @("Build", "BuildFlash")) {
    $buildParams = @{
        SdkRoot = $sdkRoot
        Python = [string]$envConfig.python
        Ccache = [string]$envConfig.ccache
        Cmake = [string]$envConfig.cmake
        Ninja = [string]$envConfig.ninja
        ToolEnv = [string]$envConfig.tool_env
        Firmware = $firmware
        DeviceConfig = $DeviceConfig
        BuildOnly = $true
    }
    & $builder @buildParams
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    if ($Action -eq "Build") { exit 0 }
}

if ($Action -eq "Preflight") {
    & $flasher @flashParams -PreflightOnly
    exit $LASTEXITCODE
}

if ($Action -in @("Flash", "BuildFlash")) {
    & $flasher @flashParams
    exit $LASTEXITCODE
}

throw "Unsupported action: $Action"
