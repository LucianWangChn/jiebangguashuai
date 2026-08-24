param(
    [string]$SdkRoot = $env:WS63_SDK_ROOT,
    [string]$Python = $env:WS63_PYTHON,
    [string]$Ccache = $env:WS63_CCACHE,
    [string]$Cmake = $env:WS63_CMAKE,
    [string]$Ninja = $env:WS63_NINJA,
    [string]$ToolEnv = $env:WS63_TOOL_ENV,
    [string]$Target = "ws63-liteos-app",
    [int]$Jobs = 1,
    [switch]$Clean,
    [ValidateSet("ROOM_NODE", "ENV_NODE")]
    [string]$Profile = "ROOM_NODE",
    [string]$Firmware,
    [string]$DeviceConfig = (Join-Path (Split-Path $PSScriptRoot -Parent) "config\device.json"),
    [string]$Port,
    [switch]$BuildOnly,
    [switch]$NoPopup
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($SdkRoot)) {
    throw "SDK root is required. Use the workflow environment config, pass -SdkRoot, or set WS63_SDK_ROOT."
}

function Resolve-RequiredFile([string]$LiteralPath, [string]$Label) {
    if ([string]::IsNullOrWhiteSpace($LiteralPath)) { throw "$Label path is empty." }
    $resolved = Resolve-Path -LiteralPath $LiteralPath -ErrorAction SilentlyContinue
    if (-not $resolved -or -not (Test-Path -LiteralPath $resolved.ProviderPath -PathType Leaf)) {
        throw "$Label not found: $LiteralPath"
    }
    $resolved.ProviderPath
}

$sdkPath = Resolve-Path -LiteralPath $SdkRoot -ErrorAction SilentlyContinue
if (-not $sdkPath) { throw "SDK root not found: $SdkRoot" }
if ([string]::IsNullOrWhiteSpace($Firmware)) {
    $Firmware = Join-Path $sdkPath.ProviderPath "output\ws63\fwpkg\$Target\${Target}_all.fwpkg"
}
$pythonPath = Resolve-RequiredFile $Python "Python"
$ccachePath = Resolve-RequiredFile $Ccache "ccache"
$cmakePath = Resolve-RequiredFile $Cmake "CMake"
$ninjaPath = Resolve-RequiredFile $Ninja "Ninja"
$toolEnvPath = Resolve-Path -LiteralPath $ToolEnv -ErrorAction SilentlyContinue
if (-not $toolEnvPath -or -not (Test-Path -LiteralPath $toolEnvPath.ProviderPath -PathType Container)) {
    throw "Toolchain runtime directory not found: $ToolEnv"
}
$buildEntry = Resolve-RequiredFile (Join-Path $sdkPath.ProviderPath "build.py") "WS63 build entry"
$repoRoot = Split-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) -Parent
$mapValidator = Resolve-RequiredFile (Join-Path $PSScriptRoot "validate-link-map.ps1") "Link map validator"
$buildRunId = "{0}-{1}" -f ([DateTimeOffset]::Now.ToString("yyyyMMdd-HHmmss")), ([Guid]::NewGuid().ToString("N").Substring(0, 8))
$buildEvidence = Join-Path $repoRoot ".local\ws63\evidence\build\$Profile-$buildRunId"
New-Item -ItemType Directory -Path $buildEvidence -Force | Out-Null
$buildLog = Join-Path $buildEvidence "build.log"
$buildResultPath = Join-Path $buildEvidence "result.json"
$sampleArchive = Join-Path $sdkPath.ProviderPath "output\ws63\acore\$Target\application\samples\libsamples.a"
$targetOutput = Join-Path $sdkPath.ProviderPath "output\ws63\acore\$Target"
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
    profile = $Profile
    command = ('"{0}" {1}' -f $pythonPath, ($buildArgs -join " "))
    ccache = $ccachePath
    cmake = $cmakePath
    ninja = $ninjaPath
    tool_env = $toolEnvPath.ProviderPath
    firmware = $Firmware
    firmware_sha256 = $null
    firmware_evidence = $null
    sample_archive = $sampleArchive
    stale_sample_archive_removed = $false
    map_validation = $null
    size_tool = $null
    memory_report = $null
    build_exit_code = $null
    message = $null
}

