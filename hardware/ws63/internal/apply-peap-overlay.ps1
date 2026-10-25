param(
    [Parameter(Mandatory = $true)][string]$SdkRoot,
    [string]$Git = "git",
    [string]$HostapSource,
    [switch]$VerifyOnly
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$requiredSdkCommit = "afe1b317c9299d48bcfde7cd2ca719e65aa5edfb"
$requiredHostapCommit = "cff80b4f7d3c0a47c052e8187d671710f48939e4"
$hostapTag = "hostap_2_10"
$hostapUrl = "https://w1.fi/hostap.git"
$expectedHashes = @{
    "src/eap_peer/eap_peap.c" = "A18022FB75353BC218BF50AF73FCF2E4FF534CD826D1F59B34640A188B7D8929"
    "src/eap_peer/eap_mschapv2.c" = "4F09902DE99E4553AC75D7E968293CEA4FA538D62039F7A71B4AAD612C727F26"
    "src/eap_common/eap_peap_common.c" = "3EC28DC4A34E8B619013E29E994A735FEFF1C4A33226D2983FB5E571C6E87339"
    "src/crypto/ms_funcs.c" = "148443D17BABD47BB4D699494C198C26FF03D80E585596813EA043EEA5D381F2"
}

function Invoke-Git([string[]]$Arguments) {
    $output = @(& $Git @Arguments 2>&1)
    if ($LASTEXITCODE -ne 0) {
        throw "Git command failed: $($Arguments -join ' ')"
    }
    $output
}

function Get-NormalizedSha256([string]$Path) {
    $text = [IO.File]::ReadAllText($Path, [Text.Encoding]::UTF8) -replace "`r`n", "`n"
    $bytes = [Text.UTF8Encoding]::new($false).GetBytes($text)
    ([Security.Cryptography.SHA256]::HashData($bytes) | ForEach-Object { $_.ToString("x2") }) -join ""
}

function Test-GitApply([string[]]$Arguments) {
    & $Git @Arguments *> $null
    $LASTEXITCODE -eq 0
}

$sdkPath = (Resolve-Path -LiteralPath $SdkRoot -ErrorAction Stop).ProviderPath
$repoRoot = Split-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) -Parent
$patchPath = Join-Path $repoRoot "hardware\ws63\patches\peap-sdk.patch"
if (-not (Test-Path -LiteralPath $patchPath -PathType Leaf)) { throw "PEAP SDK patch is missing." }
$isGitWorkTree = (& $Git -C $sdkPath rev-parse --is-inside-work-tree 2>$null).Trim()
if ($LASTEXITCODE -ne 0 -or $isGitWorkTree -ne "true") { throw "SDK root must be a Git checkout." }

$sdkCommit = (Invoke-Git @("-C", $sdkPath, "rev-parse", "HEAD")).Trim()
if ($sdkCommit -ne $requiredSdkCommit) {
    throw "Unsupported WS63 SDK revision. This overlay requires the documented SDK commit."
}

$patchArguments = @("-C", $sdkPath, "apply", "--ignore-space-change", "--check", $patchPath)
$patchAlreadyApplied = $false
if (-not (Test-GitApply $patchArguments)) {
    $patchAlreadyApplied = Test-GitApply @("-C", $sdkPath, "apply", "--ignore-space-change", "--reverse", "--check", $patchPath)
    if (-not $patchAlreadyApplied) {
        throw "SDK files do not match the required PEAP overlay base or applied state."
    }
}

$existingSourcesVerified = $true
foreach ($relativePath in $expectedHashes.Keys) {
    $targetPath = Join-Path $sdkPath ("src\open_source\wpa_supplicant\" + $relativePath)
    if (-not (Test-Path -LiteralPath $targetPath -PathType Leaf) -or
        (Get-NormalizedSha256 $targetPath).ToUpperInvariant() -ne $expectedHashes[$relativePath]) {
        $existingSourcesVerified = $false
        break
    }
}

$createdTemp = $false
$tempRoot = Join-Path ([IO.Path]::GetTempPath()) ("jbg-hostap-" + [Guid]::NewGuid().ToString("N"))
try {
    if (-not $VerifyOnly -and -not ($patchAlreadyApplied -and $existingSourcesVerified)) {
        $sourceRoot = $HostapSource
        if ([string]::IsNullOrWhiteSpace($sourceRoot)) {
            New-Item -ItemType Directory -Path $tempRoot | Out-Null
            $createdTemp = $true
            Invoke-Git @("clone", "--quiet", "--depth", "1", "--branch", $hostapTag, $hostapUrl, $tempRoot) | Out-Null
            $sourceRoot = $tempRoot
        }
        $sourceRoot = (Resolve-Path -LiteralPath $sourceRoot -ErrorAction Stop).ProviderPath
        $hostapCommit = (Invoke-Git @("-C", $sourceRoot, "rev-parse", "HEAD")).Trim()
        if ($hostapCommit -ne $requiredHostapCommit) { throw "Hostap source revision does not match the pinned PEAP source." }

        foreach ($relativePath in $expectedHashes.Keys) {
            $sourcePath = Join-Path $sourceRoot $relativePath
            if ((Get-NormalizedSha256 $sourcePath).ToUpperInvariant() -ne $expectedHashes[$relativePath]) {
                throw "Pinned Hostap source integrity check failed."
            }
            $targetPath = Join-Path $sdkPath ("src\open_source\wpa_supplicant\" + $relativePath)
            if (Test-Path -LiteralPath $targetPath -PathType Leaf) {
                if ((Get-NormalizedSha256 $targetPath).ToUpperInvariant() -ne $expectedHashes[$relativePath]) {
                    throw "Existing SDK PEAP source differs from the pinned upstream source."
                }
            } else {
                New-Item -ItemType Directory -Path (Split-Path $targetPath -Parent) -Force | Out-Null
                Copy-Item -LiteralPath $sourcePath -Destination $targetPath
            }
        }
        if (-not $patchAlreadyApplied) { Invoke-Git @("-C", $sdkPath, "apply", "--ignore-space-change", $patchPath) | Out-Null }
    }

    if (-not (Test-GitApply @("-C", $sdkPath, "apply", "--ignore-space-change", "--reverse", "--check", $patchPath))) {
        throw "PEAP SDK patch verification failed."
    }
    foreach ($relativePath in $expectedHashes.Keys) {
        $targetPath = Join-Path $sdkPath ("src\open_source\wpa_supplicant\" + $relativePath)
        if (-not (Test-Path -LiteralPath $targetPath -PathType Leaf) -or
            (Get-NormalizedSha256 $targetPath).ToUpperInvariant() -ne $expectedHashes[$relativePath]) {
            throw "PEAP SDK source verification failed."
        }
    }
    Write-Host "PEAP_OVERLAY_READY sdk_revision=$($sdkCommit.Substring(0, 12))"
} finally {
    if ($createdTemp -and (Test-Path -LiteralPath $tempRoot) -and
        $tempRoot.StartsWith([IO.Path]::GetTempPath(), [StringComparison]::OrdinalIgnoreCase)) {
        Remove-Item -LiteralPath $tempRoot -Recurse -Force
    }
}
