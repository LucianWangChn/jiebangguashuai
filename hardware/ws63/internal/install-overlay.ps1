param(
    [string]$SdkRoot = $env:WS63_SDK_ROOT,
    [string]$RuntimeConfig,
    [ValidateSet("ROOM_NODE", "ENV_NODE")]
    [string]$Profile = "ROOM_NODE",
    [switch]$SelectProfile
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($SdkRoot)) {
    throw "SDK root is required. Pass -SdkRoot or set WS63_SDK_ROOT."
}

function Resolve-RequiredPath([string]$Path, [string]$Label, [string]$PathType) {
    $resolved = Resolve-Path -LiteralPath $Path -ErrorAction SilentlyContinue
    if (-not $resolved -or -not (Test-Path -LiteralPath $resolved.ProviderPath -PathType $PathType)) {
        throw "$Label not found: $Path"
    }
    $resolved.ProviderPath
}

function Write-Utf8NoBom([string]$Path, [string]$Text) {
    [IO.File]::WriteAllText($Path, $Text, [Text.UTF8Encoding]::new($false))
}

function Remove-ManagedBlock([string]$Text, [string]$Marker) {
    $escaped = [Regex]::Escape($Marker)
    [Regex]::Replace($Text, "(?ms)^# ${escaped}_BEGIN\r?\n.*?^# ${escaped}_END\r?\n?", "")
}

function Add-BlockBeforeAnchor([string]$Path, [string]$Block, [string]$Anchor, [string[]]$OldMarkers) {
    $text = [IO.File]::ReadAllText($Path, [Text.Encoding]::UTF8)
    foreach ($marker in $OldMarkers) { $text = Remove-ManagedBlock $text $marker }
    $index = $text.LastIndexOf($Anchor, [StringComparison]::Ordinal)
    if ($index -lt 0) { throw "Registration anchor not found in $Path" }
    $newline = if ($text.Contains("`r`n")) { "`r`n" } else { "`n" }
    $normalized = ($Block -replace "`r?`n", $newline).TrimEnd() + $newline + $newline
    Write-Utf8NoBom $Path ($text.Insert($index, $normalized))
}

function Add-BlockAtEnd([string]$Path, [string]$Block, [string[]]$OldMarkers) {
    $text = [IO.File]::ReadAllText($Path, [Text.Encoding]::UTF8)
    foreach ($marker in $OldMarkers) { $text = Remove-ManagedBlock $text $marker }
    $newline = if ($text.Contains("`r`n")) { "`r`n" } else { "`n" }
    Write-Utf8NoBom $Path ($text.TrimEnd() + $newline + $newline +
        (($Block -replace "`r?`n", $newline).TrimEnd()) + $newline)
}

$sdkPath = Resolve-RequiredPath $SdkRoot "SDK root" "Container"
$repoRoot = Split-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) -Parent
$moduleRoot = Split-Path $PSScriptRoot -Parent
$sourceDir = Resolve-RequiredPath (Join-Path $moduleRoot "firmware") "Overlay source" "Container"
$peripheralDir = Resolve-RequiredPath (Join-Path $sdkPath "application\samples\peripheral") `
    "Peripheral samples directory" "Container"
$cmakePath = Resolve-RequiredPath (Join-Path $peripheralDir "CMakeLists.txt") "Peripheral CMakeLists" "Leaf"
$kconfigPath = Resolve-RequiredPath (Join-Path $peripheralDir "Kconfig") "Peripheral Kconfig" "Leaf"
$profilePath = Resolve-RequiredPath `
    (Join-Path $sdkPath "build\config\target_config\ws63\menuconfig\acore\ws63_liteos_app.config") `
    "WS63 profile" "Leaf"
$generator = Resolve-RequiredPath (Join-Path $PSScriptRoot "new-runtime-config.ps1") `
    "Runtime config generator" "Leaf"
