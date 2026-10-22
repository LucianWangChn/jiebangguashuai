[CmdletBinding()]
param(
    [switch]$Execute,

    [switch]$ValidateOnly,

    [switch]$InitializeSecretFileFromProcess,

    [string]$RepositoryRoot,

    [string]$SecretFile,

    [string]$EvidenceRoot,

    [string]$RunDirectory
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$internalRoot = Join-Path $PSScriptRoot 'codearts-runner\internal'
. (Join-Path $internalRoot 'Harness.Common.ps1')

$requiredEnvironmentNames = @(
    'CODEARTS_CLI_PATH',
    'CODEARTS_CLI_AK',
    'CODEARTS_CLI_SK'
)
$minimumSecretLength = 8
$doctorTimeoutSeconds = 120
$runnerTimeoutSeconds = 1800
$utf8Strict = [System.Text.UTF8Encoding]::new($false, $true)
$allowedInheritedEnvironmentNames = @(
    'APPDATA',
    'CANGJIE_HOME',
    'CANGJIE_STDX_PATH',
    'CJPM_HOME',
    'ComSpec',
    'CommonProgramFiles',
    'CommonProgramFiles(x86)',
    'CommonProgramW6432',
    'CURL_CA_BUNDLE',
    'DOTNET_ROOT',
    'HOME',
    'HOMEDRIVE',
    'HOMEPATH',
    'JAVA_HOME',
    'JDK_HOME',
    'LANG',
    'LC_ALL',
    'LOCALAPPDATA',
    'NODE_EXTRA_CA_CERTS',
    'NODE_HOME',
    'NUMBER_OF_PROCESSORS',
    'OS',
    'Path',
    'PATHEXT',
    'PROCESSOR_ARCHITECTURE',
    'ProgramData',
    'ProgramFiles',
    'ProgramFiles(x86)',
    'ProgramW6432',
    'PSModulePath',
    'REQUESTS_CA_BUNDLE',
    'SSL_CERT_DIR',
    'SSL_CERT_FILE',
    'SystemDrive',
    'SystemRoot',
    'TEMP',
    'TERM',
    'TMP',
    'TZ',
    'USERDOMAIN',
    'USERNAME',
    'USERPROFILE',
    'WINDIR'
)
$proxyEnvironmentNames = @(
    'ALL_PROXY',
    'HTTP_PROXY',
    'HTTPS_PROXY',
    'NO_PROXY'
)

function Clear-CodeArtsProcessEnvironment {
    foreach ($name in $requiredEnvironmentNames) {
        [Environment]::SetEnvironmentVariable($name, $null, 'Process')
    }
}

function Test-CodeArtsProxyEnvironmentValue {
    param(
        [Parameter(Mandatory)]
        [string]$Name,

        [Parameter(Mandatory)]
        [string]$Value
    )

    if ([string]::IsNullOrWhiteSpace($Value)) {
        return $false
    }
    foreach ($character in $Value.ToCharArray()) {
        if ([char]::IsControl($character)) {
            return $false
        }
    }
    if ($Value.Contains('@', [System.StringComparison]::Ordinal)) {
        return $false
    }
    if ($Name.Equals('NO_PROXY', [System.StringComparison]::OrdinalIgnoreCase)) {
        return $true
    }

    $uri = $null
    if (-not [System.Uri]::TryCreate($Value, [System.UriKind]::Absolute, [ref]$uri)) {
        return $false
    }
    if ($uri.Scheme -notin @('http', 'https', 'socks', 'socks4', 'socks5')) {
        return $false
    }
    return [string]::IsNullOrEmpty($uri.UserInfo) -and
        [string]::IsNullOrEmpty($uri.Query) -and
        [string]::IsNullOrEmpty($uri.Fragment) -and
        ($uri.AbsolutePath -eq '' -or $uri.AbsolutePath -eq '/')
}

function New-CodeArtsSanitizedChildEnvironment {
    param(
        [Parameter(Mandatory)]
        [System.Collections.IDictionary]$Overrides
    )

    $values = [System.Collections.Generic.Dictionary[string, string]]::new(
        [System.StringComparer]::OrdinalIgnoreCase
    )
    $inheritedNames = [System.Collections.Generic.List[string]]::new()
    $rejectedProxyNames = [System.Collections.Generic.List[string]]::new()
    foreach ($name in $allowedInheritedEnvironmentNames) {
        $value = [Environment]::GetEnvironmentVariable($name, 'Process')
        if ($null -ne $value) {
            $values[$name] = $value
            $inheritedNames.Add($name)
        }
    }
    foreach ($name in $proxyEnvironmentNames) {
        $value = [Environment]::GetEnvironmentVariable($name, 'Process')
        if ($null -eq $value) {
            continue
        }
        if (Test-CodeArtsProxyEnvironmentValue -Name $name -Value $value) {
            $values[$name] = $value
            $inheritedNames.Add($name)
        }
        else {
            $rejectedProxyNames.Add($name)
        }
    }

    $allowedOverrides = [System.Collections.Generic.HashSet[string]]::new(
        [string[]]$requiredEnvironmentNames,
        [System.StringComparer]::OrdinalIgnoreCase
    )
    foreach ($entry in $Overrides.GetEnumerator()) {
        $name = [string]$entry.Key
        if (-not $allowedOverrides.Contains($name)) {
            throw "Child environment override is not allowed: $name"
        }
        $values[$name] = [string]$entry.Value
    }
    $fixedNames = @(
        'GCM_INTERACTIVE',
        'GIT_CONFIG_GLOBAL',
        'GIT_CONFIG_NOSYSTEM',
        'GIT_TERMINAL_PROMPT'
    )
    $values['GCM_INTERACTIVE'] = 'Never'
    $values['GIT_CONFIG_GLOBAL'] = 'NUL'
    $values['GIT_CONFIG_NOSYSTEM'] = '1'
    $values['GIT_TERMINAL_PROMPT'] = '0'

    return [PSCustomObject]@{
        Values = $values
        InheritedNames = @($inheritedNames | Sort-Object -Unique)
        InjectedNames = @($Overrides.Keys | ForEach-Object { [string]$_ } | Sort-Object -Unique)
        FixedNames = $fixedNames
        RejectedProxyNames = @($rejectedProxyNames | Sort-Object -Unique)
    }
}

function Invoke-CodeArtsSanitizedProcess {
    param(
        [Parameter(Mandatory)]
        [string]$FilePath,

        [string[]]$ArgumentList = @(),

        [Parameter(Mandatory)]
        [string]$WorkingDirectory,

        [Parameter(Mandatory)]
        [System.Collections.IDictionary]$Environment,

        [ValidateRange(1, 86400)]
        [int]$TimeoutSeconds = 300,

        [AllowNull()]
        [string]$StandardInputText = $null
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
    if ($null -ne $StandardInputText) {
        $psi.RedirectStandardInput = $true
        $psi.StandardInputEncoding = [System.Text.UTF8Encoding]::new($false)
    }
    $psi.Environment.Clear()
    foreach ($entry in $Environment.GetEnumerator()) {
        $psi.Environment[[string]$entry.Key] = [string]$entry.Value
    }
    foreach ($argument in $ArgumentList) {
        $psi.ArgumentList.Add([string]$argument)
    }

    $process = [System.Diagnostics.Process]::new()
    $started = $false
    try {
        $process.StartInfo = $psi
        if (-not $process.Start()) {
            throw "Failed to start process: $FilePath"
        }
        $started = $true
        $stdoutTask = $process.StandardOutput.ReadToEndAsync()
        $stderrTask = $process.StandardError.ReadToEndAsync()
        if ($null -ne $StandardInputText) {
            $process.StandardInput.Write($StandardInputText)
            $process.StandardInput.Close()
        }

        $timeoutMilliseconds = [int]([Math]::Min(
            [int64]$TimeoutSeconds * 1000,
            [int64][int]::MaxValue
        ))
        $timedOut = -not $process.WaitForExit($timeoutMilliseconds)
        if ($timedOut) {
            try {
                $process.Kill($true)
            }
            catch [System.InvalidOperationException] {
                # The process exited between the timeout and the kill request.
            }
            if (-not $process.WaitForExit(30000)) {
                throw "Timed-out process tree did not exit after termination: $FilePath"
            }
        }

        $outputTasks = [System.Threading.Tasks.Task[]]@($stdoutTask, $stderrTask)
        if (-not [System.Threading.Tasks.Task]::WaitAll($outputTasks, 30000)) {
            throw "Timed out while draining process output: $FilePath"
        }
        $stdout = $stdoutTask.GetAwaiter().GetResult()
        $stderr = $stderrTask.GetAwaiter().GetResult()
        return [PSCustomObject]@{
            FilePath = $FilePath
            Arguments = @($ArgumentList)
            WorkingDirectory = $WorkingDirectory
            ExitCode = $process.ExitCode
            TimedOut = $timedOut
            Stdout = $stdout
            Stderr = $stderr
        }
    }
    finally {
        if ($started) {
            try {
                if (-not $process.HasExited) {
                    $process.Kill($true)
                    [void]$process.WaitForExit(30000)
                }
            }
            catch [System.InvalidOperationException] {
                # The process already exited.
            }
        }
        $psi.Environment.Clear()
        $process.Dispose()
    }
}

function Invoke-CodeArtsSanitizedGit {
    param(
        [Parameter(Mandatory)]
        [string]$RepositoryRoot,

        [Parameter(Mandatory)]
        [string[]]$ArgumentList,

        [AllowNull()]
        [string]$StandardInputText = $null
    )

    $policy = New-CodeArtsSanitizedChildEnvironment -Overrides @{}
    $git = (Get-Command git -ErrorAction Stop).Source
    return Invoke-CodeArtsSanitizedProcess `
        -FilePath $git `
        -ArgumentList (@('-C', (Resolve-HarnessFullPath -Path $RepositoryRoot)) + $ArgumentList) `
        -WorkingDirectory (Resolve-HarnessFullPath -Path $RepositoryRoot) `
        -Environment $policy.Values `
        -TimeoutSeconds 30 `
        -StandardInputText $StandardInputText
}

function ConvertTo-CodeArtsRedactedText {
    param(
        [AllowEmptyString()]
        [string]$Text = '',

        [string[]]$SecretValues = @()
    )

    $safe = $Text
    $orderedSecrets = @(
        $SecretValues |
            Where-Object { -not [string]::IsNullOrEmpty($_) } |
            Sort-Object Length -Descending -Unique
    )
    foreach ($secret in $orderedSecrets) {
        $safe = $safe.Replace($secret, '<redacted>', [System.StringComparison]::Ordinal)
    }
    return $safe
}

function ConvertFrom-CodeArtsEnvBytes {
    param(
        [Parameter(Mandatory)]
        [byte[]]$Bytes,

        [string]$SourceLabel = 'CodeArts environment file'
    )

    if ($Bytes.Length -ge 3 -and
        $Bytes[0] -eq 0xEF -and
        $Bytes[1] -eq 0xBB -and
        $Bytes[2] -eq 0xBF) {
        throw "$SourceLabel must be UTF-8 without BOM."
    }

    try {
        $text = $utf8Strict.GetString($Bytes)
    }
    catch [System.Text.DecoderFallbackException] {
        throw "$SourceLabel is not valid UTF-8."
    }

    $withoutCrLf = $text.Replace("`r`n", '')
    if ($withoutCrLf.Contains("`r", [System.StringComparison]::Ordinal)) {
        throw "$SourceLabel contains an invalid carriage return."
    }

    $records = @([regex]::Split($text, '\r?\n'))
    if ($records.Count -gt 0 -and $records[-1] -eq '') {
        $records = if ($records.Count -eq 1) { @() } else { @($records[0..($records.Count - 2)]) }
    }
    if ($records.Count -eq 0) {
        throw "$SourceLabel is empty."
    }

    $allowed = [System.Collections.Generic.HashSet[string]]::new(
        [string[]]$requiredEnvironmentNames,
        [System.StringComparer]::Ordinal
    )
    $seen = [System.Collections.Generic.HashSet[string]]::new(
        [System.StringComparer]::Ordinal
    )
    $values = [System.Collections.Generic.Dictionary[string, string]]::new(
        [System.StringComparer]::Ordinal
    )

    for ($index = 0; $index -lt $records.Count; $index++) {
        $lineNumber = $index + 1
        $line = [string]$records[$index]
        if ([string]::IsNullOrEmpty($line)) {
            throw "$SourceLabel contains a blank record at line $lineNumber."
        }
        if ($line -ne $line.Trim()) {
            throw "$SourceLabel contains leading or trailing whitespace at line $lineNumber."
        }

        $separator = $line.IndexOf('=', [System.StringComparison]::Ordinal)
        if ($separator -le 0) {
            throw "$SourceLabel contains a malformed record at line $lineNumber."
        }
        $name = $line.Substring(0, $separator)
        $value = $line.Substring($separator + 1)
        if ($name -ne $name.Trim() -or $value -ne $value.Trim()) {
            throw "$SourceLabel contains whitespace around a key or value at line $lineNumber."
        }
        if (-not $allowed.Contains($name)) {
            throw "$SourceLabel contains unknown key '$name' at line $lineNumber."
        }
        if (-not $seen.Add($name)) {
            throw "$SourceLabel contains duplicate key '$name'."
        }
        if ([string]::IsNullOrEmpty($value)) {
            throw "$SourceLabel contains an empty value for '$name'."
        }
        if ($value.Contains('"', [System.StringComparison]::Ordinal) -or
            $value.Contains("'", [System.StringComparison]::Ordinal)) {
            throw "$SourceLabel contains a quoted value for '$name'."
        }
        foreach ($character in $value.ToCharArray()) {
            if ([char]::IsControl($character)) {
                throw "$SourceLabel contains a control character in '$name'."
            }
        }
        $values.Add($name, $value)
    }

    $missing = @($requiredEnvironmentNames | Where-Object { -not $seen.Contains($_) })
    if ($missing.Count -gt 0) {
        throw "$SourceLabel is missing required key(s): $($missing -join ', ')."
    }
    foreach ($secretName in @('CODEARTS_CLI_AK', 'CODEARTS_CLI_SK')) {
        if ($values[$secretName].Length -lt $minimumSecretLength) {
            throw "$SourceLabel value for '$secretName' is unexpectedly short."
        }
    }
    if ($records.Count -ne $requiredEnvironmentNames.Count) {
        throw "$SourceLabel must contain exactly three records."
    }

    return ,$values
}

function Get-CodeArtsEnvironmentFromFile {
    param(
        [Parameter(Mandatory)]
        [string]$Path,

        [Parameter(Mandatory)]
        [string]$RepositoryRoot
    )

    $secretPath = Assert-CodeArtsSecretFileSecurity `
        -Path $Path `
        -RepositoryRoot $RepositoryRoot
    $stream = [System.IO.FileStream]::new(
        $secretPath,
        [System.IO.FileMode]::Open,
        [System.IO.FileAccess]::Read,
        [System.IO.FileShare]::None
    )
    try {
        $acl = [System.IO.FileSystemAclExtensions]::GetAccessControl($stream)
        Assert-CodeArtsCurrentUserOnlyAcl -Acl $acl
        if ($stream.Length -gt 65536) {
            throw 'CodeArts secret file is unexpectedly large.'
        }
        $bytes = [byte[]]::new([int]$stream.Length)
        $offset = 0
        while ($offset -lt $bytes.Length) {
            $read = $stream.Read($bytes, $offset, $bytes.Length - $offset)
            if ($read -eq 0) {
                throw 'CodeArts secret file ended before all bytes were read.'
            }
            $offset += $read
        }
    }
    finally {
        $stream.Dispose()
    }
    $values = ConvertFrom-CodeArtsEnvBytes `
        -Bytes $bytes `
        -SourceLabel 'CodeArts secret file'
    $cliPath = Resolve-HarnessFullPath -Path $values['CODEARTS_CLI_PATH'] -BasePath $RepositoryRoot
    if (-not (Test-Path -LiteralPath $cliPath -PathType Leaf)) {
        throw 'CODEARTS_CLI_PATH does not point to an existing file.'
    }
    $values['CODEARTS_CLI_PATH'] = $cliPath
    return ,$values
}

function Assert-CodeArtsPathHasNoReparseSegment {
    param(
        [Parameter(Mandatory)]
        [string]$RepositoryRoot,

        [Parameter(Mandatory)]
        [string]$Path
    )

    $root = Resolve-HarnessFullPath -Path $RepositoryRoot
    $candidate = Assert-HarnessPathWithinRoot -Root $root -Candidate $Path
    $relative = [System.IO.Path]::GetRelativePath($root, $candidate)
    $current = $root
    foreach ($segment in @($relative -split '[\\/]+')) {
        if ([string]::IsNullOrWhiteSpace($segment)) {
            continue
        }
        $current = Join-Path $current $segment
        if (Test-Path -LiteralPath $current) {
            $item = Get-Item -LiteralPath $current -Force
            if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
                throw "Secret path cannot traverse a reparse point: $current"
            }
        }
    }
    return $candidate
}

function Assert-CodeArtsPathIsGitIgnored {
    param(
        [Parameter(Mandatory)]
        [string]$RepositoryRoot,

        [Parameter(Mandatory)]
        [string]$Path,

        [string]$Label = 'Path'
    )

    $root = Resolve-HarnessFullPath -Path $RepositoryRoot
    $candidate = Assert-HarnessPathWithinRoot -Root $root -Candidate $Path
    $relative = [System.IO.Path]::GetRelativePath($root, $candidate).Replace('\', '/')

    $tracked = Invoke-CodeArtsSanitizedGit `
        -RepositoryRoot $root `
        -ArgumentList @('ls-files', '--error-unmatch', '--', $relative)
    if ($tracked.TimedOut) {
        throw "$Label Git tracked-state check timed out."
    }
    if ($tracked.ExitCode -eq 0) {
        throw "$Label is tracked by Git."
    }
    if ($tracked.ExitCode -ne 1) {
        throw "$Label Git tracked-state check failed with exit code $($tracked.ExitCode)."
    }

    $ignore = Invoke-CodeArtsSanitizedGit `
        -RepositoryRoot $root `
        -ArgumentList @(
            '-c', 'core.excludesFile=NUL',
            'check-ignore', '-v', '-z', '--no-index', '--stdin'
        ) `
        -StandardInputText "$relative`0"
    if ($ignore.TimedOut) {
        throw "$Label Git ignore check timed out."
    }
    if ($ignore.ExitCode -ne 0) {
        throw "$Label is not ignored by repository Git rules."
    }

    $fields = @($ignore.Stdout.Split([char]0, [System.StringSplitOptions]::None))
    if ($fields.Count -gt 0 -and $fields[-1] -eq '') {
        $fields = if ($fields.Count -eq 1) { @() } else { @($fields[0..($fields.Count - 2)]) }
    }
    if ($fields.Count -ne 4) {
        throw "$Label Git ignore check returned an unexpected record shape."
    }
    $source = $fields[0].Replace('\', '/')
    if ([System.IO.Path]::IsPathRooted($source)) {
        $source = [System.IO.Path]::GetRelativePath($root, $source).Replace('\', '/')
    }
    elseif ($source.StartsWith('./', [System.StringComparison]::Ordinal)) {
        $source = $source.Substring(2)
    }
    if ($source -ne '.gitignore' -and -not $source.EndsWith('/.gitignore')) {
        throw "$Label is ignored by a non-repository rule source: $source"
    }
    $sourceTracked = Invoke-CodeArtsSanitizedGit `
        -RepositoryRoot $root `
        -ArgumentList @('ls-files', '--error-unmatch', '--', $source)
    if ($sourceTracked.TimedOut -or $sourceTracked.ExitCode -ne 0) {
        throw "$Label ignore rule source is not a tracked repository .gitignore file."
    }
}

function Get-CodeArtsCurrentUserSid {
    if (-not [System.OperatingSystem]::IsWindows()) {
        throw 'CodeArts secret ACL validation currently requires Windows.'
    }
    $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
    if ($null -eq $identity.User) {
        throw 'The current Windows user SID could not be resolved.'
    }
    return $identity.User
}

function Set-CodeArtsCurrentUserOnlyAcl {
    param(
        [Parameter(Mandatory)]
        [string]$Path
    )

    $currentSid = Get-CodeArtsCurrentUserSid
    $fileInfo = [System.IO.FileInfo]::new((Resolve-HarnessFullPath -Path $Path))
    $sections = [System.Security.AccessControl.AccessControlSections]::Owner -bor `
        [System.Security.AccessControl.AccessControlSections]::Access
    $acl = [System.IO.FileSystemAclExtensions]::GetAccessControl($fileInfo, $sections)
    $ownerSid = $acl.GetOwner([System.Security.Principal.SecurityIdentifier])
    if ($ownerSid.Value -ne $currentSid.Value) {
        throw 'CodeArts secret file owner is not the current Windows user; refusing to replace its ACL.'
    }
    $acl.SetAccessRuleProtection($true, $false)
    foreach ($existingRule in @(
        $acl.GetAccessRules(
            $true,
            $false,
            [System.Security.Principal.SecurityIdentifier]
        )
    )) {
        [void]$acl.RemoveAccessRuleSpecific($existingRule)
    }
    $rule = [System.Security.AccessControl.FileSystemAccessRule]::new(
        $currentSid,
        [System.Security.AccessControl.FileSystemRights]::FullControl,
        [System.Security.AccessControl.AccessControlType]::Allow
    )
    [void]$acl.AddAccessRule($rule)
    [System.IO.FileSystemAclExtensions]::SetAccessControl($fileInfo, $acl)
}

function Assert-CodeArtsCurrentUserOnlyAcl {
    param(
        [string]$Path,

        [System.Security.AccessControl.FileSecurity]$Acl
    )

    $currentSid = Get-CodeArtsCurrentUserSid
    if ($null -eq $Acl) {
        if ([string]::IsNullOrWhiteSpace($Path)) {
            throw 'Path or Acl is required for CodeArts secret ACL validation.'
        }
        $fileInfo = [System.IO.FileInfo]::new((Resolve-HarnessFullPath -Path $Path))
        $sections = [System.Security.AccessControl.AccessControlSections]::Owner -bor `
            [System.Security.AccessControl.AccessControlSections]::Access
        $Acl = [System.IO.FileSystemAclExtensions]::GetAccessControl($fileInfo, $sections)
    }
    $ownerSid = $Acl.GetOwner([System.Security.Principal.SecurityIdentifier])
    if ($ownerSid.Value -ne $currentSid.Value) {
        throw 'CodeArts secret file owner is not the current Windows user.'
    }
    if (-not $Acl.AreAccessRulesProtected) {
        throw 'CodeArts secret file ACL still inherits access rules.'
    }
    if (-not $Acl.AreAccessRulesCanonical) {
        throw 'CodeArts secret file ACL is not canonical.'
    }

    $rules = @(
        $Acl.GetAccessRules(
            $true,
            $true,
            [System.Security.Principal.SecurityIdentifier]
        )
    )
    if ($rules.Count -ne 1) {
        throw 'CodeArts secret file ACL must contain exactly one access rule.'
    }
    $rule = $rules[0]
    $fullControl = [System.Security.AccessControl.FileSystemRights]::FullControl
    if ($rule.IdentityReference.Value -ne $currentSid.Value -or
        $rule.AccessControlType -ne [System.Security.AccessControl.AccessControlType]::Allow -or
        $rule.IsInherited -or
        $rule.FileSystemRights -ne $fullControl -or
        $rule.InheritanceFlags -ne [System.Security.AccessControl.InheritanceFlags]::None -or
        $rule.PropagationFlags -ne [System.Security.AccessControl.PropagationFlags]::None) {
        throw 'CodeArts secret file ACL is not current-user-only FullControl.'
    }
}

function Assert-CodeArtsSecretFileSecurity {
    param(
        [Parameter(Mandatory)]
        [string]$Path,

        [Parameter(Mandatory)]
        [string]$RepositoryRoot
    )

    $secretPath = Assert-CodeArtsPathHasNoReparseSegment `
        -RepositoryRoot $RepositoryRoot `
        -Path $Path
    Assert-CodeArtsPathIsGitIgnored `
        -RepositoryRoot $RepositoryRoot `
        -Path $secretPath `
        -Label 'CodeArts secret file'
    if (-not (Test-Path -LiteralPath $secretPath -PathType Leaf)) {
        throw 'CodeArts secret file does not exist.'
    }
    Assert-CodeArtsCurrentUserOnlyAcl -Path $secretPath
    return $secretPath
}

function New-CodeArtsSecretFileFromProcess {
    param(
        [Parameter(Mandatory)]
        [string]$Path,

        [Parameter(Mandatory)]
        [string]$RepositoryRoot,

        [Parameter(Mandatory)]
        [System.Collections.IDictionary]$ProcessValues
    )

    $secretPath = Assert-CodeArtsPathHasNoReparseSegment `
        -RepositoryRoot $RepositoryRoot `
        -Path $Path
    Assert-CodeArtsPathIsGitIgnored `
        -RepositoryRoot $RepositoryRoot `
        -Path $secretPath `
        -Label 'CodeArts secret file'
    if (Test-Path -LiteralPath $secretPath) {
        throw 'CodeArts secret file already exists; refusing to overwrite it.'
    }

    $lines = @(
        $requiredEnvironmentNames | ForEach-Object {
            $value = [string]$ProcessValues[$_]
            "$_=$value"
        }
    )
    $bytes = $utf8Strict.GetBytes((($lines -join "`r`n") + "`r`n"))
    $validated = ConvertFrom-CodeArtsEnvBytes `
        -Bytes $bytes `
        -SourceLabel 'Process-local CodeArts environment'
    $cliPath = Resolve-HarnessFullPath `
        -Path $validated['CODEARTS_CLI_PATH'] `
        -BasePath $RepositoryRoot
    if (-not (Test-Path -LiteralPath $cliPath -PathType Leaf)) {
        throw 'Process-local CODEARTS_CLI_PATH does not point to an existing file.'
    }

    $parent = Split-Path -Parent $secretPath
    [System.IO.Directory]::CreateDirectory($parent) | Out-Null
    $created = $false
    try {
        # Elevated Windows sessions can default a new file's owner to the
        # Administrators group. Set the exact user owner and protected DACL at
        # CreateNew time; never take ownership of an existing foreign file.
        $currentSid = Get-CodeArtsCurrentUserSid
        $creationAcl = [System.Security.AccessControl.FileSecurity]::new()
        $creationAcl.SetOwner($currentSid)
        $creationAcl.SetAccessRuleProtection($true, $false)
        $creationRule = [System.Security.AccessControl.FileSystemAccessRule]::new(
            $currentSid,
            [System.Security.AccessControl.FileSystemRights]::FullControl,
            [System.Security.AccessControl.AccessControlType]::Allow
        )
        [void]$creationAcl.AddAccessRule($creationRule)
        $stream = [System.IO.FileSystemAclExtensions]::Create(
            [System.IO.FileInfo]::new($secretPath),
            [System.IO.FileMode]::CreateNew,
            [System.Security.AccessControl.FileSystemRights]::FullControl,
            [System.IO.FileShare]::None,
            4096,
            [System.IO.FileOptions]::None,
            $creationAcl
        )
        $created = $true
        try {
            $securedAcl = [System.IO.FileSystemAclExtensions]::GetAccessControl($stream)
            Assert-CodeArtsCurrentUserOnlyAcl -Acl $securedAcl
            $stream.Write($bytes, 0, $bytes.Length)
            $stream.Flush($true)
        }
        finally {
            $stream.Dispose()
        }
        Assert-CodeArtsSecretFileSecurity -Path $secretPath -RepositoryRoot $RepositoryRoot
        [void](Get-CodeArtsEnvironmentFromFile -Path $secretPath -RepositoryRoot $RepositoryRoot)
    }
    catch {
        if ($created -and (Test-Path -LiteralPath $secretPath -PathType Leaf)) {
            Remove-Item -LiteralPath $secretPath -Force
        }
        throw
    }
    return $secretPath
}

function Write-CodeArtsLauncherLog {
    param(
        [Parameter(Mandatory)]
        [string]$Path,

        [AllowEmptyString()]
        [string]$Text = '',

        [string[]]$SecretValues = @()
    )

    $safe = ConvertTo-CodeArtsRedactedText -Text $Text -SecretValues $SecretValues
    Write-HarnessText -Path $Path -Text $safe
}

function Write-CodeArtsLauncherReceipt {
    param(
        [Parameter(Mandatory)]
        [string]$Path,

        [Parameter(Mandatory)]
        [System.Collections.IDictionary]$Receipt
    )

    Write-HarnessText -Path $Path -Text (($Receipt | ConvertTo-Json -Depth 12) + "`n")
}

$actionCount = @(
    $Execute.IsPresent
    $ValidateOnly.IsPresent
    $InitializeSecretFileFromProcess.IsPresent
).Where({ $_ }).Count
if ($actionCount -ne 1) {
    throw 'Choose exactly one action: -Execute, -ValidateOnly, or -InitializeSecretFileFromProcess.'
}
if (-not $Execute -and
    (-not [string]::IsNullOrWhiteSpace($EvidenceRoot) -or
     -not [string]::IsNullOrWhiteSpace($RunDirectory))) {
    throw '-EvidenceRoot and -RunDirectory are valid only with -Execute.'
}

if ([string]::IsNullOrWhiteSpace($RepositoryRoot)) {
    $RepositoryRoot = Join-Path $PSScriptRoot '..\..'
}
$repo = Resolve-HarnessFullPath -Path $RepositoryRoot
if (-not (Test-Path -LiteralPath $repo -PathType Container)) {
    throw 'RepositoryRoot does not exist or is not a directory.'
}
$repositoryProbe = Invoke-CodeArtsSanitizedGit `
    -RepositoryRoot $repo `
    -ArgumentList @('rev-parse', '--show-toplevel')
if ($repositoryProbe.TimedOut -or $repositoryProbe.ExitCode -ne 0) {
    throw 'RepositoryRoot is not a Git working tree root.'
}
$reportedRoot = Resolve-HarnessFullPath -Path $repositoryProbe.Stdout.Trim()
if (-not $reportedRoot.Equals($repo, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "RepositoryRoot is not the Git working tree top level: $reportedRoot"
}
if ([string]::IsNullOrWhiteSpace($SecretFile)) {
    $SecretFile = Join-Path $repo '.local\secrets\codearts.env'
}
$secretPath = Assert-HarnessPathWithinRoot -Root $repo -Candidate $SecretFile

$processValues = [ordered]@{}
foreach ($name in $requiredEnvironmentNames) {
    $processValues[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
Clear-CodeArtsProcessEnvironment

$environmentValues = $null
$childEnvironment = $null
$childEnvironmentPolicy = $null
$secretValues = @()
$runPath = $null
$receipt = $null
$launcherStdout = [System.Collections.Generic.List[string]]::new()
$launcherStderr = [System.Collections.Generic.List[string]]::new()
$pendingError = $null
$finalMessage = $null

try {
    if ($InitializeSecretFileFromProcess) {
        $createdPath = New-CodeArtsSecretFileFromProcess `
            -Path $secretPath `
            -RepositoryRoot $repo `
            -ProcessValues $processValues
        $finalMessage = "CODEARTS_SECRET_FILE_INITIALIZED path=$createdPath"
    }
    elseif ($ValidateOnly) {
        $environmentValues = Get-CodeArtsEnvironmentFromFile `
            -Path $secretPath `
            -RepositoryRoot $repo
        $secretValues = @(
            $environmentValues['CODEARTS_CLI_AK'],
            $environmentValues['CODEARTS_CLI_SK']
        )
        $finalMessage = 'CODEARTS_ENV_VALIDATION_OK keys=3 acl=CURRENT_USER_ONLY git_ignored=true'
    }
    else {
        if ([string]::IsNullOrWhiteSpace($EvidenceRoot)) {
            $EvidenceRoot = Join-Path $repo '.local\codearts-launcher-evidence'
        }
        $evidenceBase = Assert-HarnessPathWithinRoot -Root $repo -Candidate $EvidenceRoot
        Assert-CodeArtsPathIsGitIgnored `
            -RepositoryRoot $repo `
            -Path $evidenceBase `
            -Label 'CodeArts launcher evidence root'
        if ([string]::IsNullOrWhiteSpace($RunDirectory)) {
            $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
            $suffix = [Guid]::NewGuid().ToString('N').Substring(0, 12)
            $RunDirectory = Join-Path $evidenceBase "$stamp-$suffix"
        }
        $runPath = Assert-HarnessPathWithinRoot -Root $evidenceBase -Candidate $RunDirectory
        if (Test-Path -LiteralPath $runPath) {
            throw 'CodeArts launcher evidence directory already exists.'
        }
        [System.IO.Directory]::CreateDirectory($runPath) | Out-Null

        $receipt = [ordered]@{
            schema_version = '1.0'
            mode = 'CODEARTS_ENV_LAUNCHER'
            status = 'STARTED'
            repository_root = $repo
            secret_file = [System.IO.Path]::GetRelativePath($repo, $secretPath).Replace('\', '/')
            secret_values_retained = $false
            secret_acl = 'NOT_CHECKED'
            child_environment = [ordered]@{
                policy = 'EXPLICIT_ALLOWLIST_V1'
                status = 'NOT_BUILT'
                parent_environment_inherited = $false
                inherited_names = @()
                injected_names = @()
                fixed_names = @()
                rejected_proxy_names = @()
                values_recorded = $false
            }
            doctor = [ordered]@{
                started = $false
                exit_code = $null
                timed_out = $false
                timeout_seconds = $doctorTimeoutSeconds
                stdout = 'doctor.stdout.log'
                stderr = 'doctor.stderr.log'
            }
            runner = [ordered]@{
                started = $false
                exit_code = $null
                timed_out = $false
                timeout_seconds = $runnerTimeoutSeconds
                stdout = 'runner.stdout.log'
                stderr = 'runner.stderr.log'
                evidence_directory = 'runner'
            }
            launcher_stdout = 'launcher.stdout.log'
            launcher_stderr = 'launcher.stderr.log'
            credentials_cleared = $false
            started_at = (Get-Date).ToString('o')
            completed_at = $null
            error = $null
        }

        $environmentValues = Get-CodeArtsEnvironmentFromFile `
            -Path $secretPath `
            -RepositoryRoot $repo
        $secretValues = @(
            $environmentValues['CODEARTS_CLI_AK'],
            $environmentValues['CODEARTS_CLI_SK']
        )
        $receipt.secret_acl = 'CURRENT_USER_ONLY'
        $launcherStdout.Add('secret_file_validated')

        $childEnvironmentPolicy = New-CodeArtsSanitizedChildEnvironment `
            -Overrides @{
                CODEARTS_CLI_PATH = $environmentValues['CODEARTS_CLI_PATH']
                CODEARTS_CLI_AK = $environmentValues['CODEARTS_CLI_AK']
                CODEARTS_CLI_SK = $environmentValues['CODEARTS_CLI_SK']
            }
        $childEnvironment = $childEnvironmentPolicy.Values
        $receipt.child_environment.status = 'BUILT'
        $receipt.child_environment.inherited_names = @($childEnvironmentPolicy.InheritedNames)
        $receipt.child_environment.injected_names = @($childEnvironmentPolicy.InjectedNames)
        $receipt.child_environment.fixed_names = @($childEnvironmentPolicy.FixedNames)
        $receipt.child_environment.rejected_proxy_names = @($childEnvironmentPolicy.RejectedProxyNames)
        $python = (Get-Command python -ErrorAction Stop).Source
        $doctorScript = Join-Path $repo 'engineering\scripts\project_doctor.py'
        $receipt.doctor.started = $true
        $launcherStdout.Add('strict_doctor_started')
        $doctor = Invoke-CodeArtsSanitizedProcess `
            -FilePath $python `
            -ArgumentList @('-B', $doctorScript, '--codearts-runner', '--json') `
            -WorkingDirectory $repo `
            -Environment $childEnvironment `
            -TimeoutSeconds $doctorTimeoutSeconds
        $receipt.doctor.exit_code = $doctor.ExitCode
        $receipt.doctor.timed_out = $doctor.TimedOut
        Write-CodeArtsLauncherLog `
            -Path (Join-Path $runPath 'doctor.stdout.log') `
            -Text $doctor.Stdout `
            -SecretValues $secretValues
        Write-CodeArtsLauncherLog `
            -Path (Join-Path $runPath 'doctor.stderr.log') `
            -Text $doctor.Stderr `
            -SecretValues $secretValues
        $launcherStdout.Add("strict_doctor_completed exit=$($doctor.ExitCode)")
        if ($doctor.TimedOut) {
            throw "Strict CodeArts Doctor timed out after $doctorTimeoutSeconds seconds; runner was not started."
        }
        if ($doctor.ExitCode -ne 0) {
            throw "Strict CodeArts Doctor failed with exit code $($doctor.ExitCode); runner was not started."
        }

        $pwsh = (Get-Process -Id $PID).Path
        $runnerScript = Join-Path $repo 'engineering\tools\codearts-runner.ps1'
        $runnerEvidence = Join-Path $runPath 'runner'
        $receipt.runner.started = $true
        $launcherStdout.Add('runner_started')
        $runner = Invoke-CodeArtsSanitizedProcess `
            -FilePath $pwsh `
            -ArgumentList @(
                '-NoLogo',
                '-NoProfile',
                '-NonInteractive',
                '-File', $runnerScript,
                '-Execute',
                '-RepositoryRoot', $repo,
                '-CliPath', $environmentValues['CODEARTS_CLI_PATH'],
                '-EvidenceRoot', $evidenceBase,
                '-RunDirectory', $runnerEvidence
            ) `
            -WorkingDirectory $repo `
            -Environment $childEnvironment `
            -TimeoutSeconds $runnerTimeoutSeconds
        $receipt.runner.exit_code = $runner.ExitCode
        $receipt.runner.timed_out = $runner.TimedOut
        Write-CodeArtsLauncherLog `
            -Path (Join-Path $runPath 'runner.stdout.log') `
            -Text $runner.Stdout `
            -SecretValues $secretValues
        Write-CodeArtsLauncherLog `
            -Path (Join-Path $runPath 'runner.stderr.log') `
            -Text $runner.Stderr `
            -SecretValues $secretValues
        $launcherStdout.Add("runner_completed exit=$($runner.ExitCode)")
        if ($runner.TimedOut) {
            throw "CodeArts runner timed out after $runnerTimeoutSeconds seconds."
        }
        if ($runner.ExitCode -ne 0) {
            throw "CodeArts runner failed with exit code $($runner.ExitCode)."
        }

        $receipt.status = 'PASS'
        $finalMessage = "CODEARTS_ENV_LAUNCHER_PASS evidence=$runPath"
    }
}
catch {
    $safeError = ConvertTo-CodeArtsRedactedText `
        -Text $_.Exception.Message `
        -SecretValues $secretValues
    $pendingError = [System.InvalidOperationException]::new($safeError)
    $launcherStderr.Add($safeError)
    if ($null -ne $receipt) {
        $receipt.status = 'FAIL'
        $receipt.error = $safeError
    }
}
finally {
    Clear-CodeArtsProcessEnvironment
    foreach ($name in $requiredEnvironmentNames) {
        $processValues[$name] = $null
    }
    if ($null -ne $environmentValues) {
        foreach ($name in $requiredEnvironmentNames) {
            $environmentValues[$name] = ''
        }
    }
    if ($null -ne $childEnvironment) {
        foreach ($name in $requiredEnvironmentNames) {
            if ($childEnvironment.ContainsKey($name)) {
                $childEnvironment[$name] = ''
            }
        }
        $childEnvironment.Clear()
    }

    if ($null -ne $receipt -and -not [string]::IsNullOrWhiteSpace($runPath)) {
        $receipt.credentials_cleared = @(
            $requiredEnvironmentNames | Where-Object {
                -not [string]::IsNullOrEmpty(
                    [Environment]::GetEnvironmentVariable($_, 'Process')
                )
            }
        ).Count -eq 0
        $receipt.completed_at = (Get-Date).ToString('o')
        Write-CodeArtsLauncherLog `
            -Path (Join-Path $runPath 'launcher.stdout.log') `
            -Text ((@($launcherStdout) -join "`n") + $(if ($launcherStdout.Count -gt 0) { "`n" } else { '' })) `
            -SecretValues $secretValues
        Write-CodeArtsLauncherLog `
            -Path (Join-Path $runPath 'launcher.stderr.log') `
            -Text ((@($launcherStderr) -join "`n") + $(if ($launcherStderr.Count -gt 0) { "`n" } else { '' })) `
            -SecretValues $secretValues
        Write-CodeArtsLauncherReceipt `
            -Path (Join-Path $runPath 'launcher-receipt.json') `
            -Receipt $receipt
    }
    $secretValues = @()
    $childEnvironment = $null
    $childEnvironmentPolicy = $null
    $environmentValues = $null
}

if ($null -ne $pendingError) {
    throw $pendingError
}
Write-Output $finalMessage
