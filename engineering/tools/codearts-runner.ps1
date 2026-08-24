[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [switch]$Execute,

    [string]$RepositoryRoot,

    [string]$CliPath,

    [string]$EvidenceRoot,

    [string]$RunDirectory,

    [string]$ExpectedCliVersion = '26.8.8',

    [switch]$AllowIsolatedAuto
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$internalRoot = Join-Path $PSScriptRoot 'codearts-runner\internal'
. (Join-Path $internalRoot 'Harness.Common.ps1')

function Resolve-CodeArtsCliPath {
    param([string]$RequestedPath)

    if (-not [string]::IsNullOrWhiteSpace($RequestedPath)) {
        $requested = Resolve-HarnessFullPath -Path $RequestedPath
        if (Test-Path -LiteralPath $requested -PathType Leaf) {
            return $requested
        }
        throw "Requested CodeArts CLI does not exist: $requested"
    }

    $environmentPath = [Environment]::GetEnvironmentVariable('CODEARTS_CLI_PATH', 'Process')
    if (-not [string]::IsNullOrWhiteSpace($environmentPath)) {
        $resolvedEnvironmentPath = Resolve-HarnessFullPath -Path $environmentPath
        if (Test-Path -LiteralPath $resolvedEnvironmentPath -PathType Leaf) {
            return $resolvedEnvironmentPath
        }
        throw "CODEARTS_CLI_PATH does not point to a file: $resolvedEnvironmentPath"
    }

    $command = Get-Command codearts -ErrorAction SilentlyContinue
    if ($null -ne $command -and -not [string]::IsNullOrWhiteSpace($command.Source)) {
        return Resolve-HarnessFullPath -Path $command.Source
    }

    $userProfile = [Environment]::GetFolderPath([Environment+SpecialFolder]::UserProfile)
    if (-not [string]::IsNullOrWhiteSpace($userProfile)) {
        $candidate = Join-Path $userProfile '.codeartsdoer\installers\codearts.cmd'
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            return Resolve-HarnessFullPath -Path $candidate
        }
    }

    throw 'CodeArts CLI was not found. Pass -CliPath or set process-local CODEARTS_CLI_PATH.'
}

if (-not $Execute) {
    throw 'CodeArts was not started. Explicit -Execute is required.'
}
if ($MyInvocation.InvocationName -eq '.') {
    throw 'Do not dot-source this runner. Start it with pwsh -File so credentials remain process-local.'
}

if ([string]::IsNullOrWhiteSpace($RepositoryRoot)) {
    $RepositoryRoot = Join-Path $PSScriptRoot '..\..'
}
$repo = Resolve-HarnessFullPath -Path $RepositoryRoot
$prompt = Join-Path $repo 'engineering\templates\codearts-readonly-audit-prompt.md'
$allowedBash = Join-Path $repo 'engineering\templates\codearts-readonly-allowed-bash.txt'
$title = 'AIoT repository HARNESS_AUDIT'
$message = 'MODE=HARNESS_AUDIT。执行仓库通用只读 Engineering Harness 验收；严格使用两个 canonical 附件与唯一命令白名单，依次调用 inspect-aiot-project 和 verify-engineering-change；禁止设备分类、Git 可见修改、外部网络、云端、串口、烧录、RESET 与实体操作。'
$permissionMode = if ($AllowIsolatedAuto) { 'AUTO' } else { 'SANDBOX' }
$executionBoundary = if ($AllowIsolatedAuto) {
    'POST_RUN_DETECTION_ONLY_NOT_A_SECURITY_BOUNDARY'
}
else {
    'CLI_SANDBOX_REQUESTED_PLUS_POST_RUN_VERIFICATION'
}
if ([string]::IsNullOrWhiteSpace($EvidenceRoot)) {
    $EvidenceRoot = Join-Path $repo '.local\codearts-runs'
}

$cli = Resolve-CodeArtsCliPath -RequestedPath $CliPath
$prompt = Resolve-HarnessFullPath -Path $prompt
$allowedBash = Resolve-HarnessFullPath -Path $allowedBash
$evidenceBase = Assert-HarnessPathWithinRoot -Root $repo -Candidate $EvidenceRoot

foreach ($path in @($repo, $cli, $prompt, $allowedBash)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required path does not exist: $path"
    }
}

