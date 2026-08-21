$ErrorActionPreference = "Stop"
$moduleRoot = Split-Path $PSScriptRoot -Parent
$validator = Join-Path $moduleRoot "internal\validate-link-map.ps1"
$tempRoot = Join-Path ([IO.Path]::GetTempPath()) ("ws63-map-test-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tempRoot | Out-Null
try {
    $goodMap = Join-Path $tempRoot "good.map"
    Set-Content -LiteralPath $goodMap -Encoding ascii -Value @(
        "application/samples/libsamples.a(smart_room.c.obj)",
        "application/samples/libsamples.a(device_runtime.c.obj)",
        "application/samples/libsamples.a(iotda_mqtt.c.obj)"
    )
    & $validator -MapPath $goodMap -RequiredPatterns @(
        'smart_room\.c\.obj', 'device_runtime\.c\.obj', 'iotda_mqtt\.c\.obj'
    ) -ForbiddenPatterns @('yocc_sensor_demo\.c\.obj', 'smart_light_smoke\.c\.obj')
    if ($LASTEXITCODE -ne 0) { throw "Expected clean map to pass." }

    $badMap = Join-Path $tempRoot "bad.map"
    Set-Content -LiteralPath $badMap -Encoding ascii -Value @(
        "application/samples/libsamples.a(smart_room.c.obj)"
        "application/samples/libsamples.a(device_runtime.c.obj)"
        "application/samples/libsamples.a(iotda_mqtt.c.obj)"
        "application/samples/libsamples.a(yocc_sensor_demo.c.obj)"
    )
    & $validator -MapPath $badMap -RequiredPatterns @(
        'smart_room\.c\.obj', 'device_runtime\.c\.obj', 'iotda_mqtt\.c\.obj'
    ) -ForbiddenPatterns @('yocc_sensor_demo\.c\.obj', 'smart_light_smoke\.c\.obj')
    if ($LASTEXITCODE -ne 51) { throw "Expected contaminated map exit 51, got $LASTEXITCODE." }
    Write-Host "LINK_MAP_GUARD_TEST PASS"
} finally {
    if ((Resolve-Path -LiteralPath $tempRoot -ErrorAction SilentlyContinue).ProviderPath -like
        ([IO.Path]::GetTempPath().TrimEnd('\') + '\ws63-map-test-*')) {
        Remove-Item -LiteralPath $tempRoot -Recurse -Force
    }
}
