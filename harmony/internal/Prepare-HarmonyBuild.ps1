Set-StrictMode -Version Latest

function Get-HarmonySigningMaterial {
    param([string]$ConfigPath, [string]$RepositoryRoot)
    $repo = [IO.Path]::GetFullPath($RepositoryRoot).TrimEnd('\', '/')
    $local = Join-Path $repo '.local'
    $config = [IO.Path]::GetFullPath($ConfigPath)
    if (-not $config.StartsWith($local + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Signing config must be an explicitly selected file under ignored repository .local/.'
    }
    if (-not (Test-Path -LiteralPath $config -PathType Leaf)) {
        throw 'Signing config does not exist. No signing identity was recovered.'
    }
    try {
        $material = Get-Content -LiteralPath $config -Raw -Encoding UTF8 | ConvertFrom-Json -ErrorAction Stop
    }
    catch {
        throw 'Signing config must contain a valid JSON material object; values are not logged.'
    }
    $keys = @('certpath', 'keyAlias', 'keyPassword', 'profile', 'signAlg', 'storeFile', 'storePassword')
    $actual = @($material.PSObject.Properties.Name)
    if (@(Compare-Object $keys $actual).Count -ne 0) {
        throw 'Signing config has missing or unexpected material fields.'
    }
    $result = [ordered]@{}
    foreach ($key in $keys) {
        $value = $material.$key
        if ($value -isnot [string] -or [string]::IsNullOrWhiteSpace($value) -or $value -match '[\r\n\x00]') {
            throw 'Signing material fields must be nonempty single-line strings.'
        }
        if ($key -in @('certpath', 'profile', 'storeFile')) {
            if (-not [IO.Path]::IsPathRooted($value)) {
                $value = Join-Path (Split-Path -Parent $config) $value
            }
            $value = [IO.Path]::GetFullPath($value)
            if ($value.StartsWith($repo + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase) -and
                -not $value.StartsWith($local + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
                throw 'Signing identity files must stay in .local/ or outside the repository.'
            }
            if (-not (Test-Path -LiteralPath $value -PathType Leaf)) {
                throw 'A signing identity file is missing; no file contents were read.'
            }
        }
        $result[$key] = $value
    }
    if ($result.signAlg -ne 'SHA256withECDSA') {
        throw 'This build workflow only accepts SHA256withECDSA signing material.'
    }
    return $result
}

function New-HarmonyBuildStage {
    param([string]$SourceRoot, [string]$StageRoot, $SigningMaterial = $null)
    if (Test-Path -LiteralPath $StageRoot) {
        throw 'Build staging directory already exists; refusing to reuse or overwrite it.'
    }
    New-Item -ItemType Directory -Path $StageRoot -ErrorAction Stop | Out-Null
    $source = [IO.Path]::GetFullPath($SourceRoot).TrimEnd('\', '/')
    foreach ($file in Get-ChildItem -LiteralPath $source -Recurse -File -Force) {
        $relative = $file.FullName.Substring($source.Length + 1)
        $parts = $relative -split '[\\/]'
        if (@($parts | Where-Object { $_ -in @('.hvigor', '.idea', '.preview', 'oh_modules', 'build') }).Count -gt 0 -or
            $file.Name -eq 'local.properties') {
            continue
        }
        $target = Join-Path $StageRoot $relative
        New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
        Copy-Item -LiteralPath $file.FullName -Destination $target -ErrorAction Stop
    }
    $profilePath = Join-Path $StageRoot 'build-profile.json5'
    # The checked-in profile is JSON-compatible and never contains local identity data.
    $profile = Get-Content -LiteralPath $profilePath -Raw -Encoding UTF8 | ConvertFrom-Json
    $profile.app.signingConfigs = @()
    foreach ($product in $profile.app.products) {
        $product.PSObject.Properties.Remove('signingConfig')
    }
    if ($null -ne $SigningMaterial) {
        $profile.app.signingConfigs = @([pscustomobject]@{ name = 'local'; material = $SigningMaterial })
        foreach ($product in $profile.app.products) {
            $product | Add-Member -NotePropertyName signingConfig -NotePropertyValue 'local'
        }
    }
    $profile | ConvertTo-Json -Depth 30 | Set-Content -LiteralPath $profilePath -Encoding UTF8
    return $StageRoot
}