$allowedCommandLines = @(
    Get-Content -LiteralPath $allowedBash -Encoding UTF8 |
        Where-Object { -not [string]::IsNullOrWhiteSpace($_) -and -not $_.TrimStart().StartsWith('#') }
)
if ($allowedCommandLines.Count -eq 0) {
    throw 'The bash allowlist must contain at least one command.'
}
if (@($allowedCommandLines | Group-Object | Where-Object { $_.Count -gt 1 }).Count -gt 0) {
    throw 'The bash allowlist contains duplicate commands.'
}
foreach ($allowedCommand in $allowedCommandLines) {
    if ($allowedCommand -ne $allowedCommand.TrimEnd()) {
        throw "The bash allowlist contains trailing whitespace: $allowedCommand"
    }
    if ($allowedCommand.Contains('\n', [System.StringComparison]::Ordinal)) {
        throw "The Windows CodeArts command allowlist cannot contain a literal \\n sequence: $allowedCommand"
    }
}

$accessKey = [Environment]::GetEnvironmentVariable('CODEARTS_CLI_AK', 'Process')
$secretKey = [Environment]::GetEnvironmentVariable('CODEARTS_CLI_SK', 'Process')
if ([string]::IsNullOrWhiteSpace($accessKey) -or [string]::IsNullOrWhiteSpace($secretKey)) {
    throw 'CODEARTS_CLI_AK and CODEARTS_CLI_SK must exist in this temporary process.'
}
if ($accessKey -ne $accessKey.Trim() -or $secretKey -ne $secretKey.Trim()) {
    throw 'Credential values must not contain leading or trailing whitespace.'
}
if ($accessKey.Length -lt 8 -or $secretKey.Length -lt 8) {
    throw 'Credential values are unexpectedly short; refusing to run.'
}
$secretValues = @($accessKey, $secretKey)

# Remove credentials from the supervisor before it starts Git or checker children.
[Environment]::SetEnvironmentVariable('CODEARTS_CLI_AK', $null, 'Process')
[Environment]::SetEnvironmentVariable('CODEARTS_CLI_SK', $null, 'Process')

$inputFiles = @($prompt, $allowedBash)
foreach ($inputFile in $inputFiles) {
    if (-not (Test-Path -LiteralPath $inputFile -PathType Leaf)) {
        throw "Attachment is not a file: $inputFile"
    }
    if (Test-HarnessFileContainsSecretValue -Path $inputFile -SecretValues $secretValues) {
        throw "Credential value detected in input file; audit was not started: $inputFile"
    }
}
foreach ($secret in $secretValues) {
    if ($message.Contains($secret, [System.StringComparison]::Ordinal) -or
        $title.Contains($secret, [System.StringComparison]::Ordinal)) {
        throw 'Credential value detected in message/title; audit was not started.'
    }
}

$ignoreCheck = Invoke-HarnessGit `
    -RepositoryRoot $repo `
    -ArgumentList @('check-ignore', '-q', '--', $evidenceBase)
if ($ignoreCheck.ExitCode -ne 0) {
    throw "Evidence root is not ignored by Git: $evidenceBase"
}

$cachedDiff = Invoke-HarnessGit -RepositoryRoot $repo -ArgumentList @('diff', '--cached', '--quiet')
if ($cachedDiff.ExitCode -ne 0) {
    throw 'Staged changes are not supported by this clone-and-overlay isolation runner.'
}

if ([string]::IsNullOrWhiteSpace($RunDirectory)) {
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $runDirectory = Join-Path $evidenceBase "$stamp-readonly-audit"
}
else {
    $runDirectory = Assert-HarnessPathWithinRoot -Root $evidenceBase -Candidate $RunDirectory
}
$runNonce = [Guid]::NewGuid().ToString('N')
$effectiveMessage = "$message RUN_NONCE=$runNonce"
$workspace = Join-Path $runDirectory 'ws'
$auditInput = Join-Path $workspace '.local\codearts-audit-input'

if (Test-Path -LiteralPath $runDirectory) {
    throw "Evidence directory already exists: $runDirectory"
}
[System.IO.Directory]::CreateDirectory($runDirectory) | Out-Null

