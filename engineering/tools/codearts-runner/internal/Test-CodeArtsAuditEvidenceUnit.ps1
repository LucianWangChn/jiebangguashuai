[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot 'Harness.Common.ps1')

$repo = Resolve-HarnessFullPath -Path (Join-Path $PSScriptRoot '..\..\..\..')
$selfTestBase = Join-Path $repo '.local\codearts-audit-evidence-unit'
$run = Join-Path $selfTestBase ([Guid]::NewGuid().ToString('N'))
$validatedRun = Assert-HarnessPathWithinRoot -Root $selfTestBase -Candidate $run
[System.IO.Directory]::CreateDirectory($validatedRun) | Out-Null

function Assert-RunnerTest {
    param(
        [Parameter(Mandatory)]
        [bool]$Condition,

        [Parameter(Mandatory)]
        [string]$Message
    )

    if (-not $Condition) {
        throw "CodeArts audit evidence unit test failed: $Message"
    }
}

try {
    $gitRepo = Join-Path $validatedRun 'git-fixture'
    [System.IO.Directory]::CreateDirectory($gitRepo) | Out-Null
    $git = (Get-Command git -ErrorAction Stop).Source
    foreach ($arguments in @(
            @('init', '--quiet', $gitRepo),
            @('-C', $gitRepo, 'config', 'user.email', 'checker-unit@example.invalid'),
            @('-C', $gitRepo, 'config', 'user.name', 'CodeArts Checker Unit')
        )) {
        $result = Invoke-HarnessProcess -FilePath $git -ArgumentList $arguments -WorkingDirectory $validatedRun
        Assert-RunnerTest -Condition ($result.ExitCode -eq 0) -Message "git setup failed: $($arguments -join ' ')"
    }

    Write-HarnessText -Path (Join-Path $gitRepo 'tracked.txt') -Text "tracked`n"
    foreach ($arguments in @(
            @('-C', $gitRepo, 'add', '--', 'tracked.txt'),
            @('-C', $gitRepo, 'commit', '--quiet', '-m', 'fixture')
        )) {
        $result = Invoke-HarnessProcess -FilePath $git -ArgumentList $arguments -WorkingDirectory $validatedRun
        Assert-RunnerTest -Condition ($result.ExitCode -eq 0) -Message "git fixture commit failed: $($arguments -join ' ')"
    }

    Write-HarnessText -Path (Join-Path $gitRepo 'nested\one.txt') -Text "one`n"
    Write-HarnessText -Path (Join-Path $gitRepo 'nested\two.txt') -Text "two`n"
    $snapshotDir = Join-Path $validatedRun 'snapshot'
    $null = Write-HarnessGitSnapshot -RepositoryRoot $gitRepo -OutputDirectory $snapshotDir -Label 'fixture'
    $metadata = Get-Content -LiteralPath (Join-Path $snapshotDir 'fixture-metadata.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    Assert-RunnerTest -Condition ([int]$metadata.visible_file_count -eq 3) -Message 'tracked plus two untracked files were not inventoried exactly'
    Assert-RunnerTest -Condition ([int]$metadata.status_path_count -eq 2) -Message 'porcelain -uall did not expose both untracked files'

    $secret = 'unit-secret-value-12345'
    $utf8Secret = Join-Path $validatedRun 'secret-utf8.txt'
    $utf16Secret = Join-Path $validatedRun 'secret-utf16.txt'
    [System.IO.File]::WriteAllText($utf8Secret, $secret, [System.Text.UTF8Encoding]::new($false))
    [System.IO.File]::WriteAllText($utf16Secret, $secret, [System.Text.Encoding]::Unicode)
    Assert-RunnerTest -Condition (Test-HarnessFileContainsSecretValue -Path $utf8Secret -SecretValues @($secret)) -Message 'UTF-8 secret scan missed a value'
    Assert-RunnerTest -Condition (Test-HarnessFileContainsSecretValue -Path $utf16Secret -SecretValues @($secret)) -Message 'UTF-16 secret scan missed a value'

    $checkerFixture = Join-Path $validatedRun 'checker-fixture'
    $workspace = Join-Path $checkerFixture 'workspace'
    [System.IO.Directory]::CreateDirectory($workspace) | Out-Null
    $requiredFixtureReads = @(
        'README.md',
        '.gitignore',
        '.env.example',
        'AGENTS.md',
        'book/AGENTS.md',
        'book/CURRENT_STATE.md',
        'book/project.json',
        'book/ROADMAP.md',
        'engineering/README.md',
        'engineering/registry/capabilities.yaml',
        'engineering/registry/interfaces.yaml',
        'engineering/registry/environments.yaml',
        'engineering/tools/codearts-env-launcher.ps1',
        'engineering/tests/test_codearts_env_launcher.py',
        '.codeartsdoer/rule/aiot-engineering.mdc',
        '.codeartsdoer/skills/record-engineering-memory/SKILL.md'
    )
    foreach ($relativePath in $requiredFixtureReads) {
        $fixtureText = if ($relativePath -eq 'book/project.json') {
            "{`"active_task`":null}`n"
        }
        else {
            "fixture`n"
        }
        Write-HarnessText -Path (Join-Path $workspace $relativePath) -Text $fixtureText
    }

    $session = 'ses_1234567890abcdefghijklmnop'
    $message = 'checker unit task message'
    $command = 'echo audit'
    $templateRoot = Join-Path $workspace 'engineering\templates'
    $auditInput = Join-Path $workspace '.local\codearts-audit-input'
    $canonicalPrompt = Join-Path $templateRoot 'codearts-readonly-audit-prompt.md'
    $canonicalAllowlist = Join-Path $templateRoot 'codearts-readonly-allowed-bash.txt'
    $attachedPrompt = Join-Path $auditInput 'audit-prompt.md'
    $attachedAllowlist = Join-Path $auditInput 'allowed-bash.txt'
    $promptText = "MODE=HARNESS_AUDIT`n"
    $allowlistText = "$command`n"
    Write-HarnessText -Path $canonicalPrompt -Text $promptText
    Write-HarnessText -Path $canonicalAllowlist -Text $allowlistText
    Write-HarnessText -Path $attachedPrompt -Text $promptText
    Write-HarnessText -Path $attachedAllowlist -Text $allowlistText
    $promptHash = (Get-FileHash -LiteralPath $canonicalPrompt -Algorithm SHA256).Hash.ToLowerInvariant()
    $allowlistHash = (Get-FileHash -LiteralPath $canonicalAllowlist -Algorithm SHA256).Hash.ToLowerInvariant()
    $events = @(
        [ordered]@{ sessionID = $session; type = 'message'; content = $message },
        [ordered]@{ sessionID = $session; part = [ordered]@{ sessionID = $session; callID = 'skill-1'; tool = 'skill'; state = [ordered]@{ status = 'completed'; input = [ordered]@{ name = 'inspect-aiot-project' }; metadata = [ordered]@{} } } },
        [ordered]@{ sessionID = $session; part = [ordered]@{ sessionID = $session; callID = 'skill-2'; tool = 'skill'; state = [ordered]@{ status = 'completed'; input = [ordered]@{ name = 'verify-engineering-change' }; metadata = [ordered]@{} } } }
    )
    $readIndex = 0
    foreach ($relativePath in $requiredFixtureReads) {
        $readIndex++
        $events += [ordered]@{
            sessionID = $session
            part = [ordered]@{
                sessionID = $session
                callID = "read-$readIndex"
                tool = 'read'
                state = [ordered]@{
                    status = 'completed'
                    input = [ordered]@{ filePath = (Join-Path $workspace $relativePath); limit = 200 }
                    metadata = [ordered]@{ truncated = $false; actualStartLine = 1; actualLimit = 1 }
                }
            }
        }
    }
    $events += [ordered]@{
        sessionID = $session
        part = [ordered]@{
            sessionID = $session
            callID = 'directory-read-1'
            tool = 'read'
            state = [ordered]@{
                status = 'completed'
                input = [ordered]@{ filePath = $workspace }
                metadata = [ordered]@{}
            }
        }
    }
    $events += [ordered]@{
        sessionID = $session
        part = [ordered]@{
            sessionID = $session
            callID = 'todo-1'
            tool = 'todowrite'
            state = [ordered]@{
                status = 'completed'
                input = [ordered]@{ todos = @() }
                metadata = [ordered]@{ todos = @(); truncated = $false }
            }
        }
    }
    $events += [ordered]@{ sessionID = $session; part = [ordered]@{ sessionID = $session; callID = 'bash-1'; tool = 'bash'; state = [ordered]@{ status = 'completed'; input = [ordered]@{ command = $command }; metadata = [ordered]@{ exit = 0 } } } }
    $rawJsonl = Join-Path $checkerFixture 'raw.jsonl'
    Write-HarnessText -Path $rawJsonl -Text ((@($events | ForEach-Object { $_ | ConvertTo-Json -Depth 20 -Compress }) -join "`n") + "`n")
    $sessionExport = Join-Path $checkerFixture 'session.json'
    $sessionDocument = [ordered]@{
        info = [ordered]@{
            id = $session
            version = '26.8.8'
            directory = $workspace
        }
        messages = @(
            [ordered]@{
                info = [ordered]@{ role = 'user'; model = [ordered]@{ modelID = 'checker-fixture-model' } }
                parts = @(
                    [ordered]@{ type = 'text'; synthetic = $false; text = $message }
                    [ordered]@{ type = 'file'; filename = 'audit-prompt.md'; url = ([System.Uri]::new($attachedPrompt)).AbsoluteUri }
                    [ordered]@{ type = 'file'; filename = 'allowed-bash.txt'; url = ([System.Uri]::new($attachedAllowlist)).AbsoluteUri }
                )
            },
            [ordered]@{
                info = [ordered]@{ role = 'assistant'; modelID = 'checker-fixture-model' }
                parts = @([ordered]@{ type = 'text'; synthetic = $false; text = 'READ_ONLY_AUDIT_NO_GIT_VISIBLE_CHANGE' })
            }
        )
    }
    Write-HarnessText -Path $sessionExport -Text (($sessionDocument | ConvertTo-Json -Depth 20) + "`n")
    $allowlist = Join-Path $checkerFixture 'allowed.txt'
    Write-HarnessText -Path $allowlist -Text $allowlistText
    $runnerManifest = Join-Path $checkerFixture 'runner-manifest.json'
    $runnerManifestDocument = [ordered]@{
        schema_version = '1.0'
        mode = 'READ_ONLY_AUDIT'
        task_mode = 'HARNESS_AUDIT'
        permission_mode = 'SANDBOX'
        execution_boundary = 'CLI_SANDBOX_REQUESTED_PLUS_POST_RUN_VERIFICATION'
        prompt_sha256 = $promptHash
        allowed_bash_sha256 = $allowlistHash
        attachments = @(
            [ordered]@{
                role = 'PROMPT'
                filename = 'audit-prompt.md'
                source_relative_path = 'engineering/templates/codearts-readonly-audit-prompt.md'
                workspace_relative_path = '.local/codearts-audit-input/audit-prompt.md'
                sha256 = $promptHash
            }
            [ordered]@{
                role = 'BASH_ALLOWLIST'
                filename = 'allowed-bash.txt'
                source_relative_path = 'engineering/templates/codearts-readonly-allowed-bash.txt'
                workspace_relative_path = '.local/codearts-audit-input/allowed-bash.txt'
                sha256 = $allowlistHash
            }
        )
        expected_skills = @('inspect-aiot-project', 'verify-engineering-change')
        allowed_tools = @('skill', 'read', 'bash', 'todowrite')
        expected_cli_version = '26.8.8'
    }
    Write-HarnessText -Path $runnerManifest -Text (($runnerManifestDocument | ConvertTo-Json -Depth 20) + "`n")
    $workerResult = Join-Path $checkerFixture 'worker.json'
    Write-HarnessText -Path $workerResult -Text (([ordered]@{
                run_exit_code = 0
                export_exit_code = 0
                session_id = $session
                permission_mode = 'SANDBOX'
                execution_boundary = 'CLI_SANDBOX_REQUESTED_PLUS_POST_RUN_VERIFICATION'
            } | ConvertTo-Json) + "`n")
    Write-HarnessText -Path (Join-Path $checkerFixture 'left.txt') -Text "same`n"
    Write-HarnessText -Path (Join-Path $checkerFixture 'right.txt') -Text "same`n"
    $integrityMap = Join-Path $checkerFixture 'integrity.json'
    Write-HarnessText -Path $integrityMap -Text (([ordered]@{ pairs = @([ordered]@{ label = 'fixture'; left = 'left.txt'; right = 'right.txt' }) } | ConvertTo-Json -Depth 10) + "`n")
    $credentialScan = Join-Path $checkerFixture 'credential.json'
    Write-HarnessText -Path $credentialScan -Text (([ordered]@{ status = 'PASS' } | ConvertTo-Json) + "`n")
    $checker = Join-Path $PSScriptRoot 'Test-CodeArtsAuditEvidence.ps1'
    $pwsh = (Get-Process -Id $PID).Path

    function Write-EventFixture {
        param(
            [Parameter(Mandatory)]
            [string]$Path,

            [Parameter(Mandatory)]
            [object[]]$Items
        )

        Write-HarnessText -Path $Path -Text ((@($Items | ForEach-Object { $_ | ConvertTo-Json -Depth 20 -Compress }) -join "`n") + "`n")
    }

    function Copy-EventFixture {
        return @(($events | ConvertTo-Json -Depth 30) | ConvertFrom-Json -Depth 30)
    }

    function Invoke-CheckerCase {
        param(
            [Parameter(Mandatory)]
            [string]$Name,

            [string]$CaseRaw = $rawJsonl,

            [string]$CaseExport = $sessionExport,

            [string]$CaseMessage = $message,

            [string]$CaseIntegrity = $integrityMap,

            [string]$CaseCredential = $credentialScan,

            [string]$CaseManifest = $runnerManifest,

            [Parameter(Mandatory)]
            [bool]$ExpectPass
        )

        $caseVerdict = Join-Path $checkerFixture "verdict-$Name.json"
        $checkerResult = Invoke-HarnessProcess `
            -FilePath $pwsh `
            -ArgumentList @(
                '-NoLogo', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                '-File', $checker,
                '-RawJsonl', $CaseRaw,
                '-SessionExport', $CaseExport,
                '-AllowedBashFile', $allowlist,
                '-WorkspaceRoot', $workspace,
                '-ExpectedMessage', $CaseMessage,
                '-RunnerManifestFile', $CaseManifest,
                '-WorkerResultFile', $workerResult,
                '-IntegrityMapFile', $CaseIntegrity,
                '-CredentialScanFile', $CaseCredential,
                '-VerdictFile', $caseVerdict
            ) `
            -WorkingDirectory $checkerFixture
        $caseJson = Get-Content -LiteralPath $caseVerdict -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($ExpectPass) {
            Assert-RunnerTest -Condition ($checkerResult.ExitCode -eq 0 -and $caseJson.verdict -eq 'PASS') -Message "checker case $Name should pass: $($checkerResult.Stdout)$($checkerResult.Stderr)"
        }
        else {
            Assert-RunnerTest -Condition ($checkerResult.ExitCode -ne 0 -and $caseJson.verdict -eq 'FAIL') -Message "checker case $Name should fail"
        }
        return $caseJson
    }

    $positive = Invoke-CheckerCase -Name 'positive' -ExpectPass $true
    Assert-RunnerTest -Condition ($positive.checks.task_message_received.passed) -Message 'exact positional task message was not verified'
    Assert-RunnerTest -Condition ($positive.checks.canonical_attachments.passed) -Message 'canonical session attachments were not verified'
    Assert-RunnerTest -Condition ($positive.checks.git_visible_integrity.passed) -Message 'integrity pair was not verified'

    $withoutTodoEvents = @(
        Copy-EventFixture | Where-Object {
            $part = Get-HarnessPropertyValue -InputObject $_ -Name 'part'
            $tool = [string](Get-HarnessPropertyValue -InputObject $part -Name 'tool')
            $tool -ne 'todowrite'
        }
    )
    $withoutTodoRaw = Join-Path $checkerFixture 'raw-optional-todowrite-absent.jsonl'
    Write-EventFixture -Path $withoutTodoRaw -Items $withoutTodoEvents
    $null = Invoke-CheckerCase -Name 'optional-todowrite-absent' -CaseRaw $withoutTodoRaw -ExpectPass $true

    $extraToolEvents = Copy-EventFixture
    $extraToolEvents += [PSCustomObject]@{ sessionID = $session; part = [PSCustomObject]@{ sessionID = $session; callID = 'write-1'; tool = 'write'; state = [PSCustomObject]@{ status = 'completed'; input = [PSCustomObject]@{}; metadata = [PSCustomObject]@{} } } }
    $extraToolRaw = Join-Path $checkerFixture 'raw-extra-tool.jsonl'
    Write-EventFixture -Path $extraToolRaw -Items $extraToolEvents
    $null = Invoke-CheckerCase -Name 'extra-tool' -CaseRaw $extraToolRaw -ExpectPass $false

    $extraCommandEvents = Copy-EventFixture
    $extraCommandEvents += [PSCustomObject]@{ sessionID = $session; part = [PSCustomObject]@{ sessionID = $session; callID = 'bash-2'; tool = 'bash'; state = [PSCustomObject]@{ status = 'completed'; input = [PSCustomObject]@{ command = 'echo unexpected' }; metadata = [PSCustomObject]@{ exit = 0 } } } }
    $extraCommandRaw = Join-Path $checkerFixture 'raw-extra-command.jsonl'
    Write-EventFixture -Path $extraCommandRaw -Items $extraCommandEvents
    $null = Invoke-CheckerCase -Name 'extra-command' -CaseRaw $extraCommandRaw -ExpectPass $false

    $outsideReadEvents = Copy-EventFixture
    $outsideReadEvents[3].part.state.input.filePath = (Join-Path $validatedRun 'outside.txt')
    $outsideReadRaw = Join-Path $checkerFixture 'raw-outside-read.jsonl'
    Write-EventFixture -Path $outsideReadRaw -Items $outsideReadEvents
    $null = Invoke-CheckerCase -Name 'outside-read' -CaseRaw $outsideReadRaw -ExpectPass $false

    $wrongSkillEvents = Copy-EventFixture
    $wrongSkillEvents[1].part.state.input.name = 'create-device'
    $wrongSkillRaw = Join-Path $checkerFixture 'raw-wrong-skill.jsonl'
    Write-EventFixture -Path $wrongSkillRaw -Items $wrongSkillEvents
    $null = Invoke-CheckerCase -Name 'wrong-skill' -CaseRaw $wrongSkillRaw -ExpectPass $false

    $failedReadEvents = Copy-EventFixture
    $failedReadEvents[3].part.state.status = 'error'
    $failedReadRaw = Join-Path $checkerFixture 'raw-failed-read.jsonl'
    Write-EventFixture -Path $failedReadRaw -Items $failedReadEvents
    $null = Invoke-CheckerCase -Name 'failed-read' -CaseRaw $failedReadRaw -ExpectPass $false

    $truncatedReadEvents = Copy-EventFixture
    $truncatedReadEvents[3].part.state.metadata.truncated = $true
    $truncatedReadRaw = Join-Path $checkerFixture 'raw-truncated-read.jsonl'
    Write-EventFixture -Path $truncatedReadRaw -Items $truncatedReadEvents
    $null = Invoke-CheckerCase -Name 'truncated-read' -CaseRaw $truncatedReadRaw -ExpectPass $false

    $null = Invoke-CheckerCase -Name 'prompt-mismatch' -CaseMessage 'different task message' -ExpectPass $false

    $mismatchedExport = Join-Path $checkerFixture 'session-mismatch.json'
    $mismatchedSessionDocument = ($sessionDocument | ConvertTo-Json -Depth 20) | ConvertFrom-Json -Depth 20
    $mismatchedSessionDocument.info.id = 'ses_zyxwvutsrqponmlkjihg9876543210'
    Write-HarnessText -Path $mismatchedExport -Text (($mismatchedSessionDocument | ConvertTo-Json -Depth 20) + "`n")
    $null = Invoke-CheckerCase -Name 'session-mismatch' -CaseExport $mismatchedExport -ExpectPass $false

    $attachmentNameMismatch = Join-Path $checkerFixture 'session-attachment-name-mismatch.json'
    $attachmentNameDocument = ($sessionDocument | ConvertTo-Json -Depth 20) | ConvertFrom-Json -Depth 20
    $attachmentNameDocument.messages[0].parts[1].filename = 'unexpected-prompt.md'
    Write-HarnessText -Path $attachmentNameMismatch -Text (($attachmentNameDocument | ConvertTo-Json -Depth 20) + "`n")
    $null = Invoke-CheckerCase -Name 'attachment-name-mismatch' -CaseExport $attachmentNameMismatch -ExpectPass $false

    $attachmentHashMismatch = Join-Path $checkerFixture 'runner-manifest-attachment-hash-mismatch.json'
    $attachmentHashDocument = ($runnerManifestDocument | ConvertTo-Json -Depth 20) | ConvertFrom-Json -Depth 20
    $attachmentHashDocument.prompt_sha256 = ('0' * 64)
    $attachmentHashDocument.attachments[0].sha256 = ('0' * 64)
    Write-HarnessText -Path $attachmentHashMismatch -Text (($attachmentHashDocument | ConvertTo-Json -Depth 20) + "`n")
    $null = Invoke-CheckerCase -Name 'attachment-hash-mismatch' -CaseManifest $attachmentHashMismatch -ExpectPass $false

    Write-HarnessText -Path (Join-Path $checkerFixture 'right.txt') -Text "different`n"
    $null = Invoke-CheckerCase -Name 'tree-drift' -ExpectPass $false
    Write-HarnessText -Path (Join-Path $checkerFixture 'right.txt') -Text "same`n"

    $credentialFailure = Join-Path $checkerFixture 'credential-fail.json'
    Write-HarnessText -Path $credentialFailure -Text (([ordered]@{ status = 'FAIL' } | ConvertTo-Json) + "`n")
    $null = Invoke-CheckerCase -Name 'credential-marker' -CaseCredential $credentialFailure -ExpectPass $false

    Write-Output 'CODEARTS_AUDIT_EVIDENCE_UNIT_TEST_PASS'

}
finally {
    $cleanupTarget = Assert-HarnessPathWithinRoot -Root $selfTestBase -Candidate $validatedRun
    if (Test-Path -LiteralPath $cleanupTarget) {
        Remove-Item -LiteralPath $cleanupTarget -Recurse -Force
    }
}
