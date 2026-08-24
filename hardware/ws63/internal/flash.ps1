param(
    [string]$DeviceConfig = (Join-Path (Split-Path $PSScriptRoot -Parent) "config\device.json"),
    [string]$Firmware,
    [string]$Port,
    [string]$BurnTool,
    [string]$EvidenceRoot = (Join-Path (Split-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) -Parent) ".local\ws63\evidence\hil"),
    [switch]$PreflightOnly,
    [switch]$SkipSerialVerify,
    [switch]$NoPopup,
    [string]$ConfirmationToken
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$ExitCodes = @{
    Success = 0
    UserCancelled = 10
    PreflightFailed = 20
    FlashFailed = 30
    ReadyTimeout = 40
}

function Resolve-RequiredFile {
    param([string]$LiteralPath, [string]$Label)
    if ([string]::IsNullOrWhiteSpace($LiteralPath)) { throw "$Label path is empty." }
    $resolved = Resolve-Path -LiteralPath $LiteralPath -ErrorAction SilentlyContinue
    if (-not $resolved -or -not (Test-Path -LiteralPath $resolved.ProviderPath -PathType Leaf)) {
        throw "$Label not found: $LiteralPath"
    }
    $resolved.ProviderPath
}

function Get-SerialPortInfo {
    param([string]$TargetPort)
    $serialPorts = @(Get-CimInstance Win32_SerialPort -ErrorAction SilentlyContinue | Where-Object DeviceID -eq $TargetPort)
    if ($serialPorts.Count -gt 0) { return $serialPorts }

    # Win32_SerialPort can intermittently omit USB-UART devices during PnP enumeration.
    $escapedPort = [regex]::Escape($TargetPort)
    $pnpPorts = @(Get-CimInstance Win32_PnPEntity -ErrorAction Stop | Where-Object {
        $_.PNPClass -eq "Ports" -and $_.Status -eq "OK" -and $_.Name -match "\($escapedPort\)$"
    })
    @($pnpPorts | ForEach-Object {
        [pscustomobject]@{
            DeviceID = $TargetPort
            Name = $_.Name
            PNPDeviceID = $_.PNPDeviceID
        }
    })
}

function Test-SerialPortAvailable {
    param([string]$TargetPort, [int]$BaudRate)
    $serial = [System.IO.Ports.SerialPort]::new($TargetPort, $BaudRate)
    try { $serial.Open(); return $true }
    finally {
        if ($serial.IsOpen) { $serial.Close() }
        $serial.Dispose()
    }
}

function Show-ResetNotice {
    param([string]$TargetPort, [string]$FirmwarePath, [switch]$DisablePopup)
    for ($i = 0; $i -lt 3; $i++) {
        try { [Console]::Beep(1200, 160) } catch { }
        Start-Sleep -Milliseconds 100
    }
    Write-Host "[RESET] 烧录工具开始连接后，请按下并释放开发板 RESET 键。" -ForegroundColor Yellow
    if ($DisablePopup) { return }
    try {
        Add-Type -AssemblyName System.Windows.Forms
        $message = "即将启动 WS63 烧录。`n`n端口：$TargetPort`n固件：$FirmwarePath`n`n点击确定后，在烧录工具开始连接时按下并释放 RESET。"
        [System.Windows.Forms.MessageBox]::Show(
            $message, "WS63 需要手动 RESET",
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Warning
        ) | Out-Null
    } catch {
        Write-Warning "无法显示桌面提醒，继续使用终端提示：$($_.Exception.Message)"
    }
}

function Show-PostFlashResetNotice {
    param([string]$TargetPort, [switch]$DisablePopup)
    for ($i = 0; $i -lt 3; $i++) {
        try { [Console]::Beep(1500, 180) } catch { }
        Start-Sleep -Milliseconds 100
    }
    Write-Host "[RESET] 烧录已成功，串口监听已就绪。现在请按下并释放开发板 RESET 键。" -ForegroundColor Yellow
    if ($DisablePopup) {
        Read-Host "串口监听已打开；按下并释放 RESET 后，按 Enter 继续等待启动标志" | Out-Null
        return
    }
    try {
        Add-Type -AssemblyName System.Windows.Forms
        $message = "WS63 固件已经烧录成功，串口 $TargetPort 已打开。`n`n请现在按下并释放开发板 RESET 键，然后点击确定。`n脚本将继续等待固件启动标志。"
        [System.Windows.Forms.MessageBox]::Show(
            $message, "WS63 烧录成功，请复位开发板",
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Information
        ) | Out-Null
    } catch {
        Write-Warning "无法显示烧录后复位提醒：$($_.Exception.Message)"
        Read-Host "按下并释放 RESET 后，按 Enter 继续等待启动标志" | Out-Null
    }
}