$sourceBefore = Write-HarnessGitSnapshot `
    -RepositoryRoot $repo `
    -OutputDirectory $runDirectory `
    -Label 'source-before'

$git = (Get-Command git -ErrorAction Stop).Source
$clone = Invoke-HarnessProcess `
    -FilePath $git `
    -ArgumentList @('clone', '--local', '--no-hardlinks', '--quiet', $repo, $workspace) `
    -WorkingDirectory $runDirectory
Write-HarnessText -Path (Join-Path $runDirectory 'clone.stderr.log') -Text $clone.Stderr
if ($clone.ExitCode -ne 0) {
    throw "Failed to create isolated clone. exit=$($clone.ExitCode)"
}

$remoteRemove = Invoke-HarnessGit -RepositoryRoot $workspace -ArgumentList @('remote', 'remove', 'origin')
if ($remoteRemove.ExitCode -ne 0) {
    throw "Failed to remove isolated clone origin. exit=$($remoteRemove.ExitCode)"
}
$fsCacheDisable = Invoke-HarnessGit -RepositoryRoot $workspace -ArgumentList @('config', 'core.fscache', 'false')
if ($fsCacheDisable.ExitCode -ne 0) {
    throw "Failed to disable Git filesystem cache in isolated clone. exit=$($fsCacheDisable.ExitCode)"
}

$visiblePaths = Get-HarnessGitVisiblePaths -RepositoryRoot $repo
foreach ($relativePath in $visiblePaths) {
    $sourcePath = Join-Path $repo $relativePath
    $destinationPath = Join-Path $workspace $relativePath
    $destinationFull = Assert-HarnessPathWithinRoot -Root $workspace -Candidate $destinationPath

    if (Test-Path -LiteralPath $sourcePath -PathType Leaf) {
        [System.IO.Directory]::CreateDirectory((Split-Path -Parent $destinationFull)) | Out-Null
        Copy-Item -LiteralPath $sourcePath -Destination $destinationFull -Force
    }
    elseif (Test-Path -LiteralPath $sourcePath -PathType Container) {
        throw "Submodule/directory entry is not supported by this isolation runner: $relativePath"
    }
    elseif (Test-Path -LiteralPath $destinationFull -PathType Leaf) {
        Remove-Item -LiteralPath $destinationFull -Force
    }
    elseif (Test-Path -LiteralPath $destinationFull -PathType Container) {
        throw "Refusing recursive deletion for missing source path: $relativePath"
    }
}

# Refresh only content-identical paths whose Windows stat metadata looks modified.
$copyStatusProbe = Invoke-HarnessGit `
    -RepositoryRoot $workspace `
    -ArgumentList @('-c', 'core.quotepath=false', 'status', '--porcelain=v1', '-uall') `
    -RequireSuccess
$copyDiffNamesProbe = Invoke-HarnessGit `
    -RepositoryRoot $workspace `
    -ArgumentList @('-c', 'core.quotepath=false', 'diff', '--name-only', 'HEAD', '--') `
    -RequireSuccess
$actualChangedPaths = [System.Collections.Generic.HashSet[string]]::new(
    [System.StringComparer]::Ordinal
)
foreach ($path in (ConvertTo-HarnessLines -Text $copyDiffNamesProbe.Stdout)) {
    [void]$actualChangedPaths.Add($path)
}
foreach ($line in (ConvertTo-HarnessLines -Text $copyStatusProbe.Stdout)) {
    if ($line.Length -lt 4 -or $line.StartsWith('??')) {
        continue
    }
    $relativePath = $line.Substring(3)
    if ($relativePath.Contains(' -> ')) {
        throw "Rename status is not supported by the isolation runner: $relativePath"
    }
    if ($actualChangedPaths.Contains($relativePath)) {
        continue
    }
    $refresh = Invoke-HarnessGit -RepositoryRoot $workspace -ArgumentList @('add', '--', $relativePath)
    if ($refresh.ExitCode -ne 0) {
        throw "Failed to refresh content-identical clone path: $relativePath"
    }
}
$copyCachedDiff = Invoke-HarnessGit -RepositoryRoot $workspace -ArgumentList @('diff', '--cached', '--quiet')
if ($copyCachedDiff.ExitCode -ne 0) {
    throw 'Clone stat refresh unexpectedly staged content.'
}

