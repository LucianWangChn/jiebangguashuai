# Tests the Win32_PnPEntity fallback used when Win32_SerialPort omits a USB-UART.
$ErrorActionPreference = "Stop"
$moduleRoot = Split-Path $PSScriptRoot -Parent
$script = Join-Path $moduleRoot "internal\flash.ps1"
$tempRoot = Join-Path ([IO.Path]::GetTempPath()) ("ws63-pnp-test-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tempRoot | Out-Null
try {
    $scriptText = Get-Content -LiteralPath $script -Raw -Encoding UTF8
    $scriptText = $scriptText.Replace(
        '@(Get-CimInstance Win32_SerialPort -ErrorAction SilentlyContinue | Where-Object DeviceID -eq $TargetPort)',
        '@()'
    )
    $scriptText = $scriptText.Replace(
        '@(Get-CimInstance Win32_PnPEntity -ErrorAction Stop | Where-Object {',
        '@([pscustomobject]@{ Name = "USB-SERIAL CH340K (COM3)"; PNPClass = "Ports"; Status = "OK"; PNPDeviceID = "USB\VID_1A86&PID_7522\TEST" } | Where-Object {'
    )
    $scriptText = $scriptText.Replace(
        'try { $serial.Open(); return $true }',
        'try { return $true }'
    )
    $testScript = Join-Path $tempRoot "Invoke-Ws63FlashVerify.test.ps1"
    Set-Content -LiteralPath $testScript -Encoding utf8 -Value $scriptText

    $firmware = Join-Path $tempRoot "test.fwpkg"
    [IO.File]::WriteAllBytes($firmware, [byte[]](1,2,3,4))
    $burnTool = Join-Path $tempRoot "BurnToolCmd.exe"
    [IO.File]::WriteAllBytes($burnTool, [byte[]](1))
    $config = @{
        schema_version = "1.0"; profile_status = "TEST"; device_id = "A01-TEST"
        board_vendor = "TEST"; board_model = "TEST"; chip = "ws63"
        serial = @{
            port = "COM3"; baud_rate = 115200; ready_marker = "YOCC_BOOT"; ready_timeout_seconds = 1
            expected_pnp_id_regex = '^USB\\VID_1A86&PID_7522\\'
        }
        flash = @{ baud_rate = 115200; reset_mode = "manual"; burn_tool = $burnTool }
        firmware = @{ path = $firmware; source_status = "TEST" }
    }
    $configPath = Join-Path $tempRoot "device.json"
    $config | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $configPath -Encoding utf8
    $evidence = Join-Path $tempRoot "evidence"

    & $testScript -DeviceConfig $configPath -EvidenceRoot $evidence -PreflightOnly -NoPopup
    if ($LASTEXITCODE -ne 0) { throw "Expected exit code 0, got $LASTEXITCODE" }
    $resultFile = Get-ChildItem -LiteralPath $evidence -Recurse -Filter result.json | Select-Object -First 1
    $result = Get-Content -LiteralPath $resultFile.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($result.result -ne "PREFLIGHT_OK") { throw "Expected PREFLIGHT_OK, got $($result.result)" }
    Write-Host "PNP_FALLBACK_TEST PASS"
} finally {
    if ((Resolve-Path -LiteralPath $tempRoot -ErrorAction SilentlyContinue).ProviderPath -like ([IO.Path]::GetTempPath().TrimEnd('\') + '\ws63-pnp-test-*')) {
        Remove-Item -LiteralPath $tempRoot -Recurse -Force
    }
}
