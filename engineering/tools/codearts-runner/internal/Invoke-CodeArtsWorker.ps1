[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$CliPath,

    [Parameter(Mandatory)]
    [string]$WorkspaceRoot,

    [Parameter(Mandatory)]
    [string]$Message,

    [Parameter(Mandatory)]
    [string]$Title,

    [Parameter(Mandatory)]
    [ValidateSet('SANDBOX', 'AUTO')]
    [string]$PermissionMode,

    [Parameter(Mandatory)]
    [string]$RawJsonl,

    [Parameter(Mandatory)]
    [string]$RunStdout,

    [Parameter(Mandatory)]
    [string]$RunStderr,

    [Parameter(Mandatory)]
    [string]$SessionExport,

    [Parameter(Mandatory)]
    [string]$ExportStderr,

    [Parameter(Mandatory)]
    [string]$WorkerResult,

    [Parameter(Mandatory)]
    [string]$AttachmentListFile
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot 'Harness.Common.ps1')

$accessKeyPresent = -not [string]::IsNullOrWhiteSpace(
    [Environment]::GetEnvironmentVariable('CODEARTS_CLI_AK', 'Process')
)
$secretKeyPresent = -not [string]::IsNullOrWhiteSpace(
    [Environment]::GetEnvironmentVariable('CODEARTS_CLI_SK', 'Process')
)
if (-not ($accessKeyPresent -and $secretKeyPresent)) {
    throw 'Worker authentication environment is incomplete.'
}

$workspace = Resolve-HarnessFullPath -Path $WorkspaceRoot
$cli = Resolve-HarnessFullPath -Path $CliPath
if (-not (Test-Path -LiteralPath $cli -PathType Leaf)) {
    throw "CodeArts launcher does not exist: $cli"
}
$attachmentList = Resolve-HarnessFullPath -Path $AttachmentListFile
if (-not (Test-Path -LiteralPath $attachmentList -PathType Leaf)) {
    throw "Attachment list does not exist: $attachmentList"
}
$attachmentFiles = @(
    Get-Content -LiteralPath $attachmentList -Encoding UTF8 |
        Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
)
if ($attachmentFiles.Count -eq 0) {
    throw 'Attachment list is empty.'
}
$expectedAttachmentPaths = @(
    (Join-Path $workspace '.local\codearts-audit-input\audit-prompt.md'),
    (Join-Path $workspace '.local\codearts-audit-input\allowed-bash.txt')
)
if ($attachmentFiles.Count -ne $expectedAttachmentPaths.Count) {
    throw "Canonical HARNESS_AUDIT requires exactly two attachments; observed $($attachmentFiles.Count)."
}
for ($index = 0; $index -lt $attachmentFiles.Count; $index++) {
    $attachment = Resolve-HarnessFullPath -Path $attachmentFiles[$index]
    $expectedAttachment = Resolve-HarnessFullPath -Path $expectedAttachmentPaths[$index]
    if (-not $attachment.Equals($expectedAttachment, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Attachment does not match canonical path at index ${index}: $attachment"
    }
    if (-not (Test-HarnessPathWithinRoot -Root $workspace -Candidate $attachment)) {
        throw "Attachment escapes the isolated workspace: $attachment"
    }
    if (-not (Test-Path -LiteralPath $attachment -PathType Leaf)) {
        throw "Attachment does not exist: $attachment"
    }
}

$sessionId = $null
$runExitCode = $null
$exportExitCode = $null
$permissionArgument = if ($PermissionMode -eq 'AUTO') { '--auto' } else { '--sandbox' }
try {
    Push-Location $workspace
    try {
        # The concrete one-line message is deliberately the first positional argument.
        # Array-valued -f/--file is placed last so it cannot consume the task prompt.
        $runArguments = @(
            'run'
            $Message
            '--format'
            'json'
            $permissionArgument
            '--title'
            $Title
            '-f'
        ) + @($attachmentFiles)

        & $cli @runArguments 1> $RunStdout 2> $RunStderr
        $runExitCode = $LASTEXITCODE
    }
    finally {
        Pop-Location
    }

    # CodeArts 26.8.8 can prepend quota/queue notices to stdout even with
    # --format json. Preserve that byte stream separately and derive strict
    # JSONL without discarding the original evidence.
    $jsonLines = [System.Collections.Generic.List[string]]::new()
    $events = [System.Collections.Generic.List[object]]::new()
    $stdoutLineCount = 0
    $nonJsonStdoutLineCount = 0
    if (Test-Path -LiteralPath $RunStdout -PathType Leaf) {
        foreach ($line in [System.IO.File]::ReadLines($RunStdout)) {
            $stdoutLineCount++
            if ([string]::IsNullOrWhiteSpace($line)) {
                $nonJsonStdoutLineCount++
                continue
            }
            try {
                $event = $line | ConvertFrom-Json -Depth 100 -ErrorAction Stop
                $events.Add($event)
                $jsonLines.Add($line)
            }
            catch {
                $nonJsonStdoutLineCount++
            }
        }
    }
    $jsonlText = if ($jsonLines.Count -gt 0) { ($jsonLines -join "`n") + "`n" } else { '' }
    Write-HarnessText -Path $RawJsonl -Text $jsonlText

    $sessionIds = [System.Collections.Generic.HashSet[string]]::new(
        [System.StringComparer]::Ordinal
    )
    foreach ($event in $events) {
        $candidate = [string](Get-HarnessPropertyValue -InputObject $event -Name 'sessionID')
        if ($candidate -match '^ses_[A-Za-z0-9]{20,}$') {
            [void]$sessionIds.Add($candidate)
        }
    }

    if ($sessionIds.Count -eq 1) {
        $sessionId = @($sessionIds)[0]
        # Export while the same short-lived authenticated worker is still alive.
        & $cli export $sessionId 1> $SessionExport 2> $ExportStderr
        $exportExitCode = $LASTEXITCODE
    }
    else {
        $exportExitCode = 42
        Write-HarnessText `
            -Path $ExportStderr `
            -Text "Session export skipped: expected exactly one valid session ID, observed $($sessionIds.Count).`n"
    }

    $result = [ordered]@{
        run_exit_code = $runExitCode
        export_exit_code = $exportExitCode
        session_id = $sessionId
        session_id_count = $sessionIds.Count
        raw_stdout_preserved = (Test-Path -LiteralPath $RunStdout -PathType Leaf)
        stdout_line_count = $stdoutLineCount
        json_event_line_count = $jsonLines.Count
        non_json_stdout_line_count = $nonJsonStdoutLineCount
        permission_mode = $PermissionMode
        execution_boundary = if ($PermissionMode -eq 'AUTO') {
            'POST_RUN_DETECTION_ONLY_NOT_A_SECURITY_BOUNDARY'
        }
        else {
            'CLI_SANDBOX_REQUESTED_PLUS_POST_RUN_VERIFICATION'
        }
        completed_at = (Get-Date).ToString('o')
    }
    Write-HarnessText -Path $WorkerResult -Text (($result | ConvertTo-Json -Depth 10) + "`n")

    if ($runExitCode -ne 0 -or $exportExitCode -ne 0 -or $sessionIds.Count -ne 1) {
        exit 43
    }
    exit 0
}
finally {
    [Environment]::SetEnvironmentVariable('CODEARTS_CLI_AK', $null, 'Process')
    [Environment]::SetEnvironmentVariable('CODEARTS_CLI_SK', $null, 'Process')
}
