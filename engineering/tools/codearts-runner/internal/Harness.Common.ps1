Set-StrictMode -Version Latest

$script:Utf8NoBom = [System.Text.UTF8Encoding]::new($false)

function Write-HarnessText {
    param(
        [Parameter(Mandatory)]
        [string]$Path,

        [AllowEmptyString()]
        [string]$Text = ''
    )

    $parent = Split-Path -Parent $Path
    if (-not [string]::IsNullOrWhiteSpace($parent)) {
        [System.IO.Directory]::CreateDirectory($parent) | Out-Null
    }
    [System.IO.File]::WriteAllText($Path, $Text, $script:Utf8NoBom)
}

function ConvertTo-HarnessLines {
    param(
        [AllowEmptyString()]
        [string]$Text = ''
    )

    if ([string]::IsNullOrEmpty($Text)) {
        return @()
    }

    $lines = @($Text -split '\r?\n')
    if ($lines.Count -gt 0 -and $lines[-1] -eq '') {
        if ($lines.Count -eq 1) {
            return @()
        }
        return @($lines[0..($lines.Count - 2)])
    }
    return $lines
}

function Get-HarnessPropertyValue {
    param(
        [AllowNull()]
        [object]$InputObject,

        [Parameter(Mandatory)]
        [string]$Name
    )

    if ($null -eq $InputObject) {
        return $null
    }
    $property = $InputObject.PSObject.Properties[$Name]
    if ($null -eq $property) {
        return $null
    }
    return $property.Value
}

function Resolve-HarnessFullPath {
    param(
        [Parameter(Mandatory)]
        [string]$Path,

        [string]$BasePath = (Get-Location).Path
    )

    if ([System.IO.Path]::IsPathRooted($Path)) {
        return [System.IO.Path]::GetFullPath($Path)
    }
    return [System.IO.Path]::GetFullPath((Join-Path $BasePath $Path))
}

function Test-HarnessPathWithinRoot {
    param(
        [Parameter(Mandatory)]
        [string]$Root,

        [Parameter(Mandatory)]
        [string]$Candidate,

        [switch]$AllowRoot
    )

    $rootFull = (Resolve-HarnessFullPath -Path $Root).TrimEnd(
        [System.IO.Path]::DirectorySeparatorChar,
        [System.IO.Path]::AltDirectorySeparatorChar
    )
    $candidateFull = Resolve-HarnessFullPath -Path $Candidate
    if ($AllowRoot -and $candidateFull.Equals(
            $rootFull,
            [System.StringComparison]::OrdinalIgnoreCase
        )) {
        return $true
    }

    $prefix = $rootFull + [System.IO.Path]::DirectorySeparatorChar
    return $candidateFull.StartsWith(
        $prefix,
        [System.StringComparison]::OrdinalIgnoreCase
    )
}

function Assert-HarnessPathWithinRoot {
    param(
        [Parameter(Mandatory)]
        [string]$Root,

        [Parameter(Mandatory)]
        [string]$Candidate,

        [switch]$AllowRoot
    )

    if (-not (Test-HarnessPathWithinRoot -Root $Root -Candidate $Candidate -AllowRoot:$AllowRoot)) {
        throw "Path escapes the allowed root. root=$Root candidate=$Candidate"
    }
    return Resolve-HarnessFullPath -Path $Candidate
}

