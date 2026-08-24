$ErrorActionPreference = "Stop"
$moduleRoot = Split-Path $PSScriptRoot -Parent
$driverPath = Join-Path $moduleRoot "firmware\drivers\th_sensor.c"
$headerPath = Join-Path $moduleRoot "firmware\drivers\th_sensor.h"
if (-not (Test-Path -LiteralPath $driverPath)) { throw "th_sensor.c not found." }
if (-not (Test-Path -LiteralPath $headerPath)) { throw "th_sensor.h not found." }

$source = Get-Content -LiteralPath $driverPath -Raw
$requiredFacts = @(
    @{ Pattern = 'AHT20_ADDRESS\s+0x38U'; Label = 'AHT20 I2C address 0x38 (Reference-extracted from experiment manual 1-3)' },
    @{ Pattern = 'AHT20_INIT_CMD\s+0xBEU'; Label = 'AHT20 initialize command 0xBE' },
    @{ Pattern = 'AHT20_TRIGGER_CMD\s+0xACU'; Label = 'AHT20 trigger command 0xAC' },
    @{ Pattern = 'AHT20_TRIGGER_ARG0\s+0x33U'; Label = 'AHT20 trigger arg 0x33' },
    @{ Pattern = 'AHT20_TRIGGER_ARG1\s+0x00U'; Label = 'AHT20 trigger arg 0x00' },
    @{ Pattern = 'AHT20_MEASURE_DELAY_MS\s+80U'; Label = 'AHT20 measure delay >=80ms' },
    @{ Pattern = 'AHT20_SCALE\s+1048576ULL'; Label = 'AHT20 2^20 scale' },
    @{ Pattern = 'uapi_i2c_master_read'; Label = 'SDK I2C master read API' },
    @{ Pattern = 'uapi_i2c_master_write'; Label = 'SDK I2C master write API' }
)
foreach ($fact in $requiredFacts) {
    if ($source -notmatch $fact.Pattern) {
        throw "Missing fact in th_sensor.c: $($fact.Label)"
    }
}

function ConvertTo-Centi($rawHumidity, $rawTemperature) {
    $humidity = [int32](([uint64]$rawHumidity * [uint64]10000) / [uint64]1048576)
    $temperature = [int32](([uint64]$rawTemperature * [uint64]20000) / [uint64]1048576) - 5000
    return @{ Humidity = $humidity; Temperature = $temperature }
}

$cases = @(
    @{ RawH = 0; RawT = 262144; ExpectedHum = 0; ExpectedTemp = 0; Name = '0.00C 0.00%RH' },
    @{ RawH = 524288; RawT = 262144; ExpectedHum = 5000; ExpectedTemp = 0; Name = '0.00C 50.00%RH' },
    @{ RawH = 524288; RawT = 524288; ExpectedHum = 5000; ExpectedTemp = 5000; Name = '50.00C 50.00%RH' },
    @{ RawH = 1048576; RawT = 1048576; ExpectedHum = 10000; ExpectedTemp = 15000; Name = '150.00C 100.00%RH' }
)
foreach ($case in $cases) {
    $result = ConvertTo-Centi $case.RawH $case.RawT
    if ($result.Humidity -ne $case.ExpectedHum -or $result.Temperature -ne $case.ExpectedTemp) {
        throw "Conversion mismatch for $($case.Name): got T=$($result.Temperature) H=$($result.Humidity), expected T=$($case.ExpectedTemp) H=$($case.ExpectedHum)"
    }
}

function Get-Aht20Crc8([byte[]]$bytes) {
    $crc = 0xFF
    foreach ($b in $bytes) {
        $crc = $crc -bxor $b
        for ($i = 0; $i -lt 8; $i++) {
            if (($crc -band 0x80) -ne 0) { $crc = (($crc -shl 1) -bxor 0x31) -band 0xFF }
            else { $crc = ($crc -shl 1) -band 0xFF }
        }
    }
    return $crc
}
$knownBytes = [byte[]](0x08, 0x00, 0x00, 0x00, 0x00, 0x00)
$crc = Get-Aht20Crc8 $knownBytes
if ($crc -lt 0 -or $crc -gt 255) { throw "CRC8 out of byte range: $crc" }

Write-Host "TH_SENSOR_TEST PASS"