$copyBefore = Write-HarnessGitSnapshot `
    -RepositoryRoot $workspace `
    -OutputDirectory $runDirectory `
    -Label 'copy-before'
$sourceStable = Write-HarnessGitSnapshot `
    -RepositoryRoot $repo `
    -OutputDirectory $runDirectory `
    -Label 'source-pre-run'

$preRunPairs = @(
    [ordered]@{ left = $sourceBefore.Status; right = $sourceStable.Status; label = 'source status stable during isolation' }
    [ordered]@{ left = $sourceBefore.Diff; right = $sourceStable.Diff; label = 'source diff stable during isolation' }
    [ordered]@{ left = $sourceBefore.Tree; right = $sourceStable.Tree; label = 'source tree stable during isolation' }
    [ordered]@{ left = $sourceStable.Status; right = $copyBefore.Status; label = 'source/copy status match before run' }
    [ordered]@{ left = $sourceStable.Diff; right = $copyBefore.Diff; label = 'source/copy diff match before run' }
    [ordered]@{ left = $sourceStable.Tree; right = $copyBefore.Tree; label = 'source/copy tree match before run' }
)
foreach ($pair in $preRunPairs) {
    $leftHash = (Get-FileHash -LiteralPath $pair.left -Algorithm SHA256).Hash
    $rightHash = (Get-FileHash -LiteralPath $pair.right -Algorithm SHA256).Hash
    if ($leftHash -ne $rightHash) {
        throw "Pre-run isolation mismatch: $($pair.label)"
    }
}

[System.IO.Directory]::CreateDirectory($auditInput) | Out-Null
$evidencePrompt = Join-Path $runDirectory 'audit-prompt.md'
$evidenceAllowed = Join-Path $runDirectory 'allowed-bash.txt'
Copy-Item -LiteralPath $prompt -Destination $evidencePrompt -Force
Copy-Item -LiteralPath $allowedBash -Destination $evidenceAllowed -Force

$workerAttachments = [System.Collections.Generic.List[string]]::new()
$promptInWorkspace = Join-Path $auditInput 'audit-prompt.md'
$allowedInWorkspace = Join-Path $auditInput 'allowed-bash.txt'
Copy-Item -LiteralPath $prompt -Destination $promptInWorkspace -Force
Copy-Item -LiteralPath $allowedBash -Destination $allowedInWorkspace -Force
$workerAttachments.Add($promptInWorkspace)
$workerAttachments.Add($allowedInWorkspace)

$attachmentManifest = @(
    [ordered]@{
        role = 'PROMPT'
        filename = 'audit-prompt.md'
        source_relative_path = 'engineering/templates/codearts-readonly-audit-prompt.md'
        workspace_relative_path = '.local/codearts-audit-input/audit-prompt.md'
        sha256 = (Get-FileHash -LiteralPath $prompt -Algorithm SHA256).Hash.ToLowerInvariant()
    }
    [ordered]@{
        role = 'BASH_ALLOWLIST'
        filename = 'allowed-bash.txt'
        source_relative_path = 'engineering/templates/codearts-readonly-allowed-bash.txt'
        workspace_relative_path = '.local/codearts-audit-input/allowed-bash.txt'
        sha256 = (Get-FileHash -LiteralPath $allowedBash -Algorithm SHA256).Hash.ToLowerInvariant()
    }
)

$runnerManifest = [ordered]@{
    schema_version = '1.0'
    mode = 'READ_ONLY_AUDIT'
    task_mode = 'HARNESS_AUDIT'
    permission_mode = $permissionMode
    execution_boundary = $executionBoundary
    prompt_sha256 = (Get-FileHash -LiteralPath $prompt -Algorithm SHA256).Hash.ToLowerInvariant()
    allowed_bash_sha256 = (Get-FileHash -LiteralPath $allowedBash -Algorithm SHA256).Hash.ToLowerInvariant()
    attachments = $attachmentManifest
    expected_skills = @('inspect-aiot-project', 'verify-engineering-change')
    allowed_tools = @('skill', 'read', 'bash', 'todowrite')
    expected_cli_version = $ExpectedCliVersion
    run_nonce = $runNonce
    raw_cli_stdout = 'codearts-run.stdout.log'
    output_completeness = 'RAW_JSONL_TOOL_STATUS_ONLY_COMMAND_STDOUT_MAY_BE_TRUNCATED'
    created_at = (Get-Date).ToString('o')
}
Write-HarnessText `
    -Path (Join-Path $runDirectory 'runner-manifest.json') `
    -Text (($runnerManifest | ConvertTo-Json -Depth 20) + "`n")

