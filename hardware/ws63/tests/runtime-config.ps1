$ErrorActionPreference = "Stop"
$moduleRoot = Split-Path $PSScriptRoot -Parent
$generator = Join-Path $moduleRoot "internal\new-runtime-config.ps1"
$tempRoot = Join-Path ([IO.Path]::GetTempPath()) ("ws63-runtime-config-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tempRoot | Out-Null
try {
    $configPath = Join-Path $tempRoot "runtime.json"
    $headerPath = Join-Path $tempRoot "generated_runtime_config.h"
    $config = [ordered]@{
        schema_version = "1.0"
        device = [ordered]@{ logical_id = "room_node_test" }
        wifi = [ordered]@{ ssid = 'test"ssid'; password = "unit-test-wifi-password"; eap_method = "AUTO" }
        iotda = [ordered]@{
            address = "tcp://unit-test.iotda.invalid:1883"
            device_id = "unit-test-device"
            device_secret = "unit-test-iotda-secret"
            service_id = "smarthome"
            ntp_server = "pool.ntp.org"
        }
    }
    $config | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $configPath -Encoding utf8
    $console = @(& $generator -ConfigPath $configPath -OutputPath $headerPath -BuildUtcEpoch 1787270400) -join "`n"
    if ($console -match 'unit-test-wifi-password|unit-test-iotda-secret|unit-test-device') {
        throw "Generator leaked runtime credentials to console output."
    }
    $header = Get-Content -LiteralPath $headerPath -Raw -Encoding UTF8
    if ($header -notmatch '#define JBG_BUILD_UTC_EPOCH 1787270400ULL' -or
        $header -notmatch '#define JBG_IOTDA_ADDRESS "tcp://unit-test\.iotda\.invalid:1883"' -or
        $header -notmatch 'JBG_WIFI_SSID "test\\"ssid"' -or
        $header -notmatch '#define JBG_WIFI_EAP_METHOD_PEAP 0') {
        throw "Generated header is missing validated or escaped values."
    }

    $config.wifi.eap_method = "PEAP"
    $config.wifi.identity = "unit-test-identity"
    $config | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $configPath -Encoding utf8
    & $generator -ConfigPath $configPath -OutputPath $headerPath -BuildUtcEpoch 1787270400 | Out-Null
    $header = Get-Content -LiteralPath $headerPath -Raw -Encoding UTF8
    if ($header -notmatch '#define JBG_WIFI_EAP_METHOD_PEAP 1' -or
        $header -notmatch '#define JBG_WIFI_IDENTITY "unit-test-identity"') {
        throw "PEAP runtime configuration was not generated."
    }

    $config.wifi.eap_method = "TTLS"
    $config | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $configPath -Encoding utf8
    $rejectedEapMethod = $false
    try {
        & $generator -ConfigPath $configPath -OutputPath $headerPath | Out-Null
    } catch {
        $rejectedEapMethod = $true
    }
    if (-not $rejectedEapMethod) { throw "Generator accepted an unsupported EAP method." }

    $config.iotda.address = "ssl://unit-test.iotda.invalid:8883"
    $config | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $configPath -Encoding utf8
    $rejected = $false
    try {
        & $generator -ConfigPath $configPath -OutputPath $headerPath | Out-Null
    } catch {
        $rejected = $true
    }
    if (-not $rejected) { throw "Generator accepted an unsupported IoTDA endpoint." }

    $workflow = Join-Path $moduleRoot "workflow.ps1"
    $envNodeConfigure = @(& pwsh -NoProfile -File $workflow -Action Configure -Profile ENV_NODE) -join "`n"
    if ($LASTEXITCODE -ne 0 -or $envNodeConfigure -notmatch "Wi-Fi and IoTDA credentials are not required") {
        throw "ENV_NODE Configure should not require Wi-Fi or IoTDA credentials."
    }

    $blockedOutput = @(& pwsh -NoProfile -File $workflow -Action Preflight -Profile ENV_NODE -Port COM_TEST 2>&1) -join "`n"
    $blockedExitCode = $LASTEXITCODE
    if ($blockedExitCode -eq 0 -or $blockedOutput -notmatch "Serial port is not currently present: COM_TEST") {
        throw "ENV_NODE hardware actions must fail closed when the explicitly requested port is absent."
    }
    Write-Host "RUNTIME_CONFIG_TEST PASS"
} finally {
    $resolved = Resolve-Path -LiteralPath $tempRoot -ErrorAction SilentlyContinue
    if ($resolved -and $resolved.ProviderPath -like ([IO.Path]::GetTempPath().TrimEnd('\') + '\ws63-runtime-config-*')) {
        Remove-Item -LiteralPath $resolved.ProviderPath -Recurse -Force
    }
}