try {
    Set-Content -LiteralPath (Join-Path $buildEvidence "build-command.txt") -Encoding utf8 -Value $result.command
    # This SDK's archive rule can retain members from a previously selected sample.
    # Removing only the generated archive forces Ninja to recreate it from the current build graph.
    if (Test-Path -LiteralPath $sampleArchive -PathType Leaf) {
        Remove-Item -LiteralPath $sampleArchive -Force
        $result.stale_sample_archive_removed = $true
        Write-Host "[build] Removed generated sample archive to prevent stale sample objects: $sampleArchive"
    }
    $sizeTool = Get-ChildItem (Join-Path $sdkPath.ProviderPath "tools\bin\compiler\riscv") `
        -Recurse -File -Filter "riscv32-linux-musl-size.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($sizeTool) { $result.size_tool = $sizeTool.FullName }
    $originalPath = $env:PATH
    try {
        $pythonDir = Split-Path $pythonPath -Parent
        $env:PATH = @(
            (Split-Path $ccachePath -Parent)
            $(if ($sizeTool) { $sizeTool.DirectoryName })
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
            # Windows PowerShell 5 wraps native stderr as ErrorRecord objects. The SDK emits
            # normal CMake progress on stderr, so keep those records non-terminating and use
            # the native exit code as the build result under both powershell.exe and pwsh.
            $nativeBuildExitCode = $null
            $buildErrorActionPreference = $ErrorActionPreference
            try {
                $ErrorActionPreference = "Continue"
                & $pythonPath @buildArgs 2>&1 | Tee-Object -FilePath $buildLog
                $nativeBuildExitCode = $LASTEXITCODE
            } finally {
                $ErrorActionPreference = $buildErrorActionPreference
            }
            $result.build_exit_code = $nativeBuildExitCode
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
    $firmwareEvidence = Join-Path $buildEvidence ("{0}-{1}.fwpkg" -f $Target, $Profile.ToLowerInvariant())
    Copy-Item -LiteralPath $firmwarePath -Destination $firmwareEvidence
    $result.firmware_evidence = $firmwareEvidence
    $memorySource = Resolve-RequiredFile (Join-Path $targetOutput "$Target.mem") "Memory report"
    $memoryEvidence = Join-Path $buildEvidence "memory-report.txt"
    Copy-Item -LiteralPath $memorySource -Destination $memoryEvidence
    $result.memory_report = $memoryEvidence
    $result.result = "BUILD_SUCCESS"
    $result.message = "Build succeeded and a fresh firmware package was found."

    $deviceConfigPath = Resolve-RequiredFile $DeviceConfig "Device config"
    $deviceConfigValue = Get-Content -LiteralPath $deviceConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $validation = $null
    if ($deviceConfigValue.PSObject.Properties.Name -contains "build_profiles" -and
        $deviceConfigValue.build_profiles.PSObject.Properties.Name -contains $Profile) {
        $validation = $deviceConfigValue.build_profiles.PSObject.Properties[$Profile].Value
    } elseif ($Profile -eq "ROOM_NODE" -and
        $deviceConfigValue.PSObject.Properties.Name -contains "build_validation") {
        $validation = $deviceConfigValue.build_validation
    }
    if ($null -ne $validation) {
        $mapPath = if ($validation.PSObject.Properties.Name -contains "map_path" -and
            -not [string]::IsNullOrWhiteSpace([string]$validation.map_path)) {
            [string]$validation.map_path
        } else {
            Join-Path $sdkPath.ProviderPath ([string]$validation.map_relative_to_sdk)
        }
        $mapResultPath = Join-Path $buildEvidence "map-validation.json"
        Copy-Item -LiteralPath $mapPath -Destination (Join-Path $buildEvidence "$Target.map")
        & $mapValidator -MapPath $mapPath -RequiredPatterns @($validation.required_patterns) `
            -ForbiddenPatterns @($validation.forbidden_patterns) -ResultPath $mapResultPath
        if ($LASTEXITCODE -ne 0) {
            $result.map_validation = Get-Content -LiteralPath $mapResultPath -Raw -Encoding UTF8 | ConvertFrom-Json
            throw "Link map validation failed. See $mapResultPath"
        }
        $result.map_validation = Get-Content -LiteralPath $mapResultPath -Raw -Encoding UTF8 | ConvertFrom-Json
    }

    if ($BuildOnly) { exit 0 }

    $flashScript = Resolve-RequiredFile (Join-Path $PSScriptRoot "flash.ps1") "Flash verifier"
    $flashArgs = @("-DeviceConfig", $DeviceConfig, "-Firmware", $firmwarePath)
    if ($Port) { $flashArgs += @("-Port", $Port) }
    if ($NoPopup) { $flashArgs += "-NoPopup" }
    & $flashScript @flashArgs
    exit $LASTEXITCODE
} catch {
    $result.result = if ($result.result -eq "BUILD_SUCCESS") { "BUILD_VALIDATION_FAILED" } `
        elseif ($result.result -eq "STARTED") { "BUILD_PREFLIGHT_FAILED" } else { $result.result }
    $result.message = $_.Exception.Message
    Write-Host "[build failed] $($_.Exception.Message)" -ForegroundColor Red
    exit 50
} finally {
    $result.finished_at = [DateTimeOffset]::Now.ToString("o")
    $result | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $buildResultPath -Encoding utf8
    Write-Host "[build evidence] $buildEvidence"
}
