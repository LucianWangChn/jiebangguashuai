param(
    [Parameter(Mandatory = $true)][string]$ConfigPath,
    [Parameter(Mandatory = $true)][string]$OutputPath,
    [long]$BuildUtcEpoch = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Get-RequiredProperty([object]$Object, [string]$Name, [string]$Path) {
    if ($null -eq $Object) { throw "Missing object: $Path" }
    $property = $Object.PSObject.Properties[$Name]
    if ($null -eq $property) { throw "Missing property: $Path.$Name" }
    $property.Value
}

function Get-RequiredString([object]$Object, [string]$Name, [string]$Path) {
    $value = Get-RequiredProperty $Object $Name $Path
    if ($value -isnot [string] -or [string]::IsNullOrWhiteSpace($value)) {
        throw "$Path.$Name must be a non-empty string."
    }
    if ($value -match '(?i)replace-me|change_me') {
        throw "$Path.$Name still contains a placeholder."
    }
    [string]$value
}

function Get-OptionalString([object]$Object, [string]$Name, [string]$Default) {
    if ($null -eq $Object) { return $Default }
    $property = $Object.PSObject.Properties[$Name]
    if ($null -eq $property -or $null -eq $property.Value) { return $Default }
    if ($property.Value -isnot [string]) { throw "$Name must be a string when present." }
    [string]$property.Value
}

function ConvertTo-CString([string]$Value) {
    foreach ($character in $Value.ToCharArray()) {
        if ([char]::IsControl($character) -and $character -notin @("`r", "`n", "`t")) {
            throw "Runtime configuration contains an unsupported control character."
        }
    }
    $Value.Replace('\', '\\').Replace('"', '\"').Replace("`r", '\r').Replace("`n", '\n').Replace("`t", '\t')
}

$resolvedConfig = Resolve-Path -LiteralPath $ConfigPath -ErrorAction SilentlyContinue
if (-not $resolvedConfig -or -not (Test-Path -LiteralPath $resolvedConfig.ProviderPath -PathType Leaf)) {
    throw "Runtime config not found: $ConfigPath. Create it from hardware/ws63/config/runtime.example.json."
}
$config = Get-Content -LiteralPath $resolvedConfig.ProviderPath -Raw -Encoding UTF8 | ConvertFrom-Json
$schemaVersion = Get-RequiredString $config "schema_version" "runtime"
if ($schemaVersion -ne "1.0") { throw "Unsupported runtime schema_version: $schemaVersion" }
$device = Get-RequiredProperty $config "device" "runtime"
$wifi = Get-RequiredProperty $config "wifi" "runtime"
$iotda = Get-RequiredProperty $config "iotda" "runtime"

$logicalId = Get-RequiredString $device "logical_id" "runtime.device"
$ssid = Get-RequiredString $wifi "ssid" "runtime.wifi"
$wifiPassword = Get-RequiredString $wifi "password" "runtime.wifi"
$wifiEapMethod = (Get-OptionalString $wifi "eap_method" "AUTO").Trim().ToUpperInvariant()
if ($wifiEapMethod -notin @("AUTO", "PEAP")) {
    throw "runtime.wifi.eap_method must be AUTO or PEAP."
}
$wifiIdentity = if ($wifiEapMethod -eq "PEAP") {
    Get-RequiredString $wifi "identity" "runtime.wifi"
} else {
    ""
}
$address = Get-RequiredString $iotda "address" "runtime.iotda"
$iotdaDeviceId = Get-RequiredString $iotda "device_id" "runtime.iotda"
$iotdaSecret = Get-RequiredString $iotda "device_secret" "runtime.iotda"
$serviceId = Get-RequiredString $iotda "service_id" "runtime.iotda"
$ntpServer = Get-RequiredString $iotda "ntp_server" "runtime.iotda"

$uri = $null
if (-not [Uri]::TryCreate($address, [UriKind]::Absolute, [ref]$uri) -or $uri.Scheme -ne "tcp" -or
    $uri.Port -ne 1883 -or -not [string]::IsNullOrEmpty($uri.AbsolutePath.Trim('/')) -or
    -not [string]::IsNullOrEmpty($uri.Query) -or -not [string]::IsNullOrEmpty($uri.Fragment)) {
    throw "runtime.iotda.address must be exactly tcp://<hostname>:1883."
}
if ($uri.HostNameType -notin @([UriHostNameType]::Dns, [UriHostNameType]::IPv4)) {
    throw "runtime.iotda.address must contain a valid hostname."
}
$ssidBytes = [Text.Encoding]::UTF8.GetByteCount($ssid)
$passwordBytes = [Text.Encoding]::UTF8.GetByteCount($wifiPassword)
if ($ssidBytes -lt 1 -or $ssidBytes -gt 32) { throw "runtime.wifi.ssid must be 1..32 UTF-8 bytes." }
if ($passwordBytes -lt 8 -or $passwordBytes -gt 64) { throw "runtime.wifi.password must be 8..64 UTF-8 bytes." }
if ($logicalId.Length -gt 63 -or $iotdaDeviceId.Length -gt 127 -or $iotdaSecret.Length -gt 255 -or
    $serviceId.Length -gt 63 -or $ntpServer.Length -gt 253) {
    throw "One or more runtime configuration values exceed firmware limits."
}
if ($BuildUtcEpoch -lt 1704067200) { throw "BuildUtcEpoch must be 2024-01-01 UTC or later." }

$header = @"
#ifndef JBG_GENERATED_RUNTIME_CONFIG_H
#define JBG_GENERATED_RUNTIME_CONFIG_H

/* Generated into the SDK overlay from .local/ws63/runtime.json. Never commit this file. */
#define JBG_DEVICE_LOGICAL_ID "$(ConvertTo-CString $logicalId)"
#define JBG_WIFI_SSID "$(ConvertTo-CString $ssid)"
#define JBG_WIFI_PASSWORD "$(ConvertTo-CString $wifiPassword)"
#define JBG_WIFI_IDENTITY "$(ConvertTo-CString $wifiIdentity)"
#define JBG_WIFI_EAP_METHOD_PEAP $(if ($wifiEapMethod -eq "PEAP") { "1" } else { "0" })
#define JBG_IOTDA_ADDRESS "$(ConvertTo-CString $address)"
#define JBG_IOTDA_DEVICE_ID "$(ConvertTo-CString $iotdaDeviceId)"
#define JBG_IOTDA_DEVICE_SECRET "$(ConvertTo-CString $iotdaSecret)"
#define JBG_IOTDA_SERVICE_ID "$(ConvertTo-CString $serviceId)"
#define JBG_NTP_SERVER "$(ConvertTo-CString $ntpServer)"
#define JBG_BUILD_UTC_EPOCH ${BuildUtcEpoch}ULL

#endif
"@
$outputDirectory = Split-Path $OutputPath -Parent
if (-not [string]::IsNullOrWhiteSpace($outputDirectory)) {
    New-Item -ItemType Directory -Path $outputDirectory -Force | Out-Null
}
[IO.File]::WriteAllText($OutputPath, $header, [Text.UTF8Encoding]::new($false))
Write-Host "[runtime config] generated: $OutputPath"
Write-Host "[runtime config] transport and credentials: <redacted>"