$peapOverlay = Resolve-RequiredPath (Join-Path $PSScriptRoot "apply-peap-overlay.ps1") `
    "PEAP SDK overlay" "Leaf"
if ([string]::IsNullOrWhiteSpace($RuntimeConfig)) {
    $RuntimeConfig = Join-Path $repoRoot ".local\ws63\runtime.json"
}

if ($Profile -eq "ROOM_NODE") {
    $runtimePath = Resolve-RequiredPath $RuntimeConfig "Runtime config" "Leaf"
    $runtime = Get-Content -LiteralPath $runtimePath -Raw -Encoding UTF8 | ConvertFrom-Json
    $eapMethod = if ($runtime.wifi -and $runtime.wifi.PSObject.Properties["eap_method"]) {
        ([string]$runtime.wifi.eap_method).Trim().ToUpperInvariant()
    } else {
        "AUTO"
    }
    if ($eapMethod -eq "PEAP") {
        & $peapOverlay -SdkRoot $sdkPath
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } elseif ($eapMethod -ne "AUTO") {
        throw "runtime.wifi.eap_method must be AUTO or PEAP."
    }
}

$runId = "{0}-{1}" -f ([DateTimeOffset]::Now.ToString("yyyyMMdd-HHmmss")), `
    ([Guid]::NewGuid().ToString("N").Substring(0, 8))
$evidenceDir = Join-Path $repoRoot ".local\ws63\evidence\overlay\$runId"
New-Item -ItemType Directory -Path $evidenceDir -Force | Out-Null
Copy-Item -LiteralPath $cmakePath -Destination (Join-Path $evidenceDir "peripheral-CMakeLists.txt.before")
Copy-Item -LiteralPath $kconfigPath -Destination (Join-Path $evidenceDir "peripheral-Kconfig.before")
Copy-Item -LiteralPath $profilePath -Destination (Join-Path $evidenceDir "ws63_liteos_app.config.before")