function Wait-SerialMarker {
    param(
        [string]$TargetPort,
        [int]$BaudRate,
        [string]$Marker,
        [int]$TimeoutSeconds,
        [string]$LogPath,
        [switch]$PromptForReset,
        [switch]$DisablePopup
    )
    $serial = [System.IO.Ports.SerialPort]::new($TargetPort, $BaudRate)
    $serial.ReadTimeout = 500
    $writer = [System.IO.StreamWriter]::new($LogPath, $true, [System.Text.UTF8Encoding]::new($false))
    try {
        $serial.Open()
        if ($PromptForReset) {
            Show-PostFlashResetNotice $TargetPort -DisablePopup:$DisablePopup
        }
        $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
        while ([DateTime]::UtcNow -lt $deadline) {
            try {
                $line = $serial.ReadLine()
                $stamped = "[{0}] {1}" -f ([DateTimeOffset]::Now.ToString("o")), $line.TrimEnd("`r", "`n")
                Write-Host $stamped
                $writer.WriteLine($stamped)
                $writer.Flush()
                if ($line.Contains($Marker)) { return $true }
            } catch [System.TimeoutException] { }
        }
        return $false
    } finally {
        if ($serial.IsOpen) { $serial.Close() }
        $serial.Dispose()
        $writer.Dispose()
    }
}

function Write-JsonFile {
    param([object]$Value, [string]$Path)
    $json = $Value | ConvertTo-Json -Depth 10
    $lastError = $null
    for ($attempt = 1; $attempt -le 5; $attempt++) {
        try {
            [IO.File]::WriteAllText($Path, $json, [Text.UTF8Encoding]::new($false))
            return
        } catch {
            $lastError = $_
            Start-Sleep -Milliseconds (100 * $attempt)
        }
    }
    throw $lastError
}

function Update-RunStage {
    param(
        [string]$Stage,
        [string]$RunId,
        [string]$EvidenceDirectory,
        [string]$StatePath,
        [string]$LatestPath,
        [string]$Message = $null
    )
    $state = [ordered]@{
        schema_version = "1.0"
        run_id = $RunId
        stage = $Stage
        updated_at = [DateTimeOffset]::Now.ToString("o")
        evidence_dir = $EvidenceDirectory
        flash_log = Join-Path $EvidenceDirectory "flash.log"
        serial_log = Join-Path $EvidenceDirectory "serial.log"
        message = $Message
    }
    Write-JsonFile $state $StatePath
    try {
        Write-JsonFile $state $LatestPath
    } catch {
        # The convenience pointer may be read by another process. Per-run state remains authoritative.
        Write-Warning "Could not update latest-run.json; continuing with per-run state: $($_.Exception.Message)"
    }
}

$startedAt = [DateTimeOffset]::Now
$runId = "{0}-{1}" -f $startedAt.ToString("yyyyMMdd-HHmmss"), ([Guid]::NewGuid().ToString("N").Substring(0, 8))
$evidenceDir = Join-Path $EvidenceRoot $runId
New-Item -ItemType Directory -Path $evidenceDir -Force | Out-Null
$resultPath = Join-Path $evidenceDir "result.json"
$statePath = Join-Path $evidenceDir "state.json"
$latestRunPath = Join-Path $EvidenceRoot "latest-run.json"
$result = [ordered]@{
    schema_version = "1.0"
    run_id = $runId
    started_at = $startedAt.ToString("o")
    finished_at = $null
    result = "STARTED"
    device_id = $null
    port = $null
    firmware = $null
    firmware_sha256 = $null
    flash_exit_code = $null
    ready_detected = $false
    evidence_dir = $evidenceDir
    message = $null
}
Update-RunStage "PREFLIGHT_CHECK" $runId $evidenceDir $statePath $latestRunPath

