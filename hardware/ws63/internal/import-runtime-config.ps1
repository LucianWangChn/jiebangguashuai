param(
    [Parameter(Mandatory = $true)][string]$OutputPath,
    [Parameter(Mandatory = $true)][string]$WifiProfile,
    [Parameter(Mandatory = $true)][string]$IoTdaDeviceFile,
    [string]$IoTdaRole = "SMART_LIGHT",
    [string]$LogicalDeviceId = "room_node_01",
    [string]$ServiceId = "smarthome",
    [string]$NtpServer = "ntp.aliyun.com"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Resolve-RequiredFile([string]$Path, [string]$Label) {
    $resolved = Resolve-Path -LiteralPath $Path -ErrorAction SilentlyContinue
    if (-not $resolved -or -not (Test-Path -LiteralPath $resolved.ProviderPath -PathType Leaf)) {
        throw "$Label not found: $Path"
    }
    $resolved.ProviderPath
}

$repoRoot = Split-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) -Parent
$repoFull = [IO.Path]::GetFullPath($repoRoot).TrimEnd('\') + '\'
$localFull = [IO.Path]::GetFullPath((Join-Path $repoRoot ".local")).TrimEnd('\') + '\'
$outputFull = [IO.Path]::GetFullPath($OutputPath)
if ($outputFull.StartsWith($repoFull, [StringComparison]::OrdinalIgnoreCase) -and
    -not $outputFull.StartsWith($localFull, [StringComparison]::OrdinalIgnoreCase)) {
    throw "Refusing to write runtime secrets into a versioned repository path. Use .local/ws63/runtime.json."
}

$netshOutput = @(& netsh.exe wlan show profile "name=$WifiProfile" key=clear 2>&1)
if ($LASTEXITCODE -ne 0) {
    throw "Windows Wi-Fi profile not found or not readable: $WifiProfile"
}
$keyMatch = $null
foreach ($line in $netshOutput) {
    $match = [Regex]::Match([string]$line, '^\s*(?:Key Content|关键内容)\s*:\s*(.+?)\s*$')
    if ($match.Success) {
        $keyMatch = $match
        break
    }
}
if ($null -eq $keyMatch -or [string]::IsNullOrWhiteSpace($keyMatch.Groups[1].Value)) {
    throw "Wi-Fi key is unavailable in profile '$WifiProfile'."
}
$wifiPassword = $keyMatch.Groups[1].Value

$deviceFile = Resolve-RequiredFile $IoTdaDeviceFile "IoTDA device credential file"
$devices = @(Get-Content -LiteralPath $deviceFile -Raw -Encoding UTF8 | ConvertFrom-Json)
$matches = @($devices | Where-Object { [string]$_.role -ceq $IoTdaRole })
if ($matches.Count -ne 1) {
    throw "Expected exactly one IoTDA device with role '$IoTdaRole'; found $($matches.Count)."
}
$device = $matches[0]
foreach ($property in @("device_id", "device_secret", "mqtt_hostname")) {
    if (-not $device.PSObject.Properties[$property] -or
        [string]::IsNullOrWhiteSpace([string]$device.$property)) {
        throw "IoTDA device record is missing: $property"
    }
}
if ([string]$device.mqtt_hostname -notmatch '^[A-Za-z0-9.-]+$') {
    throw "IoTDA device record contains an invalid MQTT hostname."
}

$runtime = [ordered]@{
    schema_version = "1.0"
    device = [ordered]@{ logical_id = $LogicalDeviceId }
    wifi = [ordered]@{ ssid = $WifiProfile; password = $wifiPassword; eap_method = "AUTO" }
    iotda = [ordered]@{
        address = "tcp://$($device.mqtt_hostname):1883"
        device_id = [string]$device.device_id
        device_secret = [string]$device.device_secret
        service_id = $ServiceId
        ntp_server = $NtpServer
    }
}
$outputDirectory = Split-Path $outputFull -Parent
New-Item -ItemType Directory -Path $outputDirectory -Force | Out-Null
[IO.File]::WriteAllText($outputFull, ($runtime | ConvertTo-Json -Depth 5), [Text.UTF8Encoding]::new($false))
Write-Host "[runtime config] imported to: $outputFull"
Write-Host "[runtime config] Wi-Fi and IoTDA credentials: <redacted>"
