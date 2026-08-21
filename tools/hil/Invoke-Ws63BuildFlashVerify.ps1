param(
    [string]$SdkRoot = "E:\develop\xingshan\fbb_ws63\src",
    [string]$Python = "E:\develop\xingshan\tools\python\python.exe",
    [string]$Ccache = "E:\develop\xingshan\tools\cfbb\thirdparty\ccache\ccache.exe",
    [string]$Cmake = "E:\develop\xingshan\tools\python\Lib\site-packages\cmake\data\bin\cmake.exe",
    [string]$Ninja = "E:\develop\xingshan\tools\Windows\ninja\ninja.exe",
    [string]$ToolEnv = "E:\develop\xingshan\tools\Windows\cc_riscv32_win_env",
    [string]$Target = "ws63-liteos-app",
    [int]$Jobs = 1,
    [switch]$Clean,
    [string]$Firmware = "E:\develop\xingshan\fbb_ws63\src\output\ws63\fwpkg\ws63-liteos-app\ws63-liteos-app_all.fwpkg",
    [string]$DeviceConfig = (Join-Path $PSScriptRoot "devices\A01.json"),
    [string]$Port,
    [switch]$BuildOnly,
    [switch]$NoPopup
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Resolve-RequiredFile([string]$LiteralPath, [string]$Label) {
    $resolved = Resolve-Path -LiteralPath $LiteralPath -ErrorAction SilentlyContinue
    if (-not $resolved -or -not (Test-Path -LiteralPath $resolved.ProviderPath -PathType Leaf)) {
        throw "$Label not found: $LiteralPath"
    }
    $resolved.ProviderPath
}

$sdkPath = Resolve-Path -LiteralPath $SdkRoot -ErrorAction SilentlyContinue
if (-not $sdkPath) { throw "SDK root not found: $SdkRoot" }
$pythonPath = Resolve-RequiredFile $Python "Python"
$ccachePath = Resolve-RequiredFile $Ccache "ccache"
$cmakePath = Resolve-RequiredFile $Cmake "CMake"
$ninjaPath = Resolve-RequiredFile $Ninja "Ninja"
$toolEnvPath = Resolve-Path -LiteralPath $ToolEnv -ErrorAction SilentlyContinue
if (-not $toolEnvPath -or -not (Test-Path -LiteralPath $toolEnvPath.ProviderPath -PathType Container)) {
    throw "Toolchain runtime directory not found: $ToolEnv"
}
$buildEntry = Resolve-RequiredFile (Join-Path $sdkPath.ProviderPath "build.py") "WS63 build entry"
$repoRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$buildRunId = "{0}-{1}" -f ([DateTimeOffset]::Now.ToString("yyyyMMdd-HHmmss")), ([Guid]::NewGuid().ToString("N").Substring(0, 8))
$buildEvidence = Join-Path $repoRoot "evidence\build\$buildRunId"
New-Item -ItemType Directory -Path $buildEvidence -Force | Out-Null
$buildLog = Join-Path $buildEvidence "build.log"
$buildResultPath = Join-Path $buildEvidence "result.json"
$buildArgs = @("build.py", $Target)
if ($Clean) { $buildArgs += "-c" }
$buildArgs += "-j$Jobs"
$startedAt = [DateTimeOffset]::Now

$result = [ordered]@{
    schema_version = "1.0"
    run_id = $buildRunId
    started_at = $startedAt.ToString("o")
    finished_at = $null
    result = "STARTED"
    sdk_root = $sdkPath.ProviderPath
    target = $Target
    command = ('"{0}" {1}' -f $pythonPath, ($buildArgs -join " "))
    ccache = $ccachePath
    cmake = $cmakePath
    ninja = $ninjaPath
    tool_env = $toolEnvPath.ProviderPath
    firmware = $Firmware
    firmware_sha256 = $null
    build_exit_code = $null
    message = $null
}

try {
    Set-Content -LiteralPath (Join-Path $buildEvidence "build-command.txt") -Encoding utf8 -Value $result.command
    $originalPath = $env:PATH
    try {
        $pythonDir = Split-Path $pythonPath -Parent
        $env:PATH = @(
            (Split-Path $ccachePath -Parent)
            $toolEnvPath.ProviderPath
            (Split-Path $cmakePath -Parent)
            (Split-Path $ninjaPath -Parent)
            $pythonDir
            (Join-Path $pythonDir "Scripts")
            (Join-Path $env:SystemRoot "System32")
            $env:SystemRoot
        ) -join ";"
        Push-Location $sdkPath.ProviderPath
        try {
            & $pythonPath @buildArgs 2>&1 | Tee-Object -FilePath $buildLog
            $result.build_exit_code = $LASTEXITCODE
        } finally {
            Pop-Location
        }
    } finally {
        $env:PATH = $originalPath
    }
    if ($result.build_exit_code -ne 0) {
        $result.result = "BUILD_FAILED"
        $result.message = "WS63 build exited with code $($result.build_exit_code)."
        exit 50
    }

    $firmwarePath = Resolve-RequiredFile $Firmware "Built firmware"
    $firmwareItem = Get-Item -LiteralPath $firmwarePath
    if ($firmwareItem.LastWriteTimeUtc -lt $startedAt.UtcDateTime.AddSeconds(-2)) {
        throw "Firmware timestamp predates this build; refusing to flash a stale package: $firmwarePath"
    }
    $result.firmware = $firmwarePath
    $result.firmware_sha256 = (Get-FileHash -LiteralPath $firmwarePath -Algorithm SHA256).Hash.ToLowerInvariant()
    $result.result = "BUILD_SUCCESS"
    $result.message = "Build succeeded and a fresh firmware package was found."

    if ($BuildOnly) { exit 0 }

    $flashScript = Resolve-RequiredFile (Join-Path $PSScriptRoot "Invoke-Ws63FlashVerify.ps1") "Flash verifier"
    $flashArgs = @("-DeviceConfig", $DeviceConfig, "-Firmware", $firmwarePath)
    if ($Port) { $flashArgs += @("-Port", $Port) }
    if ($NoPopup) { $flashArgs += "-NoPopup" }
    & $flashScript @flashArgs
    exit $LASTEXITCODE
} catch {
    $result.result = if ($result.result -eq "STARTED") { "BUILD_PREFLIGHT_FAILED" } else { $result.result }
    $result.message = $_.Exception.Message
    Write-Host "[build failed] $($_.Exception.Message)" -ForegroundColor Red
    exit 50
} finally {
    $result.finished_at = [DateTimeOffset]::Now.ToString("o")
    $result | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $buildResultPath -Encoding utf8
    Write-Host "[build evidence] $buildEvidence"
}
