param(
    [ValidateSet("Init", "Configure", "Doctor", "Prepare", "Build", "Preflight", "Flash", "BuildFlash", "Watch", "Monitor", "VerifyCloud")]
    [string]$Action = "Doctor",
    [string]$Environment = (Join-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) ".local\ws63\environment.json"),
    [string]$RuntimeConfig = (Join-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) ".local\ws63\runtime.json"),
    [string]$DeviceConfig = (Join-Path $PSScriptRoot "config\device.json"),
    [ValidateSet("ROOM_NODE", "ENV_NODE")]
    [string]$Profile = "ROOM_NODE",
    [string]$WorkspaceRoot,
    [string]$WifiProfile,
    [string]$IoTdaDeviceFile = $env:WS63_IOTDA_DEVICE_FILE,
    [string]$CloudCredentialDir = $env:WS63_HUAWEI_CREDENTIAL_DIR,
    [string]$IoTdaRole = "SMART_LIGHT",
    [string]$Port,
    [int]$DurationSeconds = 120,
    [switch]$StopOnSuccess,
    [switch]$RunCloudCommands,
    [switch]$PromptReset,
    [switch]$Clean,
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
$monitor = Join-Path $internal "monitor-serial.ps1"
$runtimeImporter = Join-Path $internal "import-runtime-config.ps1"
$cloudVerifier = Join-Path $internal "verify-iotda.ps1"

if ($Profile -eq "ENV_NODE" -and $Action -in @("Preflight", "Flash", "BuildFlash", "Monitor", "VerifyCloud")) {
    throw "ENV_NODE is still UNBOUND. Hardware, serial and cloud actions require a profile-specific Device Manifest and fresh R3/R4 authorization."
}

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
if ($Action -eq "Monitor") {
    $monitorParams = @{
        DeviceConfig = $DeviceConfig
        DurationSeconds = $DurationSeconds
        StopOnSuccess = $StopOnSuccess
        PromptReset = $PromptReset
        NoPopup = $NoPopup
    }
    if ($Port) { $monitorParams.Port = $Port }
    & $monitor @monitorParams
    exit $LASTEXITCODE
}
if ($Action -eq "Configure") {
    if ([string]::IsNullOrWhiteSpace($WifiProfile)) {
        throw "Configure requires -WifiProfile. The password is read from the Windows Wi-Fi profile without echoing it."
    }
    if ([string]::IsNullOrWhiteSpace($IoTdaDeviceFile)) {
        throw "Configure requires -IoTdaDeviceFile or WS63_IOTDA_DEVICE_FILE."
    }
    & $runtimeImporter -OutputPath $RuntimeConfig -WifiProfile $WifiProfile `
        -IoTdaDeviceFile $IoTdaDeviceFile -IoTdaRole $IoTdaRole
    exit $LASTEXITCODE
}
if ($Action -eq "VerifyCloud") {
    if ([string]::IsNullOrWhiteSpace($CloudCredentialDir)) {
        throw "VerifyCloud requires -CloudCredentialDir or WS63_HUAWEI_CREDENTIAL_DIR."
    }
    & $cloudVerifier -CredentialDir $CloudCredentialDir -RuntimeConfig $RuntimeConfig `
        -RunCommands:$RunCloudCommands
    if (-not $?) { exit 50 }
    exit 0
}

& $doctor -Environment $Environment
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
if ($Action -eq "Doctor") { exit 0 }

$envConfig = Get-Content -LiteralPath $Environment -Raw -Encoding UTF8 | ConvertFrom-Json
$device = Get-Content -LiteralPath $DeviceConfig -Raw -Encoding UTF8 | ConvertFrom-Json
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
    & $overlay -SdkRoot $sdkRoot -RuntimeConfig $RuntimeConfig -Profile $Profile -SelectProfile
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
        Profile = $Profile
        BuildOnly = $true
        Clean = $Clean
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