$rawJsonl = Join-Path $runDirectory 'codearts-audit.raw.jsonl'
$runStdout = Join-Path $runDirectory 'codearts-run.stdout.log'
$runStderr = Join-Path $runDirectory 'codearts-audit.stderr.log'
$sessionExport = Join-Path $runDirectory 'codearts-session-export.json'
$exportStderr = Join-Path $runDirectory 'codearts-session-export.stderr.log'
$workerResult = Join-Path $runDirectory 'worker-result.json'
$workerStdout = Join-Path $runDirectory 'worker.stdout.log'
$workerStderr = Join-Path $runDirectory 'worker.stderr.log'
$workerAttachmentList = Join-Path $runDirectory 'worker-attachments.txt'
Write-HarnessText -Path $workerAttachmentList -Text ((@($workerAttachments) -join "`n") + "`n")

$workerScript = Join-Path $internalRoot 'Invoke-CodeArtsWorker.ps1'
$pwsh = (Get-Process -Id $PID).Path
$workerArguments = @(
    '-NoLogo', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
    '-File', $workerScript,
    '-CliPath', $cli,
        '-WorkspaceRoot', $workspace,
        '-Message', $effectiveMessage,
        '-Title', $title,
        '-PermissionMode', $permissionMode,
        '-RawJsonl', $rawJsonl,
        '-RunStdout', $runStdout,
    '-RunStderr', $runStderr,
    '-SessionExport', $sessionExport,
    '-ExportStderr', $exportStderr,
    '-WorkerResult', $workerResult,
    '-AttachmentListFile', $workerAttachmentList
)

$worker = Invoke-HarnessProcess `
    -FilePath $pwsh `
    -ArgumentList $workerArguments `
    -WorkingDirectory $workspace `
    -EnvironmentOverrides @{
        CODEARTS_CLI_AK = $accessKey
        CODEARTS_CLI_SK = $secretKey
    }
Write-HarnessText -Path $workerStdout -Text $worker.Stdout
Write-HarnessText -Path $workerStderr -Text $worker.Stderr

$credentialOutputFiles = @(
    $rawJsonl, $runStdout, $runStderr, $sessionExport, $exportStderr,
    $workerResult, $workerStdout, $workerStderr
) | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf }
$credentialLeaks = @(
    $credentialOutputFiles |
        Where-Object { Test-HarnessFileContainsSecretValue -Path $_ -SecretValues $secretValues }
)
$credentialScanPath = Join-Path $runDirectory 'credential-value-scan.json'
if ($credentialLeaks.Count -gt 0) {
    foreach ($leakedFile in $credentialLeaks) {
        $validatedLeak = Assert-HarnessPathWithinRoot -Root $runDirectory -Candidate $leakedFile
        Remove-Item -LiteralPath $validatedLeak -Force
    }
    $credentialResult = [ordered]@{
        status = 'FAIL'
        retained_secret_values = $false
        removed_file_count = $credentialLeaks.Count
        values_printed = $false
        checked_at = (Get-Date).ToString('o')
    }
    Write-HarnessText -Path $credentialScanPath -Text (($credentialResult | ConvertTo-Json -Depth 10) + "`n")
    throw 'Credential value appeared in CodeArts output; affected evidence files were removed.'
}
else {
    $credentialResult = [ordered]@{
        status = 'PASS'
        checked_file_count = $credentialOutputFiles.Count
        retained_secret_values = $false
        values_printed = $false
        checked_at = (Get-Date).ToString('o')
    }
    Write-HarnessText -Path $credentialScanPath -Text (($credentialResult | ConvertTo-Json -Depth 10) + "`n")
}

$accessKey = $null
$secretKey = $null
$secretValues = @()

$copyAfter = Write-HarnessGitSnapshot `
    -RepositoryRoot $workspace `
    -OutputDirectory $runDirectory `
    -Label 'copy-after'
$sourceAfter = Write-HarnessGitSnapshot `
    -RepositoryRoot $repo `
    -OutputDirectory $runDirectory `
    -Label 'source-after'

