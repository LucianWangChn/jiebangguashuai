[CmdletBinding()]
param(
    [switch]$Clean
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
$studioCandidates.Add('E:\Program Files\DevEco Studio')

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

$pureOhosSdk = "C:\Users\wangchenxu\AppData\Local\OpenHarmony\Sdk"
if (-not (Test-Path -LiteralPath $pureOhosSdk)) {
    $pureOhosCandidate = Join-Path $env:LOCALAPPDATA 'OpenHarmony\Sdk'
    if (Test-Path -LiteralPath $pureOhosCandidate) { $pureOhosSdk = $pureOhosCandidate }
}
if (Test-Path -LiteralPath $pureOhosSdk) {
    $sdkHome = $pureOhosSdk
}

$previousSdkHome = $env:DEVECO_SDK_HOME
$previousOhosSdkHome = $env:OHOS_BASE_SDK_HOME
$previousJavaHome = $env:JAVA_HOME
$previousNodeHome = $env:NODE_HOME
$previousPath = $env:PATH
$env:DEVECO_SDK_HOME = $sdkHome
if (-not [string]::IsNullOrWhiteSpace($env:OHOS_BASE_SDK_HOME)) {
    $sdkHome = $env:OHOS_BASE_SDK_HOME
}
$env:DEVECO_SDK_HOME = $sdkHome
$env:OHOS_BASE_SDK_HOME = $sdkHome
$env:JAVA_HOME = $javaHome
$env:NODE_HOME = $nodeHome
$env:PATH = "$nodeHome;$javaHome\bin;$(Split-Path -Parent $ohpm);$(Split-Path -Parent $hvigor);$previousPath"

# 确保本地 HAR 依赖就绪
$libsDir = Join-Path $harmonyRoot 'entry\libs'
New-Item -ItemType Directory -Force -Path $libsDir | Out-Null
$targetHar = Join-Path $libsDir 'sherpa_onnx-1.13.3.har'
if (-not (Test-Path -LiteralPath $targetHar)) {
    $srcHar = Join-Path $harmonyRoot '..\.local\tmp\sherpa_onnx.har'
    if (Test-Path -LiteralPath $srcHar) {
        Copy-Item -LiteralPath $srcHar -Destination $targetHar -Force
    }
}

# 确保端侧 KWS 模型与关键词文件就绪（进入 rawfile/kws）
$rawKwsDir = Join-Path $harmonyRoot 'entry\src\main\resources\rawfile\kws'
New-Item -ItemType Directory -Force -Path $rawKwsDir | Out-Null
$kwsModelSrc = Join-Path $harmonyRoot '..\.local\models\sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20'
if (Test-Path -LiteralPath $kwsModelSrc) {
    $map = @{
        'encoder-epoch-13-avg-2-chunk-8-left-64.int8.onnx' = 'encoder.int8.onnx'
        'decoder-epoch-13-avg-2-chunk-8-left-64.onnx' = 'decoder.onnx'
        'joiner-epoch-13-avg-2-chunk-8-left-64.int8.onnx' = 'joiner.int8.onnx'
        'tokens.txt' = 'tokens.txt'
    }
    foreach ($k in $map.Keys) {
        $srcFile = Join-Path $kwsModelSrc $k
        $dstFile = Join-Path $rawKwsDir $map[$k]
        if ((Test-Path -LiteralPath $srcFile) -and -not (Test-Path -LiteralPath $dstFile)) {
            Copy-Item -LiteralPath $srcFile -Destination $dstFile -Force
        }
    }
    $kwFile = Join-Path $rawKwsDir 'keywords.txt'
    if (-not (Test-Path -LiteralPath $kwFile)) {
        "x iǎo x īng x iǎo x īng @小星小星`nx iǎo x īng @小星" | Set-Content -LiteralPath $kwFile -Encoding UTF8
    }
}

Push-Location $harmonyRoot
try {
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

    $hap = Get-ChildItem -LiteralPath (Join-Path $harmonyRoot 'entry\build') -Recurse -File -Filter '*.hap' |
        Sort-Object LastWriteTimeUtc -Descending |
        Select-Object -First 1
    if ($null -eq $hap) {
        throw 'Hvigor reported success but no HAP artifact was found.'
    }
    $sha256 = (Get-FileHash -LiteralPath $hap.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    Write-Host "HARMONY_BUILD_SUCCESS hap=$($hap.FullName) sha256=$sha256"
}
finally {
    Pop-Location
    $env:DEVECO_SDK_HOME = $previousSdkHome
    $env:OHOS_BASE_SDK_HOME = $previousOhosSdkHome
    $env:JAVA_HOME = $previousJavaHome
    $env:NODE_HOME = $previousNodeHome
    $env:PATH = $previousPath
}
