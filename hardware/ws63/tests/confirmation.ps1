# Tests the exact confirmation gate without a real serial port or BurnTool.
$ErrorActionPreference = "Stop"
$moduleRoot = Split-Path $PSScriptRoot -Parent
$script = Join-Path $moduleRoot "internal\flash.ps1"
$tempRoot = Join-Path ([IO.Path]::GetTempPath()) ("ws63-hil-test-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tempRoot | Out-Null
try {
    $scriptText = Get-Content -LiteralPath $script -Raw -Encoding UTF8
    $scriptText = $scriptText.Replace(
        '@(Get-CimInstance Win32_SerialPort -ErrorAction SilentlyContinue | Where-Object DeviceID -eq $TargetPort)',
        '@([pscustomobject]@{ DeviceID = $TargetPort; Name = "TEST SERIAL"; PNPDeviceID = "TEST\\VID_0000&PID_0000" })'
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
        serial = @{ port = "COM_TEST"; baud_rate = 115200; ready_marker = "READY"; ready_timeout_seconds = 1 }
        flash = @{ baud_rate = 115200; reset_mode = "manual"; burn_tool = $burnTool }
        firmware = @{ path = $firmware; source_status = "TEST" }
    }
    $configPath = Join-Path $tempRoot "device.json"
    $config | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $configPath -Encoding utf8
    $evidence = Join-Path $tempRoot "evidence"

    & $testScript -DeviceConfig $configPath -EvidenceRoot $evidence -NoPopup -ConfirmationToken "yes"
    if ($LASTEXITCODE -ne 10) { throw "Expected exit code 10, got $LASTEXITCODE" }
    $resultFile = Get-ChildItem -LiteralPath $evidence -Recurse -Filter result.json | Select-Object -First 1
    $result = Get-Content -LiteralPath $resultFile.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($result.result -ne "USER_CANCELLED") { throw "Expected USER_CANCELLED, got $($result.result)" }
    if (Test-Path -LiteralPath (Join-Path $resultFile.Directory.FullName "flash-command.txt")) {
        throw "Flash command was generated despite cancellation."
    }
    Write-Host "CONFIRMATION_GATE_TEST PASS"
} finally {
    if ((Resolve-Path -LiteralPath $tempRoot -ErrorAction SilentlyContinue).ProviderPath -like ([IO.Path]::GetTempPath().TrimEnd('\') + '\ws63-hil-test-*')) {
        Remove-Item -LiteralPath $tempRoot -Recurse -Force
    }
}