$targetDir = Join-Path $peripheralDir "smart_room"
New-Item -ItemType Directory -Path $targetDir -Force | Out-Null
Get-ChildItem -LiteralPath $sourceDir -Recurse -File | ForEach-Object {
    $relative = $_.FullName.Substring($sourceDir.Length).TrimStart('\')
    $targetFile = Join-Path $targetDir $relative
    New-Item -ItemType Directory -Path (Split-Path $targetFile -Parent) -Force | Out-Null
    Copy-Item -LiteralPath $_.FullName -Destination $targetFile -Force
}
$generatedRuntimeHeader = Join-Path $targetDir "generated_runtime_config.h"
if ($Profile -eq "ROOM_NODE") {
    & $generator -ConfigPath $RuntimeConfig -OutputPath $generatedRuntimeHeader
} elseif (Test-Path -LiteralPath $generatedRuntimeHeader -PathType Leaf) {
    Remove-Item -LiteralPath $generatedRuntimeHeader -Force
}

$cmakeBlock = @'
# JBG_SMART_ROOM_BEGIN
if(DEFINED CONFIG_SAMPLE_SUPPORT_SMART_ROOM)
    add_subdirectory_if_exist(smart_room)
    set(PUBLIC_HEADER "${PUBLIC_HEADER}" PARENT_SCOPE)
endif()
# JBG_SMART_ROOM_END
'@
$kconfigBlock = @'
# JBG_SMART_ROOM_BEGIN
config SAMPLE_SUPPORT_SMART_ROOM
    bool
    prompt "Support competition smart-room runtime."
    default n
    depends on ENABLE_PERIPHERAL_SAMPLE

if SAMPLE_SUPPORT_SMART_ROOM
menu "Smart Room Configuration"
    osource "application/samples/peripheral/smart_room/Kconfig"
endmenu
endif
# JBG_SMART_ROOM_END
'@
$oldMarkers = @("JBG_SMART_LIGHT_SMOKE", "JBG_SMART_ROOM")
Add-BlockBeforeAnchor $cmakePath $cmakeBlock 'set(SOURCES "${SOURCES}" PARENT_SCOPE)' $oldMarkers
Add-BlockAtEnd $kconfigPath $kconfigBlock $oldMarkers

$profileChanged = $false
if ($SelectProfile) {
    $profileText = [IO.File]::ReadAllText($profilePath, [Text.Encoding]::UTF8)
    $newline = if ($profileText.Contains("`r`n")) { "`r`n" } else { "`n" }
    $keys = @(
        "ENABLE_PERIPHERAL_SAMPLE", "ENABLE_BT_SAMPLE", "ENABLE_WIFI_SAMPLE",
        "SAMPLE_SUPPORT_SMART_ROOM", "WS63_PROFILE_ROOM_NODE", "WS63_PROFILE_ENV_NODE",
        "ENV_SLE_SERVICE_UUID", "ENV_SLE_PROPERTY_UUID", "ROOM_NODE_ENV_LOGICAL_ID",
        "ROOM_NODE_SLE_LOCAL_ADDR_0", "ROOM_NODE_SLE_LOCAL_ADDR_1", "ROOM_NODE_SLE_LOCAL_ADDR_2",
        "ROOM_NODE_SLE_LOCAL_ADDR_3", "ROOM_NODE_SLE_LOCAL_ADDR_4", "ROOM_NODE_SLE_LOCAL_ADDR_5",
        "ENV_NODE_SLE_LOCAL_ADDR_0", "ENV_NODE_SLE_LOCAL_ADDR_1", "ENV_NODE_SLE_LOCAL_ADDR_2",
        "ENV_NODE_SLE_LOCAL_ADDR_3", "ENV_NODE_SLE_LOCAL_ADDR_4", "ENV_NODE_SLE_LOCAL_ADDR_5",
        "ENV_NODE_AHT20_SCL_PIN", "ENV_NODE_AHT20_SDA_PIN",
        "ENV_NODE_AHT20_PIN_MODE", "ENV_NODE_AHT20_I2C_ADDR", "ENV_NODE_AHT20_I2C_BAUDRATE",
        "SMART_ROOM_PIR_PIN", "SMART_ROOM_LIGHT_SENSOR_PIN",
        "SMART_ROOM_RED_PIN", "SMART_ROOM_GREEN_PIN", "SMART_ROOM_BLUE_PIN",
        "SMART_ROOM_PIR_HIGH_IS_MOTION", "SMART_ROOM_LIGHT_HIGH_IS_BRIGHT",
        "SMART_ROOM_DEBOUNCE_SAMPLES", "SMART_ROOM_OLED_SCL_PIN", "SMART_ROOM_OLED_SDA_PIN",
        "SMART_ROOM_OLED_PIN_MODE", "SAMPLE_SUPPORT_AHT20", "SAMPLE_SUPPORT_SLE_ENV_CLIENT_SAMPLE",
        "SAMPLE_SUPPORT_SLE_ENV_SERVER_SAMPLE", "SAMPLE_SUPPORT_SMART_LIGHT_SMOKE",
        "SMART_LIGHT_SMOKE_PIR_PIN", "SMART_LIGHT_SMOKE_SENSOR_PIN", "SMART_LIGHT_SMOKE_RED_PIN",
        "SMART_LIGHT_SMOKE_GREEN_PIN", "SMART_LIGHT_SMOKE_BLUE_PIN",
        "SMART_LIGHT_SMOKE_LIGHT_HIGH_IS_BRIGHT", "SMART_LIGHT_SMOKE_DEBOUNCE_SAMPLES"
    )
    $lines = @($profileText -split "`r?`n" | Where-Object {
        $line = $_
        -not ($keys | Where-Object { $line -match "^(# )?CONFIG_$($_)(=| is not set)" })
    })
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -eq "CONFIG_SAMPLE_SUPPORT_YOCC_SENSOR=y") {
            $lines[$i] = "# CONFIG_SAMPLE_SUPPORT_YOCC_SENSOR is not set"
        }
    }
    $profileBlock = @(
        "CONFIG_ENABLE_PERIPHERAL_SAMPLE=y",
        "# CONFIG_ENABLE_BT_SAMPLE is not set",
        "# CONFIG_ENABLE_WIFI_SAMPLE is not set",
        "CONFIG_SAMPLE_SUPPORT_SMART_ROOM=y",
        $(if ($Profile -eq "ROOM_NODE") { "CONFIG_WS63_PROFILE_ROOM_NODE=y" } else { "# CONFIG_WS63_PROFILE_ROOM_NODE is not set" }),
        $(if ($Profile -eq "ENV_NODE") { "CONFIG_WS63_PROFILE_ENV_NODE=y" } else { "# CONFIG_WS63_PROFILE_ENV_NODE is not set" }),
        "CONFIG_ENV_SLE_SERVICE_UUID=1547",
        "CONFIG_ENV_SLE_PROPERTY_UUID=4386",
        'CONFIG_ROOM_NODE_ENV_LOGICAL_ID="env_node_01"',
        "CONFIG_ROOM_NODE_SLE_LOCAL_ADDR_0=17",
        "CONFIG_ROOM_NODE_SLE_LOCAL_ADDR_1=34",
        "CONFIG_ROOM_NODE_SLE_LOCAL_ADDR_2=51",
        "CONFIG_ROOM_NODE_SLE_LOCAL_ADDR_3=68",
        "CONFIG_ROOM_NODE_SLE_LOCAL_ADDR_4=85",
        "CONFIG_ROOM_NODE_SLE_LOCAL_ADDR_5=102",
        "CONFIG_ENV_NODE_SLE_LOCAL_ADDR_0=19",
        "CONFIG_ENV_NODE_SLE_LOCAL_ADDR_1=103",
        "CONFIG_ENV_NODE_SLE_LOCAL_ADDR_2=92",
        "CONFIG_ENV_NODE_SLE_LOCAL_ADDR_3=7",
        "CONFIG_ENV_NODE_SLE_LOCAL_ADDR_4=0",
        "CONFIG_ENV_NODE_SLE_LOCAL_ADDR_5=81",
        "CONFIG_ENV_NODE_AHT20_SCL_PIN=15",
        "CONFIG_ENV_NODE_AHT20_SDA_PIN=16",
        "CONFIG_ENV_NODE_AHT20_PIN_MODE=2",
        "CONFIG_ENV_NODE_AHT20_I2C_ADDR=56",
        "CONFIG_ENV_NODE_AHT20_I2C_BAUDRATE=400000",
        "CONFIG_SMART_ROOM_PIR_PIN=12",
        "CONFIG_SMART_ROOM_LIGHT_SENSOR_PIN=9",
        "CONFIG_SMART_ROOM_RED_PIN=7",
        "CONFIG_SMART_ROOM_GREEN_PIN=11",
        "CONFIG_SMART_ROOM_BLUE_PIN=10",
        "CONFIG_SMART_ROOM_PIR_HIGH_IS_MOTION=y",
        "CONFIG_SMART_ROOM_LIGHT_HIGH_IS_BRIGHT=y",
        "CONFIG_SMART_ROOM_DEBOUNCE_SAMPLES=3",
        "CONFIG_SMART_ROOM_OLED_SCL_PIN=15",
        "CONFIG_SMART_ROOM_OLED_SDA_PIN=16",
        "CONFIG_SMART_ROOM_OLED_PIN_MODE=2",
        "# CONFIG_SAMPLE_SUPPORT_SLE_ENV_CLIENT_SAMPLE is not set",
        "# CONFIG_SAMPLE_SUPPORT_SLE_ENV_SERVER_SAMPLE is not set"
    )
    $updatedProfile = ($lines -join $newline).TrimEnd() + $newline + ($profileBlock -join $newline) + $newline
    if ($updatedProfile -cne $profileText) {
        Write-Utf8NoBom $profilePath $updatedProfile
        $profileChanged = $true
    }
}

$result = [ordered]@{
    schema_version = "1.0"
    run_id = $runId
    sdk_root = $sdkPath
    overlay_source = $sourceDir
    overlay_target = $targetDir
    profile = $Profile
    runtime_config_source = if ($Profile -eq "ROOM_NODE") { "local-redacted" } else { "NOT_REQUIRED" }
    profile_selected = $profileChanged
    evidence_dir = $evidenceDir
    generated_at = [DateTimeOffset]::Now.ToString("o")
}
$result | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $evidenceDir "result.json") -Encoding utf8
Write-Host "[overlay] target: $targetDir"
Write-Host "[overlay] profile selected: $profileChanged"
Write-Host "[evidence] $evidenceDir"
