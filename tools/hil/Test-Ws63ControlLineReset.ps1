param(
    [string]$DeviceConfig = (Join-Path $PSScriptRoot "devices\A01.json"),
    [string]$Port,
    [int]$ObserveSeconds = 5,
    [switch]$VerboseSerial,
    [string]$EvidenceRoot = (Join-Path (Split-Path $PSScriptRoot -Parent | Split-Path -Parent) "evidence\hil-reset-probe")
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Write-JsonFile {
    param([object]$Value, [string]$Path)
    $Value | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $Path -Encoding utf8
}

function Read-UntilDeadline {
    param(
        [System.IO.Ports.SerialPort]$Serial,
        [DateTime]$Deadline,
        [string]$Marker,
        [System.IO.StreamWriter]$Writer,
        [switch]$EchoSerial
    )

    $detected = $false
    $rollingText = ""
    while ([DateTime]::UtcNow -lt $Deadline) {
        $chunk = $Serial.ReadExisting()
        if (-not [string]::IsNullOrEmpty($chunk)) {
            $stamped = "[{0}] {1}" -f ([DateTimeOffset]::Now.ToString("o")), $chunk
            $Writer.Write($stamped)
            $Writer.Flush()
            if ($EchoSerial) { Write-Host $chunk -NoNewline }
            $rollingText = ($rollingText + $chunk)
            if ($rollingText.Length -gt 4096) { $rollingText = $rollingText.Substring($rollingText.Length - 4096) }
            if ($rollingText.Contains($Marker) -or $rollingText.Contains("boot.")) { $detected = $true }
        }
        Start-Sleep -Milliseconds 50
    }
    $detected
}

$config = Get-Content -LiteralPath $DeviceConfig -Raw | ConvertFrom-Json
$targetPort = if ($Port) { $Port } else { [string]$config.serial.port }
$baudRate = [int]$config.serial.baud_rate
$marker = [string]$config.serial.ready_marker
$runId = "{0}-{1}" -f ([DateTimeOffset]::Now.ToString("yyyyMMdd-HHmmss")), ([Guid]::NewGuid().ToString("N").Substring(0, 8))
$evidenceDir = Join-Path $EvidenceRoot $runId
New-Item -ItemType Directory -Path $evidenceDir -Force | Out-Null
$logPath = Join-Path $evidenceDir "serial.log"
$resultPath = Join-Path $evidenceDir "result.json"

$sequences = @(
    [pscustomobject]@{ name = "dtr"; dtr = $true;  rts = $false },
    [pscustomobject]@{ name = "rts"; dtr = $false; rts = $true  },
    [pscustomobject]@{ name = "dtr_rts"; dtr = $true; rts = $true }
)
$attempts = @()
$writer = [System.IO.StreamWriter]::new($logPath, $false, [System.Text.UTF8Encoding]::new($false))
try {
    foreach ($sequence in $sequences) {
        Write-Host "[probe] $($sequence.name): pulse 250 ms, then observe $ObserveSeconds s"
        $serial = [System.IO.Ports.SerialPort]::new($targetPort, $baudRate)
        $serial.ReadTimeout = 200
        try {
            $serial.DtrEnable = $false
            $serial.RtsEnable = $false
            $serial.Open()
            Start-Sleep -Milliseconds 300
            $serial.DiscardInBuffer()
            $serial.DtrEnable = $sequence.dtr
            $serial.RtsEnable = $sequence.rts
            Start-Sleep -Milliseconds 250
            $serial.DtrEnable = $false
            $serial.RtsEnable = $false
            $detected = Read-UntilDeadline $serial ([DateTime]::UtcNow.AddSeconds($ObserveSeconds)) $marker $writer -EchoSerial:$VerboseSerial
            $attempts += [pscustomobject]@{ sequence = $sequence.name; restart_marker_detected = $detected; error = $null }
        } catch {
            $attempts += [pscustomobject]@{ sequence = $sequence.name; restart_marker_detected = $false; error = $_.Exception.Message }
        } finally {
            if ($serial.IsOpen) { $serial.Close() }
            $serial.Dispose()
        }
    }
} finally {
    $writer.Dispose()
}

$resetDetected = @($attempts | Where-Object restart_marker_detected).Count -gt 0
$result = [ordered]@{
    schema_version = "1.0"
    run_id = $runId
    device_id = $config.device_id
    port = $targetPort
    baud_rate = $baudRate
    marker = $marker
    result = if ($resetDetected) { "CONTROL_LINE_RESET_DETECTED" } else { "NO_CONTROL_LINE_RESET_DETECTED" }
    attempts = $attempts
    generated_at = [DateTimeOffset]::Now.ToString("o")
    evidence_dir = $evidenceDir
}
Write-JsonFile $result $resultPath
Write-Host "[result] $($result.result)"
Write-Host "[evidence] $evidenceDir"
if ($resetDetected) { exit 0 }
exit 60
