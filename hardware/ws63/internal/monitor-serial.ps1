param(
    [string]$DeviceConfig = (Join-Path (Split-Path $PSScriptRoot -Parent) "config\device.json"),
    [string]$Port,
    [int]$DurationSeconds = 120,
    [string]$EvidenceRoot = (Join-Path (Split-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) -Parent) ".local\ws63\evidence\serial"),
    [string[]]$SuccessPattern = @("IOTDA_MQTT_CONNECTED", "IOTDA_PUBLISHED"),
    [string[]]$FailurePattern = @(
        "IOTDA_MQTT_CONNECT_FAILED",
        "mbedtls_ssl_handshake returned",
        "error initializing client_mutex",
        "Hard Fault"
    ),
    [switch]$StopOnSuccess,
    [bool]$StopOnFailure = $true,
    [switch]$PromptReset,
    [switch]$NoPopup
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Write-JsonFile([object]$Value, [string]$Path) {
    $json = $Value | ConvertTo-Json -Depth 8
    $lastError = $null
    for ($attempt = 1; $attempt -le 5; $attempt++) {
        try {
            [IO.File]::WriteAllText($Path, $json, [Text.UTF8Encoding]::new($false))
            return
        } catch {
            $lastError = $_
            Start-Sleep -Milliseconds (50 * $attempt)
        }
    }
    throw $lastError
}

function Test-AnyPattern([string]$Line, [string[]]$Patterns) {
    foreach ($pattern in $Patterns) {
        if ($Line.Contains($pattern)) { return $pattern }
    }
    return $null
}

function Show-ResetNotice([string]$TargetPort, [switch]$DisablePopup) {
    for ($i = 0; $i -lt 3; $i++) {
        try { [Console]::Beep(1500, 180) } catch { }
        Start-Sleep -Milliseconds 100
    }
    try { [System.Media.SystemSounds]::Exclamation.Play() } catch { }
    Write-Host "[RESET] 串口 $TargetPort 监听已就绪。现在请按下并释放开发板 RESET 键。" -ForegroundColor Yellow
    if ($DisablePopup) {
        Read-Host "按下并释放 RESET 后，按 Enter 开始读取启动日志" | Out-Null
        return
    }
    try {
        Add-Type -AssemblyName System.Windows.Forms
        [System.Windows.Forms.MessageBox]::Show(
            "串口 $TargetPort 监听已就绪。`n`n请现在按下并释放开发板 RESET 键，然后点击确定。",
            "WS63 启动验收，请复位开发板",
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Information
        ) | Out-Null
    } catch {
        Write-Warning "无法显示 RESET 桌面提醒：$($_.Exception.Message)"
        Read-Host "按下并释放 RESET 后，按 Enter 开始读取启动日志" | Out-Null
    }
}

if ($DurationSeconds -le 0) { throw "DurationSeconds must be greater than zero." }
$configPath = (Resolve-Path -LiteralPath $DeviceConfig -ErrorAction Stop).ProviderPath
$config = Get-Content -LiteralPath $configPath -Raw -Encoding UTF8 | ConvertFrom-Json
$targetPort = if ($Port) { $Port } else { [string]$config.serial.port }
$baudRate = [int]$config.serial.baud_rate
$startedAt = [DateTimeOffset]::Now
$runId = "{0}-{1}" -f $startedAt.ToString("yyyyMMdd-HHmmss"), ([Guid]::NewGuid().ToString("N").Substring(0, 8))
$evidenceDir = Join-Path $EvidenceRoot $runId
New-Item -ItemType Directory -Path $evidenceDir -Force | Out-Null
$logPath = Join-Path $evidenceDir "serial.log"
$statePath = Join-Path $evidenceDir "state.json"
$latestPath = Join-Path $EvidenceRoot "latest-run.json"
$state = [ordered]@{
    schema_version = "1.0"
    run_id = $runId
    stage = "STARTING"
    started_at = $startedAt.ToString("o")
    updated_at = $startedAt.ToString("o")
    finished_at = $null
    process_id = $PID
    port = $targetPort
    baud_rate = $baudRate
    duration_seconds = $DurationSeconds
    evidence_dir = $evidenceDir
    serial_log = $logPath
    classification = $null
    matched_pattern = $null
    last_line = $null
    message = "Opening serial port."
}

function Save-State {
    $state.updated_at = [DateTimeOffset]::Now.ToString("o")
    Write-JsonFile $state $statePath
    Write-JsonFile $state $latestPath
}

Save-State
$serial = [System.IO.Ports.SerialPort]::new($targetPort, $baudRate)
$serial.ReadTimeout = 250
$writer = [System.IO.StreamWriter]::new($logPath, $true, [System.Text.UTF8Encoding]::new($false))
$exitCode = 0
try {
    $serial.Open()
    $state.stage = "RUNNING"
    $state.message = "Serial capture is active. Poll serial.log or state.json while this process runs."
    Save-State
    Write-Host "SERIAL_MONITOR_OPEN,$targetPort,$baudRate,$runId"
    if ($PromptReset) { Show-ResetNotice $targetPort -DisablePopup:$NoPopup }
    $deadline = [DateTime]::UtcNow.AddSeconds($DurationSeconds)
    while ([DateTime]::UtcNow -lt $deadline) {
        try {
            $line = $serial.ReadLine().TrimEnd("`r", "`n")
            $stamped = "[{0}] {1}" -f ([DateTimeOffset]::Now.ToString("o")), $line
            $writer.WriteLine($stamped)
            $writer.Flush()
            Write-Host $stamped
            $state.last_line = $line

            $failure = Test-AnyPattern $line $FailurePattern
            if ($failure) {
                $state.classification = "FAILURE"
                $state.matched_pattern = $failure
                $state.message = "Failure marker observed."
                Save-State
                if ($StopOnFailure) {
                    $state.stage = "FAILED"
                    $exitCode = 2
                    break
                }
            }

            $success = Test-AnyPattern $line $SuccessPattern
            if ($success) {
                $state.classification = "SUCCESS"
                $state.matched_pattern = $success
                $state.message = "Success marker observed."
                Save-State
                if ($StopOnSuccess) {
                    $state.stage = "SUCCEEDED"
                    break
                }
            }
        } catch [System.TimeoutException] { }
    }
    if ($state.stage -eq "RUNNING") {
        $state.stage = "COMPLETED"
        $state.message = "Monitoring duration elapsed."
    }
} catch {
    $state.stage = "ERROR"
    $state.classification = "ERROR"
    $state.message = $_.Exception.Message
    $exitCode = 3
    Write-Host "[serial monitor failed] $($_.Exception.Message)" -ForegroundColor Red
} finally {
    if ($serial.IsOpen) { $serial.Close() }
    $serial.Dispose()
    $writer.Dispose()
    $state.finished_at = [DateTimeOffset]::Now.ToString("o")
    Save-State
    Write-Host "SERIAL_MONITOR_FINISHED,$($state.stage),$evidenceDir"
}
exit $exitCode