function Invoke-HarnessProcess {
    param(
        [Parameter(Mandatory)]
        [string]$FilePath,

        [string[]]$ArgumentList = @(),

        [string]$WorkingDirectory = (Get-Location).Path,

        [hashtable]$EnvironmentOverrides = @{},

        [switch]$RequireSuccess
    )

    $psi = [System.Diagnostics.ProcessStartInfo]::new()
    $psi.FileName = $FilePath
    $psi.WorkingDirectory = $WorkingDirectory
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8

    foreach ($argument in $ArgumentList) {
        $psi.ArgumentList.Add([string]$argument)
    }
    foreach ($entry in $EnvironmentOverrides.GetEnumerator()) {
        $psi.Environment[[string]$entry.Key] = [string]$entry.Value
    }

    $process = [System.Diagnostics.Process]::new()
    $process.StartInfo = $psi
    if (-not $process.Start()) {
        throw "Failed to start process: $FilePath"
    }

    $stdout = $process.StandardOutput.ReadToEnd()
    $stderr = $process.StandardError.ReadToEnd()
    $process.WaitForExit()
    $exitCode = $process.ExitCode
    $process.Dispose()

    $result = [PSCustomObject]@{
        FilePath = $FilePath
        Arguments = @($ArgumentList)
        WorkingDirectory = $WorkingDirectory
        ExitCode = $exitCode
        Stdout = $stdout
        Stderr = $stderr
    }

    if ($RequireSuccess -and $exitCode -ne 0) {
        throw "Process failed with exit code ${exitCode}: $FilePath`n$stderr"
    }
    return $result
}

function Invoke-HarnessGit {
    param(
        [Parameter(Mandatory)]
        [string]$RepositoryRoot,

        [Parameter(Mandatory)]
        [string[]]$ArgumentList,

        [switch]$RequireSuccess
    )

    $git = (Get-Command git -ErrorAction Stop).Source
    $arguments = @('-C', (Resolve-HarnessFullPath -Path $RepositoryRoot)) + $ArgumentList
    return Invoke-HarnessProcess `
        -FilePath $git `
        -ArgumentList $arguments `
        -WorkingDirectory (Resolve-HarnessFullPath -Path $RepositoryRoot) `
        -RequireSuccess:$RequireSuccess
}

function Get-HarnessGitVisiblePaths {
    param(
        [Parameter(Mandatory)]
        [string]$RepositoryRoot
    )

    $tracked = Invoke-HarnessGit `
        -RepositoryRoot $RepositoryRoot `
        -ArgumentList @('-c', 'core.quotepath=false', 'ls-files', '--cached') `
        -RequireSuccess
    $untracked = Invoke-HarnessGit `
        -RepositoryRoot $RepositoryRoot `
        -ArgumentList @('-c', 'core.quotepath=false', 'ls-files', '--others', '--exclude-standard') `
        -RequireSuccess

    return @(
        @(
            ConvertTo-HarnessLines -Text $tracked.Stdout
            ConvertTo-HarnessLines -Text $untracked.Stdout
        ) |
            Where-Object { -not [string]::IsNullOrWhiteSpace($_) } |
            Sort-Object -Unique
    )
}

