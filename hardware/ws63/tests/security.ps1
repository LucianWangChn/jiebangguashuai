$ErrorActionPreference = "Stop"
$moduleRoot = Split-Path $PSScriptRoot -Parent
$mqttSource = Get-Content -LiteralPath (Join-Path $moduleRoot "firmware\connectivity\iotda_mqtt.c") -Raw -Encoding UTF8
$codecSource = Get-Content -LiteralPath (Join-Path $moduleRoot "firmware\runtime\device_codec.c") -Raw -Encoding UTF8
foreach ($required in @(
    'IOTDA_MQTT_CONNECTED,transport=mqtt,port=1883',
    'strcmp(schema_version->valuestring, DEVICE_SCHEMA_VERSION) == 0',
    'strcmp(type->valuestring, "command") == 0'
)) {
    if (-not $mqttSource.Contains($required)) { throw "Missing MQTT runtime guard: $required" }
}
foreach ($required in @(
    'strcmp(result->command_name, "set_control_mode") == 0',
    '"control_mode", device_mode_text(result->reported_mode)'
)) {
    if (-not $codecSource.Contains($required)) { throw "Missing command_result contract encoding: $required" }
}
if ($mqttSource -match 'MQTTClient_SSLOptions|options\.ssl\s*=|globalsign_root') {
    throw "MQTT 1883 runtime still contains an active TLS transport configuration."
}
if ($mqttSource -notmatch '(?s)mbedtls_md_hmac\(info,\s*\(const unsigned char \*\)timestamp,\s*strlen\(timestamp\),\s*\(const unsigned char \*\)JBG_IOTDA_DEVICE_SECRET,\s*strlen\(JBG_IOTDA_DEVICE_SECRET\),\s*digest\)') {
    throw "IoTDA HMAC parameter order does not match Huawei's timestamp-key credential algorithm."
}
if ([Regex]::Matches($mqttSource, 'MQTTClient_init\(\)').Count -ne 1 -or
    $mqttSource -notmatch '(?s)int iotda_mqtt_start\(void\).*?MQTTClient_init\(\)') {
    # The only call must be in module startup, never reconnect.
    throw "Paho global initialization must run exactly once from iotda_mqtt_start."
}
$versioned = Get-ChildItem @((Join-Path $moduleRoot "firmware"), (Join-Path $moduleRoot "config")) -Recurse -File | Where-Object {
    $_.Extension -in @(".c", ".h", ".json", ".ps1")
}
$secretLike = Select-String -Path $versioned.FullName -Pattern '(?i)(device_secret|wifi_password)\s*[=:]\s*"(?!replace-me)[^"\r\n]{8,}"'
if ($secretLike) {
    $secretLike | Format-Table Path,LineNumber -AutoSize
    throw "Versioned WS63 files appear to contain a concrete runtime secret."
}
Write-Host "MQTT_RUNTIME_SECURITY_TEST PASS"