try {
    $configPath = Resolve-RequiredFile $DeviceConfig "Device config"
    $config = Get-Content -LiteralPath $configPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $result.device_id = $config.device_id

    $targetPort = if ($Port) { $Port } else { [string]$config.serial.port }
    $targetFirmware = if ($Firmware) {
        $Firmware
    } elseif ($config.firmware.PSObject.Properties.Name -contains "path") {
        [string]$config.firmware.path
    } elseif ($env:WS63_SDK_ROOT -and $config.firmware.PSObject.Properties.Name -contains "relative_to_sdk") {
        Join-Path $env:WS63_SDK_ROOT ([string]$config.firmware.relative_to_sdk)
    } else {
        $null
    }
    $targetBurnTool = if ($BurnTool) {
        $BurnTool
    } elseif ($config.flash.PSObject.Properties.Name -contains "burn_tool") {
        [string]$config.flash.burn_tool
    } elseif ($config.flash.PSObject.Properties.Name -contains "burn_tool_env") {
        [Environment]::GetEnvironmentVariable([string]$config.flash.burn_tool_env)
    } else {
        $null
    }
    $result.port = $targetPort

    $firmwarePath = Resolve-RequiredFile $targetFirmware "Firmware"
    $burnToolPath = Resolve-RequiredFile $targetBurnTool "BurnToolCmd"
    $firmwareItem = Get-Item -LiteralPath $firmwarePath
    if ($firmwareItem.Extension -ne ".fwpkg") { throw "Firmware must use .fwpkg extension: $firmwarePath" }
    if ($firmwareItem.Length -le 0) { throw "Firmware is empty: $firmwarePath" }
    $firmwareHash = (Get-FileHash -LiteralPath $firmwarePath -Algorithm SHA256).Hash.ToLowerInvariant()
    $result.firmware = $firmwarePath
    $result.firmware_sha256 = $firmwareHash

    $portInfo = @(Get-SerialPortInfo $targetPort)
    if ($portInfo.Count -eq 0) { throw "Serial port is not currently present: $targetPort" }
    if ($config.serial.PSObject.Properties.Name -contains "expected_pnp_id_regex") {
        $expectedPnpIdRegex = [string]$config.serial.expected_pnp_id_regex
        if (-not [string]::IsNullOrWhiteSpace($expectedPnpIdRegex) -and
            [string]$portInfo[0].PNPDeviceID -notmatch $expectedPnpIdRegex) {
            throw "Serial port identity mismatch for $targetPort. PNPDeviceID: $($portInfo[0].PNPDeviceID)"
        }
    }
    try { [void](Test-SerialPortAvailable $targetPort ([int]$config.serial.baud_rate)) }
    catch { throw "Serial port cannot be opened (it may be occupied): $targetPort. $($_.Exception.Message)" }

    $manifest = [ordered]@{
        schema_version = "1.0"
        run_id = $runId
        device_id = $config.device_id
        profile_status = $config.profile_status
        board_vendor = $config.board_vendor
        board_model = $config.board_model
        chip = $config.chip
        port = $targetPort
        port_name = $portInfo[0].Name
        pnp_device_id = $portInfo[0].PNPDeviceID
        firmware = $firmwarePath
        firmware_bytes = $firmwareItem.Length
        firmware_last_write_time = $firmwareItem.LastWriteTime.ToString("o")
        firmware_sha256 = $firmwareHash
        burn_tool = $burnToolPath
        flash_baud_rate = [int]$config.flash.baud_rate
        serial_baud_rate = [int]$config.serial.baud_rate
        ready_marker = [string]$config.serial.ready_marker
        generated_at = [DateTimeOffset]::Now.ToString("o")
    }
    Write-JsonFile $manifest (Join-Path $evidenceDir "manifest.json")
    Copy-Item -LiteralPath $configPath -Destination (Join-Path $evidenceDir "device-config.json")
    Set-Content -LiteralPath (Join-Path $evidenceDir "firmware.sha256") -Encoding ascii -Value "$firmwareHash  $($firmwareItem.Name)"

    Write-Host ""
    Write-Host "===== WS63 烧录前确认 =====" -ForegroundColor Cyan
    Write-Host "设备编号：$($config.device_id)"
    Write-Host "开发板：$($config.board_vendor) $($config.board_model)"
    Write-Host "串口：$targetPort ($($portInfo[0].Name))"
    Write-Host "固件：$firmwarePath"
    Write-Host "大小：$($firmwareItem.Length) bytes"
    Write-Host "SHA-256：$firmwareHash"
    Write-Host "复位：人工按 RESET"
    Write-Host "证据目录：$evidenceDir"
    Write-Host "==========================="

    if ($PreflightOnly) {
        $result.result = "PREFLIGHT_OK"
        $result.message = "Preflight completed; no flash was attempted."
        Update-RunStage "PREFLIGHT_OK" $runId $evidenceDir $statePath $latestRunPath $result.message
        exit $ExitCodes.Success
    }

    $answer = if ($PSBoundParameters.ContainsKey("ConfirmationToken")) {
        $ConfirmationToken
    } else {
        Read-Host "确认设备和固件无误后输入大写 YES；其他输入取消"
    }
    if ($answer -cne "YES") {
        $result.result = "USER_CANCELLED"
        $result.message = "User did not provide the exact confirmation token YES."
        Write-Host "[cancelled] 未开始烧录。" -ForegroundColor Yellow
        exit $ExitCodes.UserCancelled
    }

    Update-RunStage "WAITING_FOR_DOWNLOAD_RESET" $runId $evidenceDir $statePath $latestRunPath `
        "Waiting for the user to acknowledge the pre-download RESET reminder."
    Show-ResetNotice $targetPort $firmwarePath -DisablePopup:$NoPopup
    $flashLog = Join-Path $evidenceDir "flash.log"
    $burnArgs = @("--burn", "-n", "ws63", "-m", "serial", $targetPort, "--baudRate", [string]$config.flash.baud_rate, "-f", $firmwarePath)
    Set-Content -LiteralPath (Join-Path $evidenceDir "flash-command.txt") -Encoding utf8 -Value ('"{0}" {1}' -f $burnToolPath, ($burnArgs -join " "))
    Update-RunStage "FLASHING" $runId $evidenceDir $statePath $latestRunPath `
        "BurnTool is running; inspect flash.log for download progress."
    & $burnToolPath @burnArgs 2>&1 | Tee-Object -FilePath $flashLog
    $flashExitCode = $LASTEXITCODE
    $result.flash_exit_code = $flashExitCode
    if ($flashExitCode -ne 0) {
        $result.result = "FLASH_FAILED"
        $result.message = "BurnToolCmd exited with code $flashExitCode."
        exit $ExitCodes.FlashFailed
    }
    Update-RunStage "FLASH_SUCCEEDED" $runId $evidenceDir $statePath $latestRunPath `
        "BurnTool succeeded; serial verification has not started yet."

    if ($SkipSerialVerify) {
        $result.result = "FLASH_SUCCESS_SERIAL_SKIPPED"
        $result.message = "Flash succeeded; serial verification was explicitly skipped."
        exit $ExitCodes.Success
    }

    Write-Host "[verify] 正在打开串口；打开后将弹出烧录完成复位提醒。" -ForegroundColor Yellow
    Start-Sleep -Seconds 2
    Update-RunStage "SERIAL_VERIFYING" $runId $evidenceDir $statePath $latestRunPath `
        "Serial port is opening; reset reminder will be shown after it is ready."
    $ready = Wait-SerialMarker $targetPort ([int]$config.serial.baud_rate) `
        ([string]$config.serial.ready_marker) ([int]$config.serial.ready_timeout_seconds) `
        (Join-Path $evidenceDir "serial.log") -PromptForReset -DisablePopup:$NoPopup
    $result.ready_detected = $ready
    if (-not $ready) {
        $result.result = "FLASH_SUCCESS_BUT_NO_READY"
        $result.message = "Flash succeeded but the ready marker was not observed before timeout."
        exit $ExitCodes.ReadyTimeout
    }

    $result.result = "FLASH_SUCCESS_AND_READY"
    $result.message = "Flash succeeded and the ready marker was observed."
    exit $ExitCodes.Success
} catch {
    $result.result = "PREFLIGHT_FAILED"
    $result.message = $_.Exception.Message
    Write-Host "[preflight failed] $($_.Exception.Message)" -ForegroundColor Red
    exit $ExitCodes.PreflightFailed
} finally {
    $result.finished_at = [DateTimeOffset]::Now.ToString("o")
    Write-JsonFile $result $resultPath
    Update-RunStage "FINISHED" $runId $evidenceDir $statePath $latestRunPath `
        "$($result.result): $($result.message)"
    Write-Host "[evidence] $evidenceDir"
}
