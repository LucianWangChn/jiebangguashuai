$ErrorActionPreference = "Stop"
$moduleRoot = Split-Path $PSScriptRoot -Parent
$scriptPath = Join-Path $moduleRoot "internal\apply-peap-overlay.ps1"
$patchPath = Join-Path $moduleRoot "patches\peap-sdk.patch"

foreach ($path in @($scriptPath, $patchPath)) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "PEAP overlay artifact is missing: $path"
    }
}

$script = Get-Content -LiteralPath $scriptPath -Raw -Encoding UTF8
$patch = Get-Content -LiteralPath $patchPath -Raw -Encoding UTF8
foreach ($required in @(
    "afe1b317c9299d48bcfde7cd2ca719e65aa5edfb",
    "hostap_2_10",
    "PEAP_OVERLAY_READY",
    "eap_peap_common.c",
    "EXT_EAP_TRIM",
    "tls_init",
    "EAP_MSCHAPV2",
    "phase2"
)) {
    if ($script.IndexOf($required, [StringComparison]::Ordinal) -lt 0 -and
        $patch.IndexOf($required, [StringComparison]::Ordinal) -lt 0) {
        throw "PEAP overlay regression: missing $required"
    }
}
if ($patch -match 'JBG_WIFI_PASSWORD|JBG_IOTDA_DEVICE_SECRET|replace-me') {
    throw "PEAP SDK patch must not contain runtime credentials or placeholders."
}
Write-Host "PEAP_OVERLAY_STATIC_TEST PASS"
