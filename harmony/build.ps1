[CmdletBinding()]
param(
    [switch]$Clean,
    [string]$SigningConfig
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$harmonyRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$studioCandidates = [System.Collections.Generic.List[string]]::new()

if (-not [string]::IsNullOrWhiteSpace($env:DEVECO_STUDIO_HOME)) {
    $studioCandidates.Add($env:DEVECO_STUDIO_HOME)
}
if (-not [string]::IsNullOrWhiteSpace($env:DEVECO_HOME)) {
    $studioCandidates.Add($env:DEVECO_HOME)
}

if ($studioCandidates.Count -gt 0) {
    $explicitStudio = $studioCandidates[0]
    if (-not (Test-Path -LiteralPath (Join-Path $explicitStudio 'tools\hvigor\bin\hvigorw.bat') -PathType Leaf) -or
        -not (Test-Path -LiteralPath (Join-Path $explicitStudio 'sdk') -PathType Container)) {
        throw 'The explicit DevEco installation is incomplete; automatic fallback is disabled.'
    }
}

$registryRoots = @(
    'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
    'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
    'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*'
)
foreach ($registryRoot in $registryRoots) {
    Get-ItemProperty -Path $registryRoot -ErrorAction SilentlyContinue |
        Where-Object {
            $null -ne $_.PSObject.Properties['DisplayName'] -and
            $_.PSObject.Properties['DisplayName'].Value -like '*DevEco Studio*'
        } |
        ForEach-Object {
            $locationProperty = $_.PSObject.Properties['InstallLocation']
            if ($null -ne $locationProperty -and
                -not [string]::IsNullOrWhiteSpace([string]$locationProperty.Value)) {
                $studioCandidates.Add([string]$locationProperty.Value)
            }
        }
}

if (-not [string]::IsNullOrWhiteSpace($env:ProgramFiles)) {
    $studioCandidates.Add((Join-Path $env:ProgramFiles 'Huawei\DevEco Studio'))
    $studioCandidates.Add((Join-Path $env:ProgramFiles 'DevEco Studio'))
}


$studioRoot = $null
foreach ($candidate in $studioCandidates) {
    if ([string]::IsNullOrWhiteSpace($candidate)) {
        continue
    }
    $hvigorCandidate = Join-Path $candidate 'tools\hvigor\bin\hvigorw.bat'
    $sdkCandidate = Join-Path $candidate 'sdk'
    if ((Test-Path -LiteralPath $hvigorCandidate) -and (Test-Path -LiteralPath $sdkCandidate)) {
        $studioRoot = (Resolve-Path -LiteralPath $candidate).Path
        break
    }
}

if ($null -eq $studioRoot) {
    throw 'DevEco Studio was not found. Set DEVECO_STUDIO_HOME to its installation directory.'
}

$hvigor = Join-Path $studioRoot 'tools\hvigor\bin\hvigorw.bat'
$ohpm = Join-Path $studioRoot 'tools\ohpm\bin\ohpm.bat'
$nodeHome = Join-Path $studioRoot 'tools\node'
$sdkHome = Join-Path $studioRoot 'sdk'
$javaHome = Join-Path $studioRoot 'jbr'

if (-not (Test-Path -LiteralPath $ohpm)) {
    throw "DevEco ohpm was not found: $ohpm"
}
if (-not (Test-Path -LiteralPath (Join-Path $nodeHome 'node.exe'))) {
    throw "DevEco bundled Node was not found: $nodeHome"
}
if (-not (Test-Path -LiteralPath (Join-Path $javaHome 'bin\java.exe'))) {
    throw "DevEco bundled JBR was not found: $javaHome"
}

# Explicit SDK overrides are authoritative. Never recover an old user's absolute path.
if (-not [string]::IsNullOrWhiteSpace($env:OHOS_BASE_SDK_HOME)) {
    $sdkHome = $env:OHOS_BASE_SDK_HOME
}
elseif (-not [string]::IsNullOrWhiteSpace($env:DEVECO_SDK_HOME)) {
    $sdkHome = $env:DEVECO_SDK_HOME
}
elseif (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
    $pureOhosCandidate = Join-Path $env:LOCALAPPDATA 'OpenHarmony\Sdk'
    if (Test-Path -LiteralPath $pureOhosCandidate -PathType Container) {
        $sdkHome = $pureOhosCandidate
    }
}
if (-not (Test-Path -LiteralPath $sdkHome -PathType Container)) {
    throw 'The selected SDK directory does not exist. Set OHOS_BASE_SDK_HOME explicitly.'
}

. (Join-Path $harmonyRoot 'internal\Prepare-HarmonyBuild.ps1')
$repositoryRoot = Split-Path -Parent $harmonyRoot
$signingMaterial = $null
if (-not [string]::IsNullOrWhiteSpace($SigningConfig)) {
    $signingMaterial = Get-HarmonySigningMaterial -ConfigPath $SigningConfig -RepositoryRoot $repositoryRoot
}
$buildBase = Join-Path $repositoryRoot '.local\harmony-build'
if (-not [string]::IsNullOrWhiteSpace($env:XINGSPACE_HARMONY_BUILD_ROOT)) {
    $buildBase = [IO.Path]::GetFullPath($env:XINGSPACE_HARMONY_BUILD_ROOT)
    $repoFull = [IO.Path]::GetFullPath($repositoryRoot).TrimEnd('\', '/')
    $localFull = Join-Path $repoFull '.local'
    if ($buildBase.TrimEnd('\', '/') -eq $repoFull -or
        ($buildBase.StartsWith($repoFull + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase) -and
        -not $buildBase.StartsWith($localFull + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase))) {
        throw 'Build artifacts must stay in ignored .local/ or outside the repository.'
    }
}
$runId = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [Guid]::NewGuid().ToString('N').Substring(0, 8)
$buildRoot = New-HarmonyBuildStage -SourceRoot $harmonyRoot -StageRoot (Join-Path $buildBase $runId) -SigningMaterial $signingMaterial
$signingMaterial = $null

$previousSdkHome = $env:DEVECO_SDK_HOME
$previousOhosSdkHome = $env:OHOS_BASE_SDK_HOME
$previousJavaHome = $env:JAVA_HOME
$previousNodeHome = $env:NODE_HOME
$previousPath = $env:PATH
$env:DEVECO_SDK_HOME = $sdkHome
$env:OHOS_BASE_SDK_HOME = $sdkHome
$env:JAVA_HOME = $javaHome
$env:NODE_HOME = $nodeHome
$env:PATH = "$nodeHome;$javaHome\bin;$(Split-Path -Parent $ohpm);$(Split-Path -Parent $hvigor);$previousPath"

Push-Location $buildRoot
try {
    # Third-party HAR/models remain external inputs; materialize only in the ignored stage.
    $libsDir = Join-Path $buildRoot 'entry\libs'
    New-Item -ItemType Directory -Force -Path $libsDir | Out-Null
    $targetHar = Join-Path $libsDir 'sherpa_onnx-1.13.3.har'
    if (-not (Test-Path -LiteralPath $targetHar -PathType Leaf)) {
        $srcHar = Join-Path $repositoryRoot '.local\tmp\sherpa_onnx.har'
        if (-not (Test-Path -LiteralPath $srcHar -PathType Leaf)) {
            throw 'Native KWS HAR is missing. Provide the verified sherpa_onnx 1.13.3 HAR under .local/tmp/.'
        }
        Copy-Item -LiteralPath $srcHar -Destination $targetHar
    }
    $rawKwsDir = Join-Path $buildRoot 'entry\src\main\resources\rawfile\kws'
    New-Item -ItemType Directory -Force -Path $rawKwsDir | Out-Null
    $kwsModelSrc = Join-Path $repositoryRoot '.local\models\sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20'
    $modelMap = [ordered]@{
        'encoder-epoch-13-avg-2-chunk-8-left-64.int8.onnx' = 'encoder.int8.onnx'
        'decoder-epoch-13-avg-2-chunk-8-left-64.onnx' = 'decoder.onnx'
        'joiner-epoch-13-avg-2-chunk-8-left-64.int8.onnx' = 'joiner.int8.onnx'
        'tokens.txt' = 'tokens.txt'
    }
    foreach ($name in $modelMap.Keys) {
        $target = Join-Path $rawKwsDir $modelMap[$name]
        if (-not (Test-Path -LiteralPath $target -PathType Leaf)) {
            $source = Join-Path $kwsModelSrc $name
            if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
                throw 'A required native KWS model input is missing. Follow VOICE_MODEL_SETUP.md.'
            }
            Copy-Item -LiteralPath $source -Destination $target
        }
    }
    $keywordFile = Join-Path $rawKwsDir 'keywords.txt'
    if (-not (Test-Path -LiteralPath $keywordFile -PathType Leaf)) {
        "x iǎo x īng x iǎo x īng @小星小星`nx iǎo x īng @小星" | Set-Content -LiteralPath $keywordFile -Encoding UTF8
    }

    & $ohpm install --all
    if ($LASTEXITCODE -ne 0) {
        throw "Harmony dependency install failed with exit code $LASTEXITCODE"
    }

    if ($Clean) {
        & $hvigor --node-home $nodeHome clean --no-daemon
        if ($LASTEXITCODE -ne 0) {
            throw "Harmony clean failed with exit code $LASTEXITCODE"
        }
    }

    & $hvigor --node-home $nodeHome --mode module -p product=default -p module=entry@default `
        -p buildMode=debug assembleHap --no-daemon
    if ($LASTEXITCODE -ne 0) {
        throw "Harmony build failed with exit code $LASTEXITCODE"
    }

    $hap = Get-ChildItem -LiteralPath (Join-Path $buildRoot 'entry\build') -Recurse -File -Filter '*.hap' |
        Sort-Object LastWriteTimeUtc -Descending |
        Select-Object -First 1
    if ($null -eq $hap) {
        throw 'Hvigor reported success but no HAP artifact was found.'
    }
    $sha256 = (Get-FileHash -LiteralPath $hap.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    $signingState = if ([string]::IsNullOrWhiteSpace($SigningConfig)) { 'unsigned' } else { 'local-signing-configured' }
    Write-Host "HARMONY_BUILD_SUCCESS signing=$signingState hap=$($hap.FullName) sha256=$sha256"
}
finally {
    Pop-Location
    $env:DEVECO_SDK_HOME = $previousSdkHome
    $env:OHOS_BASE_SDK_HOME = $previousOhosSdkHome
    $env:JAVA_HOME = $previousJavaHome
    $env:NODE_HOME = $previousNodeHome
    $env:PATH = $previousPath
}
