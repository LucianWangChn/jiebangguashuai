param(
    [ValidateSet("Doctor", "Prepare", "Build", "Preflight", "Flash", "BuildFlash")]
    [string]$Action = "Doctor",
    [string]$Environment = (Join-Path $PSScriptRoot "environment.local.json"),
    [string]$DeviceConfig = (Join-Path (Split-Path $PSScriptRoot -Parent) "hil\devices\A01-smart-light-smoke.json"),
    [string]$Port,
    [switch]$NoPopup
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$repoRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$doctor = Join-Path $PSScriptRoot "Test-Ws63Environment.ps1"
$overlay = Join-Path $PSScriptRoot "Install-SmartLightSmokeOverlay.ps1"
$builder = Join-Path $repoRoot "tools\hil\Invoke-Ws63BuildFlashVerify.ps1"
$flasher = Join-Path $repoRoot "tools\hil\Invoke-Ws63FlashVerify.ps1"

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
