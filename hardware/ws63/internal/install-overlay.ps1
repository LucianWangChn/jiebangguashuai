param(
    [string]$SdkRoot = $env:WS63_SDK_ROOT,
    [string]$RuntimeConfig,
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
    $text = [IO.File]::ReadAllText($Path)
    foreach ($marker in $OldMarkers) { $text = Remove-ManagedBlock $text $marker }
    $index = $text.LastIndexOf($Anchor, [StringComparison]::Ordinal)
    if ($index -lt 0) { throw "Registration anchor not found in $Path" }
    $newline = if ($text.Contains("`r`n")) { "`r`n" } else { "`n" }
    $normalized = ($Block -replace "`r?`n", $newline).TrimEnd() + $newline + $newline
    Write-Utf8NoBom $Path ($text.Insert($index, $normalized))
}

function Add-BlockAtEnd([string]$Path, [string]$Block, [string[]]$OldMarkers) {
    $text = [IO.File]::ReadAllText($Path)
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
if ([string]::IsNullOrWhiteSpace($RuntimeConfig)) {
    $RuntimeConfig = Join-Path $repoRoot ".local\ws63\runtime.json"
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
& $generator -ConfigPath $RuntimeConfig -OutputPath (Join-Path $targetDir "generated_runtime_config.h")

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
    $profile = [IO.File]::ReadAllText($profilePath)
    $newline = if ($profile.Contains("`r`n")) { "`r`n" } else { "`n" }
    $keys = @(
        "SAMPLE_SUPPORT_SMART_ROOM", "SMART_ROOM_PIR_PIN", "SMART_ROOM_LIGHT_SENSOR_PIN",
        "SMART_ROOM_RED_PIN", "SMART_ROOM_GREEN_PIN", "SMART_ROOM_BLUE_PIN",
        "SMART_ROOM_PIR_HIGH_IS_MOTION", "SMART_ROOM_LIGHT_HIGH_IS_BRIGHT",
        "SMART_ROOM_DEBOUNCE_SAMPLES", "SMART_ROOM_OLED_SCL_PIN", "SMART_ROOM_OLED_SDA_PIN",
        "SMART_ROOM_OLED_PIN_MODE", "SAMPLE_SUPPORT_SMART_LIGHT_SMOKE",
        "SMART_LIGHT_SMOKE_PIR_PIN", "SMART_LIGHT_SMOKE_SENSOR_PIN", "SMART_LIGHT_SMOKE_RED_PIN",
        "SMART_LIGHT_SMOKE_GREEN_PIN", "SMART_LIGHT_SMOKE_BLUE_PIN",
        "SMART_LIGHT_SMOKE_LIGHT_HIGH_IS_BRIGHT", "SMART_LIGHT_SMOKE_DEBOUNCE_SAMPLES"
    )
    $lines = @($profile -split "`r?`n" | Where-Object {
        $line = $_
        -not ($keys | Where-Object { $line -match "^(# )?CONFIG_$($_)(=| is not set)" })
    })
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -eq "CONFIG_SAMPLE_SUPPORT_YOCC_SENSOR=y") {
            $lines[$i] = "# CONFIG_SAMPLE_SUPPORT_YOCC_SENSOR is not set"
        }
    }
    $profileBlock = @(
        "CONFIG_SAMPLE_SUPPORT_SMART_ROOM=y",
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
        "CONFIG_SMART_ROOM_OLED_PIN_MODE=2"
    )
    $updatedProfile = ($lines -join $newline).TrimEnd() + $newline + ($profileBlock -join $newline) + $newline
    if ($updatedProfile -cne $profile) {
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
    runtime_config_source = "local-redacted"
    profile_selected = $profileChanged
    evidence_dir = $evidenceDir
    generated_at = [DateTimeOffset]::Now.ToString("o")
}
$result | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $evidenceDir "result.json") -Encoding utf8
Write-Host "[overlay] target: $targetDir"
Write-Host "[overlay] profile selected: $profileChanged"
Write-Host "[evidence] $evidenceDir"
