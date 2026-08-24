$ErrorActionPreference = "Stop"
$moduleRoot = Split-Path $PSScriptRoot -Parent
$deviceConfig = Join-Path $moduleRoot "config\device.json"
$tempRoot = Join-Path ([IO.Path]::GetTempPath()) ("ws63-utf8-input-" + [Guid]::NewGuid().ToString("N"))
$utf8NoBom = [Text.UTF8Encoding]::new($false)
New-Item -ItemType Directory -Path $tempRoot | Out-Null

try {
    $productionScripts = Get-ChildItem -LiteralPath $moduleRoot -Recurse -File -Filter *.ps1 |
        Where-Object { $_.DirectoryName -notlike (Join-Path $moduleRoot "tests*") }
    $jsonReads = Select-String -Path $productionScripts.FullName -Pattern 'Get-Content[^\r\n]*ConvertFrom-Json'
    if ($jsonReads.Count -eq 0) { throw "No production JSON reads were found for UTF-8 audit." }
    $implicitJsonReads = @($jsonReads | Where-Object { $_.Line -notmatch '-Encoding\s+UTF8\b' })
    if ($implicitJsonReads.Count -gt 0) {
        $implicitJsonReads | Format-Table Path,LineNumber,Line -AutoSize
        throw "Production JSON reads must specify UTF8 explicitly."
    }

    $textReads = Select-String -Path $productionScripts.FullName -Pattern '\[IO\.File\]::ReadAllText\('
    $implicitTextReads = @($textReads | Where-Object { $_.Line -notmatch 'ReadAllText\([^,]+,\s*\[Text\.Encoding\]::UTF8\)' })
    if ($implicitTextReads.Count -gt 0) {
        $implicitTextReads | Format-Table Path,LineNumber,Line -AutoSize
        throw "Production ReadAllText calls must specify UTF-8 explicitly."
    }

    $deviceText = [IO.File]::ReadAllText($deviceConfig, [Text.Encoding]::UTF8)
    $expectedBoardModel = [string](ConvertFrom-Json $deviceText).board_model
    if ([string]::IsNullOrWhiteSpace($expectedBoardModel) -or $expectedBoardModel -notmatch '[^\u0000-\u007f]') {
        throw "The regression fixture must contain a non-ASCII board_model."
    }

    $fixturePath = Join-Path $tempRoot "device.json"
    [IO.File]::WriteAllText($fixturePath, $deviceText, $utf8NoBom)
    $fixtureBytes = [IO.File]::ReadAllBytes($fixturePath)
    if ($fixtureBytes.Length -ge 3 -and $fixtureBytes[0] -eq 0xEF -and
        $fixtureBytes[1] -eq 0xBB -and $fixtureBytes[2] -eq 0xBF) {
        throw "The regression fixture must be valid UTF-8 without a BOM."
    }

    $probePath = Join-Path $tempRoot "read-json-probe.ps1"
    $probeSource = @'
param(
    [Parameter(Mandatory = $true)][string]$ConfigPath,
    [Parameter(Mandatory = $true)][string]$OutputPath
)
$ErrorActionPreference = "Stop"
$config = Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
[IO.File]::WriteAllText($OutputPath, [string]$config.board_model, [Text.UTF8Encoding]::new($false))
'@
    [IO.File]::WriteAllText($probePath, $probeSource, $utf8NoBom)

    $workflowRoot = Join-Path $tempRoot "workflow"
    $workflowInternal = Join-Path $workflowRoot "internal"
    $workflowConfig = Join-Path $workflowRoot "config"
    New-Item -ItemType Directory -Path $workflowInternal,$workflowConfig | Out-Null
    Copy-Item -LiteralPath (Join-Path $moduleRoot "workflow.ps1") -Destination (Join-Path $workflowRoot "workflow.ps1")
    Copy-Item -LiteralPath $fixturePath -Destination (Join-Path $workflowConfig "device.json")

    $doctorStub = @'
param([string]$Environment)
exit 0
'@
    $overlayStub = @'
param(
    [string]$SdkRoot,
    [string]$RuntimeConfig,
    [ValidateSet("ROOM_NODE", "ENV_NODE")][string]$Profile = "ROOM_NODE",
    [switch]$SelectProfile
)
exit 0
'@
    $builderStub = @'
param(
    [string]$SdkRoot,
    [string]$Python,
    [string]$Ccache,
    [string]$Cmake,
    [string]$Ninja,
    [string]$ToolEnv,
    [string]$Firmware,
    [string]$DeviceConfig,
    [ValidateSet("ROOM_NODE", "ENV_NODE")][string]$Profile = "ROOM_NODE",
    [switch]$BuildOnly,
    [switch]$Clean
)
if ($Profile -cne "ENV_NODE" -or -not $BuildOnly -or -not $Clean) { exit 31 }
[IO.File]::WriteAllText((Join-Path $PSScriptRoot "builder-called.txt"), $Profile, [Text.UTF8Encoding]::new($false))
exit 0
'@
    [IO.File]::WriteAllText((Join-Path $workflowInternal "test-environment.ps1"), $doctorStub, $utf8NoBom)
    [IO.File]::WriteAllText((Join-Path $workflowInternal "install-overlay.ps1"), $overlayStub, $utf8NoBom)
    [IO.File]::WriteAllText((Join-Path $workflowInternal "build.ps1"), $builderStub, $utf8NoBom)

    $environment = [ordered]@{
        schema_version = "1.0"
        sdk_root = $tempRoot
        python = "python.exe"
        ccache = "ccache.exe"
        cmake = "cmake.exe"
        ninja = "ninja.exe"
        tool_env = $tempRoot
        burn_tool = "BurnToolCmd.exe"
    }
    $environmentPath = Join-Path $workflowRoot "environment.json"
    [IO.File]::WriteAllText($environmentPath, ($environment | ConvertTo-Json -Depth 4), $utf8NoBom)

    $hosts = @(
        [pscustomobject]@{
            Name = "Windows PowerShell 5.1"
            Path = (Get-Command powershell.exe -ErrorAction Stop).Source
        },
        [pscustomobject]@{
            Name = "PowerShell 7"
            Path = (Get-Command pwsh.exe -ErrorAction Stop).Source
        }
    )
    foreach ($hostRuntime in $hosts) {
        $decodedPath = Join-Path $tempRoot ($hostRuntime.Name.Replace(" ", "-") + ".txt")
        $probeOutput = @(& $hostRuntime.Path -NoProfile -NonInteractive -ExecutionPolicy Bypass `
            -File $probePath -ConfigPath $fixturePath -OutputPath $decodedPath 2>&1)
        if ($LASTEXITCODE -ne 0) {
            throw "$($hostRuntime.Name) could not parse UTF-8 JSON: $($probeOutput -join [Environment]::NewLine)"
        }
        $decodedBoardModel = [IO.File]::ReadAllText($decodedPath, [Text.Encoding]::UTF8)
        if ($decodedBoardModel -cne $expectedBoardModel) {
            throw "$($hostRuntime.Name) did not preserve the UTF-8 board_model."
        }

        $builderMarker = Join-Path $workflowInternal "builder-called.txt"
        Remove-Item -LiteralPath $builderMarker -Force -ErrorAction SilentlyContinue
        $workflowOutput = @(& $hostRuntime.Path -NoProfile -NonInteractive -ExecutionPolicy Bypass `
            -File (Join-Path $workflowRoot "workflow.ps1") -Action Build `
            -Environment $environmentPath -DeviceConfig (Join-Path $workflowConfig "device.json") `
            -Profile ENV_NODE -Clean 2>&1)
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $builderMarker -PathType Leaf)) {
            throw "$($hostRuntime.Name) workflow UTF-8 regression failed: $($workflowOutput -join [Environment]::NewLine)"
        }
    }

    Write-Host "UTF8_JSON_INPUT_TEST PASS"
} finally {
    $resolved = Resolve-Path -LiteralPath $tempRoot -ErrorAction SilentlyContinue
    $tempPrefix = [IO.Path]::GetTempPath().TrimEnd('\') + '\ws63-utf8-input-'
    if ($resolved -and $resolved.ProviderPath.StartsWith($tempPrefix, [StringComparison]::OrdinalIgnoreCase)) {
        Remove-Item -LiteralPath $resolved.ProviderPath -Recurse -Force
    }
}
