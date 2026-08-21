param(
    [string]$SdkRoot = $env:WS63_SDK_ROOT,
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

function Add-BlockBeforeAnchor([string]$Path, [string]$Begin, [string]$End, [string]$Block, [string]$Anchor) {
    $text = [IO.File]::ReadAllText($Path)
    if ($text.Contains($Begin)) { return $false }
    $index = $text.LastIndexOf($Anchor, [StringComparison]::Ordinal)
    if ($index -lt 0) { throw "Registration anchor not found in $Path" }
    $newline = if ($text.Contains("`r`n")) { "`r`n" } else { "`n" }
    $normalizedBlock = ($Block -replace "`r?`n", $newline).TrimEnd() + $newline + $newline
    Write-Utf8NoBom $Path ($text.Insert($index, $normalizedBlock))
    $true
}

function Add-BlockAtEnd([string]$Path, [string]$Begin, [string]$Block) {
    $text = [IO.File]::ReadAllText($Path)
    if ($text.Contains($Begin)) { return $false }
    $newline = if ($text.Contains("`r`n")) { "`r`n" } else { "`n" }
    $updated = $text.TrimEnd() + $newline + $newline + (($Block -replace "`r?`n", $newline).TrimEnd()) + $newline
    Write-Utf8NoBom $Path $updated
    $true
}

$sdkPath = Resolve-RequiredPath $SdkRoot "SDK root" "Container"
$repoRoot = Split-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) -Parent
$moduleRoot = Split-Path $PSScriptRoot -Parent
$sourceDir = Resolve-RequiredPath (Join-Path $moduleRoot "firmware") "Overlay source" "Container"
$peripheralDir = Resolve-RequiredPath (Join-Path $sdkPath "application\samples\peripheral") "Peripheral samples directory" "Container"
$cmakePath = Resolve-RequiredPath (Join-Path $peripheralDir "CMakeLists.txt") "Peripheral CMakeLists" "Leaf"
$kconfigPath = Resolve-RequiredPath (Join-Path $peripheralDir "Kconfig") "Peripheral Kconfig" "Leaf"
$profilePath = Resolve-RequiredPath (Join-Path $sdkPath "build\config\target_config\ws63\menuconfig\acore\ws63_liteos_app.config") "WS63 profile" "Leaf"

$runId = "{0}-{1}" -f ([DateTimeOffset]::Now.ToString("yyyyMMdd-HHmmss")), ([Guid]::NewGuid().ToString("N").Substring(0, 8))
$evidenceDir = Join-Path $repoRoot ".local\ws63\evidence\overlay\$runId"
New-Item -ItemType Directory -Path $evidenceDir -Force | Out-Null
Copy-Item -LiteralPath $cmakePath -Destination (Join-Path $evidenceDir "peripheral-CMakeLists.txt.before")
Copy-Item -LiteralPath $kconfigPath -Destination (Join-Path $evidenceDir "peripheral-Kconfig.before")
Copy-Item -LiteralPath $profilePath -Destination (Join-Path $evidenceDir "ws63_liteos_app.config.before")

$targetDir = Join-Path $peripheralDir "smart_light_smoke"
New-Item -ItemType Directory -Path $targetDir -Force | Out-Null
Get-ChildItem -LiteralPath $sourceDir -File | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $targetDir $_.Name) -Force
}

$cmakeBlock = @'
# JBG_SMART_LIGHT_SMOKE_BEGIN
if(DEFINED CONFIG_SAMPLE_SUPPORT_SMART_LIGHT_SMOKE)
    add_subdirectory_if_exist(smart_light_smoke)
endif()
# JBG_SMART_LIGHT_SMOKE_END
'@
$kconfigBlock = @'
# JBG_SMART_LIGHT_SMOKE_BEGIN
config SAMPLE_SUPPORT_SMART_LIGHT_SMOKE
    bool
    prompt "Support competition smart-light smoke sample."
    default n
    depends on ENABLE_PERIPHERAL_SAMPLE

if SAMPLE_SUPPORT_SMART_LIGHT_SMOKE
menu "Smart Light Smoke Configuration"
    osource "application/samples/peripheral/smart_light_smoke/Kconfig"
endmenu
endif
# JBG_SMART_LIGHT_SMOKE_END
'@

$cmakeChanged = Add-BlockBeforeAnchor $cmakePath "# JBG_SMART_LIGHT_SMOKE_BEGIN" "# JBG_SMART_LIGHT_SMOKE_END" $cmakeBlock 'set(SOURCES "${SOURCES}" PARENT_SCOPE)'
$kconfigChanged = Add-BlockAtEnd $kconfigPath "# JBG_SMART_LIGHT_SMOKE_BEGIN" $kconfigBlock

$profileChanged = $false
if ($SelectProfile) {
    $profile = [IO.File]::ReadAllText($profilePath)
    $newline = if ($profile.Contains("`r`n")) { "`r`n" } else { "`n" }
    $keys = @(
        "SAMPLE_SUPPORT_SMART_LIGHT_SMOKE", "SMART_LIGHT_SMOKE_PIR_PIN", "SMART_LIGHT_SMOKE_SENSOR_PIN",
        "SMART_LIGHT_SMOKE_RED_PIN", "SMART_LIGHT_SMOKE_GREEN_PIN", "SMART_LIGHT_SMOKE_BLUE_PIN",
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
        "CONFIG_SAMPLE_SUPPORT_SMART_LIGHT_SMOKE=y",
        "CONFIG_SMART_LIGHT_SMOKE_PIR_PIN=12",
        "CONFIG_SMART_LIGHT_SMOKE_SENSOR_PIN=9",
        "CONFIG_SMART_LIGHT_SMOKE_RED_PIN=7",
        "CONFIG_SMART_LIGHT_SMOKE_GREEN_PIN=11",
        "CONFIG_SMART_LIGHT_SMOKE_BLUE_PIN=10",
        "CONFIG_SMART_LIGHT_SMOKE_LIGHT_HIGH_IS_BRIGHT=y",
        "CONFIG_SMART_LIGHT_SMOKE_DEBOUNCE_SAMPLES=3"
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
    cmake_changed = $cmakeChanged
    kconfig_changed = $kconfigChanged
    profile_selected = $profileChanged
    evidence_dir = $evidenceDir
    generated_at = [DateTimeOffset]::Now.ToString("o")
}
$result | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $evidenceDir "result.json") -Encoding utf8
Write-Host "[overlay] target: $targetDir"
Write-Host "[overlay] CMake changed: $cmakeChanged; Kconfig changed: $kconfigChanged; profile selected: $profileChanged"
Write-Host "[evidence] $evidenceDir"