function Write-HarnessGitSnapshot {
    param(
        [Parameter(Mandatory)]
        [string]$RepositoryRoot,

        [Parameter(Mandatory)]
        [string]$OutputDirectory,

        [Parameter(Mandatory)]
        [string]$Label
    )

    $root = Resolve-HarnessFullPath -Path $RepositoryRoot
    $out = Resolve-HarnessFullPath -Path $OutputDirectory
    [System.IO.Directory]::CreateDirectory($out) | Out-Null

    $branch = Invoke-HarnessGit -RepositoryRoot $root -ArgumentList @('branch', '--show-current') -RequireSuccess
    $head = Invoke-HarnessGit -RepositoryRoot $root -ArgumentList @('rev-parse', 'HEAD') -RequireSuccess
    $status = Invoke-HarnessGit `
        -RepositoryRoot $root `
        -ArgumentList @('-c', 'core.quotepath=false', 'status', '--porcelain=v1', '-uall') `
        -RequireSuccess
    $diff = Invoke-HarnessGit `
        -RepositoryRoot $root `
        -ArgumentList @('-c', 'core.quotepath=false', 'diff', '--binary', 'HEAD', '--') `
        -RequireSuccess

    $paths = Get-HarnessGitVisiblePaths -RepositoryRoot $root
    $treeLines = [System.Collections.Generic.List[string]]::new()
    foreach ($relativePath in $paths) {
        $absolutePath = Join-Path $root $relativePath
        if (Test-Path -LiteralPath $absolutePath -PathType Leaf) {
            $hash = (Get-FileHash -LiteralPath $absolutePath -Algorithm SHA256).Hash.ToLowerInvariant()
            $portablePath = $relativePath.Replace('\', '/')
            $treeLines.Add("$hash`t$portablePath")
        }
    }

    $prefix = Join-Path $out $Label
    Write-HarnessText -Path "$prefix-branch.txt" -Text $branch.Stdout
    Write-HarnessText -Path "$prefix-head.txt" -Text $head.Stdout
    Write-HarnessText -Path "$prefix-status.txt" -Text $status.Stdout
    Write-HarnessText -Path "$prefix-diff.patch" -Text $diff.Stdout
    Write-HarnessText -Path "$prefix-tree.sha256" -Text ((@($treeLines | Sort-Object) -join "`n") + $(if ($treeLines.Count -gt 0) { "`n" } else { '' }))

    $stderrText = @(
        "[branch]`n$($branch.Stderr)"
        "[head]`n$($head.Stderr)"
        "[status]`n$($status.Stderr)"
        "[diff]`n$($diff.Stderr)"
    ) -join "`n"
    Write-HarnessText -Path "$prefix-git.stderr.log" -Text $stderrText

    $metadata = [ordered]@{
        label = $Label
        branch = $branch.Stdout.Trim()
        head = $head.Stdout.Trim()
        status_path_count = @(ConvertTo-HarnessLines -Text $status.Stdout).Count
        visible_file_count = $treeLines.Count
        captured_at = (Get-Date).ToString('o')
    }
    Write-HarnessText `
        -Path "$prefix-metadata.json" `
        -Text (($metadata | ConvertTo-Json -Depth 10) + "`n")

    return [PSCustomObject]@{
        Label = $Label
        Branch = "$prefix-branch.txt"
        Head = "$prefix-head.txt"
        Status = "$prefix-status.txt"
        Diff = "$prefix-diff.patch"
        Tree = "$prefix-tree.sha256"
        Metadata = "$prefix-metadata.json"
    }
}

function Test-HarnessByteSequence {
    param(
        [Parameter(Mandatory)]
        [byte[]]$Haystack,

        [Parameter(Mandatory)]
        [byte[]]$Needle
    )

    if ($Needle.Length -eq 0 -or $Haystack.Length -lt $Needle.Length) {
        return $false
    }
    $lastStart = $Haystack.Length - $Needle.Length
    for ($start = 0; $start -le $lastStart; $start++) {
        if ($Haystack[$start] -ne $Needle[0]) {
            continue
        }
        $matches = $true
        for ($offset = 1; $offset -lt $Needle.Length; $offset++) {
            if ($Haystack[$start + $offset] -ne $Needle[$offset]) {
                $matches = $false
                break
            }
        }
        if ($matches) {
            return $true
        }
    }
    return $false
}

function Test-HarnessFileContainsSecretValue {
    param(
        [Parameter(Mandatory)]
        [string]$Path,

        [Parameter(Mandatory)]
        [string[]]$SecretValues
    )

    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        return $false
    }
    $content = [System.IO.File]::ReadAllBytes($Path)
    if ($content.Length -eq 0) {
        return $false
    }
    foreach ($secret in $SecretValues) {
        if ([string]::IsNullOrEmpty($secret)) {
            continue
        }
        $utf8 = [System.Text.Encoding]::UTF8.GetBytes($secret)
        $utf16 = [System.Text.Encoding]::Unicode.GetBytes($secret)
        if ((Test-HarnessByteSequence -Haystack $content -Needle $utf8) -or
            (Test-HarnessByteSequence -Haystack $content -Needle $utf16)) {
            return $true
        }
    }
    return $false
}