$integrityPairs = @(
    [ordered]@{ label = 'source-status-before-after'; left = 'source-before-status.txt'; right = 'source-after-status.txt' }
    [ordered]@{ label = 'source-diff-before-after'; left = 'source-before-diff.patch'; right = 'source-after-diff.patch' }
    [ordered]@{ label = 'source-tree-before-after'; left = 'source-before-tree.sha256'; right = 'source-after-tree.sha256' }
    [ordered]@{ label = 'copy-status-before-after'; left = 'copy-before-status.txt'; right = 'copy-after-status.txt' }
    [ordered]@{ label = 'copy-diff-before-after'; left = 'copy-before-diff.patch'; right = 'copy-after-diff.patch' }
    [ordered]@{ label = 'copy-tree-before-after'; left = 'copy-before-tree.sha256'; right = 'copy-after-tree.sha256' }
    [ordered]@{ label = 'source-copy-status-after'; left = 'source-after-status.txt'; right = 'copy-after-status.txt' }
    [ordered]@{ label = 'source-copy-diff-after'; left = 'source-after-diff.patch'; right = 'copy-after-diff.patch' }
    [ordered]@{ label = 'source-copy-tree-after'; left = 'source-after-tree.sha256'; right = 'copy-after-tree.sha256' }
    [ordered]@{ label = 'source-head-before-after'; left = 'source-before-head.txt'; right = 'source-after-head.txt' }
    [ordered]@{ label = 'copy-head-before-after'; left = 'copy-before-head.txt'; right = 'copy-after-head.txt' }
)
$integrityMap = [ordered]@{
    pairs = $integrityPairs
    created_at = (Get-Date).ToString('o')
}
$integrityMapFile = Join-Path $runDirectory 'integrity-map.json'
Write-HarnessText -Path $integrityMapFile -Text (($integrityMap | ConvertTo-Json -Depth 20) + "`n")

$verdictFile = Join-Path $runDirectory 'harness-verdict.json'
$checkerScript = Join-Path $internalRoot 'Test-CodeArtsAuditEvidence.ps1'
$checker = Invoke-HarnessProcess `
    -FilePath $pwsh `
    -ArgumentList @(
        '-NoLogo', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
        '-File', $checkerScript,
        '-RawJsonl', $rawJsonl,
        '-SessionExport', $sessionExport,
        '-AllowedBashFile', $evidenceAllowed,
        '-WorkspaceRoot', $workspace,
        '-ExpectedMessage', $effectiveMessage,
        '-ExpectedCliVersion', $ExpectedCliVersion,
        '-RunnerManifestFile', (Join-Path $runDirectory 'runner-manifest.json'),
        '-WorkerResultFile', $workerResult,
        '-IntegrityMapFile', $integrityMapFile,
        '-CredentialScanFile', $credentialScanPath,
        '-VerdictFile', $verdictFile
    ) `
    -WorkingDirectory $runDirectory
Write-HarnessText -Path (Join-Path $runDirectory 'checker.stdout.log') -Text $checker.Stdout
Write-HarnessText -Path (Join-Path $runDirectory 'checker.stderr.log') -Text $checker.Stderr

$summary = [ordered]@{
    schema_version = '1.0'
    mode = 'READ_ONLY_AUDIT'
    task_mode = 'HARNESS_AUDIT'
    permission_mode = $permissionMode
    execution_boundary = $executionBoundary
    worker_exit_code = $worker.ExitCode
    checker_exit_code = $checker.ExitCode
    verdict_file = 'harness-verdict.json'
    raw_cli_stdout_file = 'codearts-run.stdout.log'
    jsonl_event_file = 'codearts-audit.raw.jsonl'
    credentials_retained_by_supervisor = $false
    engineering_result_semantics = 'EVIDENCE_INPUT_ONLY_NO_AUTOMATIC_TASK_COMPLETION'
    completed_at = (Get-Date).ToString('o')
}
Write-HarnessText -Path (Join-Path $runDirectory 'runner-summary.json') -Text (($summary | ConvertTo-Json -Depth 10) + "`n")

if ($worker.ExitCode -ne 0 -or $checker.ExitCode -ne 0) {
    throw "CodeArts Harness failed. evidence=$runDirectory worker=$($worker.ExitCode) checker=$($checker.ExitCode)"
}

Write-Output "CODEARTS_HARNESS_PASS evidence=$runDirectory"
