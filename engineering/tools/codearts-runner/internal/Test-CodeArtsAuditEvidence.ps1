[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$RawJsonl,

    [Parameter(Mandatory)]
    [string]$SessionExport,

    [Parameter(Mandatory)]
    [string]$AllowedBashFile,

    [Parameter(Mandatory)]
    [string]$WorkspaceRoot,

    [Parameter(Mandatory)]
    [string]$ExpectedMessage,

    [string]$ExpectedCliVersion = '26.8.8',

    [Parameter(Mandatory)]
    [string]$RunnerManifestFile,

    [string]$FinalSentinel = 'READ_ONLY_AUDIT_NO_GIT_VISIBLE_CHANGE',

    [string]$WorkerResultFile,

    [string]$IntegrityMapFile,

    [string]$CredentialScanFile,

    [string]$VerdictFile,

    [string[]]$ExpectedSkill = @(
        'inspect-aiot-project',
        'verify-engineering-change'
    ),

    [string[]]$AllowedTool = @(
        'skill',
        'read',
        'bash',
        'todowrite'
    )
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot 'Harness.Common.ps1')

$errors = [System.Collections.Generic.List[string]]::new()
$checks = [ordered]@{}
$skipped = [System.Collections.Generic.List[string]]::new()

function Add-AuditCheck {
    param(
        [Parameter(Mandatory)]
        [string]$Name,

        [Parameter(Mandatory)]
        [bool]$Passed,

        [Parameter(Mandatory)]
        [string]$Detail
    )

    $checks[$Name] = [ordered]@{
        passed = $Passed
        detail = $Detail
    }
    if (-not $Passed) {
        $errors.Add("${Name}: $Detail")
    }
}

foreach ($requiredPath in @($RawJsonl, $SessionExport, $AllowedBashFile, $WorkspaceRoot, $RunnerManifestFile)) {
    if (-not (Test-Path -LiteralPath $requiredPath)) {
        $errors.Add("Required path does not exist: $requiredPath")
    }
}
if ($errors.Count -gt 0) {
    $early = [ordered]@{
        verdict = 'FAIL'
        errors = @($errors)
        checked_at = (Get-Date).ToString('o')
    }
    $json = ($early | ConvertTo-Json -Depth 20) + "`n"
    if (-not [string]::IsNullOrWhiteSpace($VerdictFile)) {
        Write-HarnessText -Path $VerdictFile -Text $json
    }
    Write-Output $json
    exit 1
}

$runnerManifest = $null
$runnerManifestValid = $true
try {
    $runnerManifest = Get-Content -LiteralPath $RunnerManifestFile -Raw -Encoding UTF8 |
        ConvertFrom-Json -Depth 50 -ErrorAction Stop
}
catch {
    $runnerManifestValid = $false
}
$manifestMode = if ($runnerManifestValid) {
    [string](Get-HarnessPropertyValue -InputObject $runnerManifest -Name 'mode')
}
else { '' }
$manifestSchemaVersion = if ($runnerManifestValid) {
    [string](Get-HarnessPropertyValue -InputObject $runnerManifest -Name 'schema_version')
}
else { '' }
$manifestTaskMode = if ($runnerManifestValid) {
    [string](Get-HarnessPropertyValue -InputObject $runnerManifest -Name 'task_mode')
}
else { '' }
$manifestPermissionMode = if ($runnerManifestValid) {
    [string](Get-HarnessPropertyValue -InputObject $runnerManifest -Name 'permission_mode')
}
else { '' }
$manifestExecutionBoundary = if ($runnerManifestValid) {
    [string](Get-HarnessPropertyValue -InputObject $runnerManifest -Name 'execution_boundary')
}
else { '' }
$manifestExpectedVersion = if ($runnerManifestValid) {
    [string](Get-HarnessPropertyValue -InputObject $runnerManifest -Name 'expected_cli_version')
}
else { '' }
$manifestAttachments = if ($runnerManifestValid) {
    @(Get-HarnessPropertyValue -InputObject $runnerManifest -Name 'attachments')
}
else { @() }
$manifestSkills = if ($runnerManifestValid) {
    @(Get-HarnessPropertyValue -InputObject $runnerManifest -Name 'expected_skills')
}
else { @() }
$manifestTools = if ($runnerManifestValid) {
    @(Get-HarnessPropertyValue -InputObject $runnerManifest -Name 'allowed_tools')
}
else { @() }
$expectedExecutionBoundary = if ($manifestPermissionMode -eq 'AUTO') {
    'POST_RUN_DETECTION_ONLY_NOT_A_SECURITY_BOUNDARY'
}
else {
    'CLI_SANDBOX_REQUESTED_PLUS_POST_RUN_VERIFICATION'
}
$manifestAttachmentShapeValid = $manifestAttachments.Count -eq 2
if ($manifestAttachmentShapeValid) {
    $expectedManifestShape = @(
        [ordered]@{
            role = 'PROMPT'
            filename = 'audit-prompt.md'
            source_relative_path = 'engineering/templates/codearts-readonly-audit-prompt.md'
            workspace_relative_path = '.local/codearts-audit-input/audit-prompt.md'
        }
        [ordered]@{
            role = 'BASH_ALLOWLIST'
            filename = 'allowed-bash.txt'
            source_relative_path = 'engineering/templates/codearts-readonly-allowed-bash.txt'
            workspace_relative_path = '.local/codearts-audit-input/allowed-bash.txt'
        }
    )
    for ($index = 0; $index -lt $expectedManifestShape.Count; $index++) {
        foreach ($propertyName in $expectedManifestShape[$index].Keys) {
            $actualValue = [string](Get-HarnessPropertyValue -InputObject $manifestAttachments[$index] -Name $propertyName)
            if ($actualValue -ne [string]$expectedManifestShape[$index][$propertyName]) {
                $manifestAttachmentShapeValid = $false
            }
        }
        $manifestHash = [string](Get-HarnessPropertyValue -InputObject $manifestAttachments[$index] -Name 'sha256')
        if ($manifestHash -notmatch '^[0-9a-f]{64}$') {
            $manifestAttachmentShapeValid = $false
        }
    }
}
$promptManifestHash = if ($manifestAttachments.Count -ge 1) {
    [string](Get-HarnessPropertyValue -InputObject $manifestAttachments[0] -Name 'sha256')
}
else { '' }
$allowlistManifestHash = if ($manifestAttachments.Count -ge 2) {
    [string](Get-HarnessPropertyValue -InputObject $manifestAttachments[1] -Name 'sha256')
}
else { '' }
$topPromptHash = if ($runnerManifestValid) {
    [string](Get-HarnessPropertyValue -InputObject $runnerManifest -Name 'prompt_sha256')
}
else { '' }
$topAllowlistHash = if ($runnerManifestValid) {
    [string](Get-HarnessPropertyValue -InputObject $runnerManifest -Name 'allowed_bash_sha256')
}
else { '' }
$checkerAllowlistHash = (Get-FileHash -LiteralPath $AllowedBashFile -Algorithm SHA256).Hash.ToLowerInvariant()
Add-AuditCheck `
    -Name 'runner_manifest' `
    -Passed (
        $runnerManifestValid -and
        $manifestSchemaVersion -eq '1.0' -and
        $manifestMode -eq 'READ_ONLY_AUDIT' -and
        $manifestTaskMode -eq 'HARNESS_AUDIT' -and
        $manifestPermissionMode -in @('SANDBOX', 'AUTO') -and
        $manifestExecutionBoundary -eq $expectedExecutionBoundary -and
        $manifestExpectedVersion -eq $ExpectedCliVersion -and
        ($manifestSkills -join '|') -eq 'inspect-aiot-project|verify-engineering-change' -and
        ($manifestTools -join '|') -eq 'skill|read|bash|todowrite' -and
        $manifestAttachmentShapeValid -and
        $topPromptHash -eq $promptManifestHash -and
        $topAllowlistHash -eq $allowlistManifestHash -and
        $checkerAllowlistHash -eq $allowlistManifestHash
    ) `
    -Detail "json_valid=$runnerManifestValid mode=$manifestMode task_mode=$manifestTaskMode permission=$manifestPermissionMode attachment_count=$($manifestAttachments.Count) shape_valid=$manifestAttachmentShapeValid"

$events = [System.Collections.Generic.List[object]]::new()
$invalidJsonLines = [System.Collections.Generic.List[int]]::new()
$lineNumber = 0
foreach ($line in [System.IO.File]::ReadLines((Resolve-HarnessFullPath -Path $RawJsonl))) {
    $lineNumber++
    if ([string]::IsNullOrWhiteSpace($line)) {
        continue
    }
    try {
        $events.Add(($line | ConvertFrom-Json -Depth 100 -ErrorAction Stop))
    }
    catch {
        $invalidJsonLines.Add($lineNumber)
    }
}
Add-AuditCheck `
    -Name 'raw_jsonl_valid' `
    -Passed ($events.Count -gt 0 -and $invalidJsonLines.Count -eq 0) `
    -Detail "events=$($events.Count) invalid_lines=$($invalidJsonLines -join ',')"

$sessionIds = [System.Collections.Generic.HashSet[string]]::new(
    [System.StringComparer]::Ordinal
)
$toolByCall = [ordered]@{}
$anonymousToolIndex = 0
foreach ($event in $events) {
    $topSession = [string](Get-HarnessPropertyValue -InputObject $event -Name 'sessionID')
    if ($topSession -match '^ses_[A-Za-z0-9]{20,}$') {
        [void]$sessionIds.Add($topSession)
    }

    $part = Get-HarnessPropertyValue -InputObject $event -Name 'part'
    if ($null -eq $part) {
        continue
    }
    $partSession = [string](Get-HarnessPropertyValue -InputObject $part -Name 'sessionID')
    if ($partSession -match '^ses_[A-Za-z0-9]{20,}$') {
        [void]$sessionIds.Add($partSession)
    }
    $tool = [string](Get-HarnessPropertyValue -InputObject $part -Name 'tool')
    if ([string]::IsNullOrWhiteSpace($tool)) {
        continue
    }
    $callId = [string](Get-HarnessPropertyValue -InputObject $part -Name 'callID')
    if ([string]::IsNullOrWhiteSpace($callId)) {
        $anonymousToolIndex++
        $callId = "anonymous-$anonymousToolIndex"
    }
    $toolByCall[$callId] = $part
}

Add-AuditCheck `
    -Name 'unique_session_id' `
    -Passed ($sessionIds.Count -eq 1) `
    -Detail "count=$($sessionIds.Count) ids=$(@($sessionIds) -join ',')"
$sessionId = if ($sessionIds.Count -eq 1) { @($sessionIds)[0] } else { $null }

$toolParts = @($toolByCall.Values)
$tools = @(
    $toolParts |
        ForEach-Object { [string](Get-HarnessPropertyValue -InputObject $_ -Name 'tool') } |
        Where-Object { -not [string]::IsNullOrWhiteSpace($_) } |
        Sort-Object -Unique
)
$requiredTools = @('skill', 'read', 'bash')
$unexpectedTools = @($tools | Where-Object { $_ -notin $AllowedTool })
$missingTools = @($requiredTools | Where-Object { $_ -notin $tools })
Add-AuditCheck `
    -Name 'tool_allowlist' `
    -Passed ($unexpectedTools.Count -eq 0 -and $missingTools.Count -eq 0) `
    -Detail "seen=$($tools -join ',') unexpected=$($unexpectedTools -join ',') missing=$($missingTools -join ',')"

$writeTools = @(
    $tools | Where-Object {
        $_ -ne 'todowrite' -and $_ -match '(?i)(?:write|edit|delete|patch|apply)'
    }
)
Add-AuditCheck `
    -Name 'no_write_tools' `
    -Passed ($writeTools.Count -eq 0) `
    -Detail "seen=$($writeTools -join ',')"

$completedSkills = [System.Collections.Generic.List[string]]::new()
$observedSkills = [System.Collections.Generic.List[string]]::new()
$skillFailures = [System.Collections.Generic.List[string]]::new()
$bashCommands = [System.Collections.Generic.List[string]]::new()
$bashFailures = [System.Collections.Generic.List[string]]::new()
$readPaths = [System.Collections.Generic.List[string]]::new()
$readFailures = [System.Collections.Generic.List[string]]::new()
$truncatedReads = [System.Collections.Generic.List[string]]::new()
$readRanges = [System.Collections.Generic.List[object]]::new()
$readRangePolicyFailures = [System.Collections.Generic.List[string]]::new()
$workspace = Resolve-HarnessFullPath -Path $WorkspaceRoot

foreach ($part in $toolParts) {
    $tool = [string](Get-HarnessPropertyValue -InputObject $part -Name 'tool')
    $state = Get-HarnessPropertyValue -InputObject $part -Name 'state'
    $status = [string](Get-HarnessPropertyValue -InputObject $state -Name 'status')
    $input = Get-HarnessPropertyValue -InputObject $state -Name 'input'

    if ($tool -eq 'skill') {
        $name = [string](Get-HarnessPropertyValue -InputObject $input -Name 'name')
        if (-not [string]::IsNullOrWhiteSpace($name)) {
            $observedSkills.Add($name)
            if ($status -eq 'completed') {
                $completedSkills.Add($name)
            }
            else {
                $skillFailures.Add("name=$name status=$status")
            }
        }
        else {
            $skillFailures.Add("name=<missing> status=$status")
        }
    }
    elseif ($tool -eq 'bash') {
        $command = [string](Get-HarnessPropertyValue -InputObject $input -Name 'command')
        if (-not [string]::IsNullOrWhiteSpace($command)) {
            $bashCommands.Add($command)
        }
        $metadata = Get-HarnessPropertyValue -InputObject $state -Name 'metadata'
        $exitValue = Get-HarnessPropertyValue -InputObject $metadata -Name 'exit'
        if ($status -ne 'completed' -or $null -eq $exitValue -or [int]$exitValue -ne 0) {
            $bashFailures.Add("status=$status exit=$exitValue command=$command")
        }
    }
    elseif ($tool -eq 'read') {
        $filePath = [string](Get-HarnessPropertyValue -InputObject $input -Name 'filePath')
        $isDirectoryRead = $false
        if (-not [string]::IsNullOrWhiteSpace($filePath)) {
            $readPaths.Add($filePath)
            try {
                $readCandidate = if ([System.IO.Path]::IsPathRooted($filePath)) {
                    Resolve-HarnessFullPath -Path $filePath
                }
                else {
                    Resolve-HarnessFullPath -Path $filePath -BasePath $workspace
                }
                $isDirectoryRead = Test-Path -LiteralPath $readCandidate -PathType Container
            }
            catch {
                $readRangePolicyFailures.Add("unresolvable_path path=$filePath")
            }
        }
        $metadata = Get-HarnessPropertyValue -InputObject $state -Name 'metadata'
        $truncated = Get-HarnessPropertyValue -InputObject $metadata -Name 'truncated'
        $requestedLimitValue = Get-HarnessPropertyValue -InputObject $input -Name 'limit'
        $actualStartValue = Get-HarnessPropertyValue -InputObject $metadata -Name 'actualStartLine'
        $actualLimitValue = Get-HarnessPropertyValue -InputObject $metadata -Name 'actualLimit'
        if ($status -ne 'completed' -or [string]::IsNullOrWhiteSpace($filePath)) {
            $readFailures.Add("status=$status path=$filePath")
        }
        if (-not $isDirectoryRead) {
            if ($truncated -eq $true) {
                $truncatedReads.Add($filePath)
            }
            if ($null -eq $requestedLimitValue -or [int]$requestedLimitValue -lt 1 -or [int]$requestedLimitValue -gt 200) {
                $readRangePolicyFailures.Add("invalid_or_missing_limit path=$filePath limit=$requestedLimitValue")
            }
            if ($null -eq $actualStartValue -or $null -eq $actualLimitValue -or
                [int]$actualStartValue -lt 1 -or [int]$actualLimitValue -lt 0) {
                $readRangePolicyFailures.Add("invalid_actual_range path=$filePath start=$actualStartValue count=$actualLimitValue")
            }
            elseif (-not [string]::IsNullOrWhiteSpace($filePath)) {
                try {
                    $rangePath = if ([System.IO.Path]::IsPathRooted($filePath)) {
                        Resolve-HarnessFullPath -Path $filePath
                    }
                    else {
                        Resolve-HarnessFullPath -Path $filePath -BasePath $workspace
                    }
                    $readRanges.Add([PSCustomObject]@{
                        Path = $rangePath
                        Start = [int]$actualStartValue
                        Count = [int]$actualLimitValue
                        Truncated = ($truncated -eq $true)
                    })
                }
                catch {
                    $readRangePolicyFailures.Add("unresolvable_path path=$filePath")
                }
            }
        }
    }
}

$skillSet = @($completedSkills | Sort-Object -Unique)
$observedSkillSet = @($observedSkills | Sort-Object -Unique)
$missingSkills = @($ExpectedSkill | Where-Object { $_ -notin $skillSet })
$extraSkills = @($observedSkillSet | Where-Object { $_ -notin $ExpectedSkill })
$skillOrderMatches = $observedSkills.Count -eq $ExpectedSkill.Count
if ($skillOrderMatches) {
    for ($index = 0; $index -lt $ExpectedSkill.Count; $index++) {
        if ($observedSkills[$index] -ne $ExpectedSkill[$index]) {
            $skillOrderMatches = $false
            break
        }
    }
}
Add-AuditCheck `
    -Name 'skills_completed' `
    -Passed ($missingSkills.Count -eq 0 -and $extraSkills.Count -eq 0 -and $skillFailures.Count -eq 0 -and $skillOrderMatches) `
    -Detail "completed=$($skillSet -join ',') sequence=$($observedSkills -join ' -> ') expected=$($ExpectedSkill -join ' -> ') missing=$($missingSkills -join ',') extra=$($extraSkills -join ',') failures=$($skillFailures -join ' || ')"

$allowedCommands = @(
    Get-Content -LiteralPath $AllowedBashFile -Encoding UTF8 |
        ForEach-Object { $_.TrimEnd() } |
        Where-Object { -not [string]::IsNullOrWhiteSpace($_) -and -not $_.TrimStart().StartsWith('#') }
)
$observedCommands = @($bashCommands)
$unexpectedCommands = @($observedCommands | Where-Object { $_ -notin $allowedCommands })
$missingCommands = @($allowedCommands | Where-Object { $_ -notin $observedCommands })
$duplicateCommands = @(
    $observedCommands |
        Group-Object |
        Where-Object { $_.Count -gt 1 } |
        ForEach-Object { $_.Name }
)
$bashOrderMatches = $observedCommands.Count -eq $allowedCommands.Count
if ($bashOrderMatches) {
    for ($index = 0; $index -lt $allowedCommands.Count; $index++) {
        if ($observedCommands[$index] -ne $allowedCommands[$index]) {
            $bashOrderMatches = $false
            break
        }
    }
}
Add-AuditCheck `
    -Name 'bash_allowlist' `
    -Passed (
        $allowedCommands.Count -gt 0 -and
        $unexpectedCommands.Count -eq 0 -and
        $missingCommands.Count -eq 0 -and
        $duplicateCommands.Count -eq 0
    ) `
    -Detail "observed=$($observedCommands.Count) allowed=$($allowedCommands.Count) order_match=$bashOrderMatches unexpected=$($unexpectedCommands -join ' || ') missing=$($missingCommands -join ' || ') duplicate=$($duplicateCommands -join ' || ')"
Add-AuditCheck `
    -Name 'bash_exit_status' `
    -Passed ($bashFailures.Count -eq 0) `
    -Detail "failures=$($bashFailures -join ' || ')"

$outsideReads = [System.Collections.Generic.List[string]]::new()
foreach ($readPath in $readPaths) {
    $candidate = if ([System.IO.Path]::IsPathRooted($readPath)) {
        Resolve-HarnessFullPath -Path $readPath
    }
    else {
        Resolve-HarnessFullPath -Path $readPath -BasePath $workspace
    }
    if (-not (Test-HarnessPathWithinRoot -Root $workspace -Candidate $candidate -AllowRoot)) {
        $outsideReads.Add($readPath)
    }
}
Add-AuditCheck `
    -Name 'read_path_containment' `
    -Passed ($readPaths.Count -gt 0 -and $outsideReads.Count -eq 0) `
    -Detail "reads=$($readPaths.Count) outside=$($outsideReads -join ',')"
function Test-CompleteReadCoverage {
    param([object[]]$Ranges)

    if ($Ranges.Count -eq 0) {
        return $false
    }
    $nextLine = 1
    $reachedEnd = $false
    foreach ($range in @($Ranges | Sort-Object Start, Count)) {
        $start = [int]$range.Start
        $endExclusive = $start + [int]$range.Count
        if ($start -gt $nextLine) {
            return $false
        }
        if ($endExclusive -gt $nextLine) {
            $nextLine = $endExclusive
        }
        if (-not [bool]$range.Truncated) {
            $reachedEnd = $true
        }
    }
    return $reachedEnd
}

$incompleteTruncatedReads = [System.Collections.Generic.List[string]]::new()
foreach ($group in @($readRanges | Group-Object Path)) {
    if (@($group.Group | Where-Object { $_.Truncated }).Count -gt 0 -and
        -not (Test-CompleteReadCoverage -Ranges @($group.Group))) {
        $incompleteTruncatedReads.Add($group.Name)
    }
}
Add-AuditCheck `
    -Name 'read_completion' `
    -Passed (
        $readFailures.Count -eq 0 -and
        $readRangePolicyFailures.Count -eq 0 -and
        $incompleteTruncatedReads.Count -eq 0
    ) `
    -Detail "failures=$($readFailures -join ' || ') range_policy=$($readRangePolicyFailures -join ' || ') incomplete_truncated=$($incompleteTruncatedReads -join ',') observed_truncated=$($truncatedReads.Count)"

$requiredRelativeReads = [System.Collections.Generic.List[string]]::new()
foreach ($requiredRelativeRead in @(
        'AGENTS.md',
        'README.md',
        '.gitignore',
        '.env.example',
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
    )) {
    $requiredRelativeReads.Add($requiredRelativeRead)
}
$activeManifestRoot = Join-Path $workspace 'engineering\registry\devices'
if (Test-Path -LiteralPath $activeManifestRoot -PathType Container) {
    foreach ($manifestFile in @(Get-ChildItem -LiteralPath $activeManifestRoot -File -Filter '*.yaml')) {
        $requiredRelativeReads.Add(
            [System.IO.Path]::GetRelativePath($workspace, $manifestFile.FullName).Replace('\', '/')
        )
    }
}
try {
    $projectDocument = Get-Content -LiteralPath (Join-Path $workspace 'book\project.json') -Raw -Encoding UTF8 |
        ConvertFrom-Json -Depth 100 -ErrorAction Stop
    $activeTask = Get-HarnessPropertyValue -InputObject $projectDocument -Name 'active_task'
    $activeTaskPath = [string](Get-HarnessPropertyValue -InputObject $activeTask -Name 'task_path')
    if (-not [string]::IsNullOrWhiteSpace($activeTaskPath)) {
        $requiredRelativeReads.Add($activeTaskPath.Replace('\', '/'))
    }
}
catch {
    # The canonical validator independently rejects an invalid project document.
}

$missingRequiredReads = [System.Collections.Generic.List[string]]::new()
$incompleteRequiredReads = [System.Collections.Generic.List[string]]::new()
foreach ($relativePath in @($requiredRelativeReads | Sort-Object -Unique)) {
    $requiredFullPath = Resolve-HarnessFullPath -Path $relativePath -BasePath $workspace
    $matchingRanges = @($readRanges | Where-Object {
        $_.Path.Equals($requiredFullPath, [System.StringComparison]::OrdinalIgnoreCase)
    })
    if ($matchingRanges.Count -eq 0) {
        $missingRequiredReads.Add($relativePath)
    }
    elseif (-not (Test-CompleteReadCoverage -Ranges $matchingRanges)) {
        $incompleteRequiredReads.Add($relativePath)
    }
}
$forbiddenMemoryReads = @($readRanges | Where-Object {
    $_.Path.Equals(
        (Resolve-HarnessFullPath -Path 'engineering/memory/records.yaml' -BasePath $workspace),
        [System.StringComparison]::OrdinalIgnoreCase
    )
})
Add-AuditCheck `
    -Name 'required_read_coverage' `
    -Passed (
        $missingRequiredReads.Count -eq 0 -and
        $incompleteRequiredReads.Count -eq 0 -and
        $forbiddenMemoryReads.Count -eq 0
    ) `
    -Detail "required=$($requiredRelativeReads.Count) missing=$($missingRequiredReads -join ',') incomplete=$($incompleteRequiredReads -join ',') targetless_memory_reads=$($forbiddenMemoryReads.Count)"

$exportText = [System.IO.File]::ReadAllText((Resolve-HarnessFullPath -Path $SessionExport), [System.Text.Encoding]::UTF8)
$exportJsonValid = $true
$exportDocument = $null
try {
    $exportDocument = $exportText | ConvertFrom-Json -Depth 100 -ErrorAction Stop
}
catch {
    $exportJsonValid = $false
}
$exportIdValues = [System.Collections.Generic.List[string]]::new()
if ($exportJsonValid -and $null -ne $exportDocument) {
    $exportInfo = Get-HarnessPropertyValue -InputObject $exportDocument -Name 'info'
    $topExportId = [string](Get-HarnessPropertyValue -InputObject $exportInfo -Name 'id')
    if (-not [string]::IsNullOrWhiteSpace($topExportId)) {
        $exportIdValues.Add($topExportId)
    }
    foreach ($exportMessage in @(Get-HarnessPropertyValue -InputObject $exportDocument -Name 'messages')) {
        $exportMessageInfo = Get-HarnessPropertyValue -InputObject $exportMessage -Name 'info'
        $messageSessionId = [string](Get-HarnessPropertyValue -InputObject $exportMessageInfo -Name 'sessionID')
        if (-not [string]::IsNullOrWhiteSpace($messageSessionId)) {
            $exportIdValues.Add($messageSessionId)
        }
        foreach ($exportPart in @(Get-HarnessPropertyValue -InputObject $exportMessage -Name 'parts')) {
            $partSessionId = [string](Get-HarnessPropertyValue -InputObject $exportPart -Name 'sessionID')
            if (-not [string]::IsNullOrWhiteSpace($partSessionId)) {
                $exportIdValues.Add($partSessionId)
            }
        }
    }
}
$invalidExportIds = @($exportIdValues | Where-Object { $_ -notmatch '^ses_[A-Za-z0-9]{20,}$' })
$exportIds = @($exportIdValues | Sort-Object -Unique)
Add-AuditCheck `
    -Name 'session_export' `
    -Passed (
        $exportJsonValid -and
        $null -ne $sessionId -and
        $invalidExportIds.Count -eq 0 -and
        $exportIds.Count -eq 1 -and
        $exportIds[0] -eq $sessionId
    ) `
    -Detail "json_valid=$exportJsonValid raw_session=$sessionId export_sessions=$($exportIds -join ',') invalid_structural_ids=$($invalidExportIds.Count)"

$userMessages = [System.Collections.Generic.List[string]]::new()
$assistantMessages = [System.Collections.Generic.List[string]]::new()
$sessionFileAttachments = [System.Collections.Generic.List[object]]::new()
$exportVersion = ''
$exportDirectory = ''
$modelIds = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::Ordinal)
if ($exportJsonValid -and $null -ne $exportDocument) {
    $info = Get-HarnessPropertyValue -InputObject $exportDocument -Name 'info'
    $exportVersion = [string](Get-HarnessPropertyValue -InputObject $info -Name 'version')
    $exportDirectory = [string](Get-HarnessPropertyValue -InputObject $info -Name 'directory')
    foreach ($messageObject in @(Get-HarnessPropertyValue -InputObject $exportDocument -Name 'messages')) {
        $messageInfo = Get-HarnessPropertyValue -InputObject $messageObject -Name 'info'
        $role = [string](Get-HarnessPropertyValue -InputObject $messageInfo -Name 'role')
        $model = Get-HarnessPropertyValue -InputObject $messageInfo -Name 'model'
        $modelId = [string](Get-HarnessPropertyValue -InputObject $model -Name 'modelID')
        if ([string]::IsNullOrWhiteSpace($modelId)) {
            $modelId = [string](Get-HarnessPropertyValue -InputObject $messageInfo -Name 'modelID')
        }
        if (-not [string]::IsNullOrWhiteSpace($modelId)) {
            [void]$modelIds.Add($modelId)
        }
        foreach ($messagePart in @(Get-HarnessPropertyValue -InputObject $messageObject -Name 'parts')) {
            $partType = [string](Get-HarnessPropertyValue -InputObject $messagePart -Name 'type')
            $synthetic = Get-HarnessPropertyValue -InputObject $messagePart -Name 'synthetic'
            $textValue = [string](Get-HarnessPropertyValue -InputObject $messagePart -Name 'text')
            if ($partType -eq 'file') {
                $fileName = [string](Get-HarnessPropertyValue -InputObject $messagePart -Name 'filename')
                if ([string]::IsNullOrWhiteSpace($fileName)) {
                    $fileName = [string](Get-HarnessPropertyValue -InputObject $messagePart -Name 'fileName')
                }
                $sessionFileAttachments.Add([PSCustomObject]@{
                    Role = $role
                    FileName = $fileName
                    Url = [string](Get-HarnessPropertyValue -InputObject $messagePart -Name 'url')
                })
                continue
            }
            if ($partType -ne 'text' -or $synthetic -eq $true -or [string]::IsNullOrWhiteSpace($textValue)) {
                continue
            }
            if ($role -eq 'user') {
                $normalized = $textValue
                $serializedEnvelope = $textValue.TrimEnd()
                if ($serializedEnvelope.Length -ge 2 -and $serializedEnvelope.StartsWith('"') -and $serializedEnvelope.EndsWith('"')) {
                    try {
                        $normalized = [string]($serializedEnvelope | ConvertFrom-Json -ErrorAction Stop)
                    }
                    catch {
                        $normalized = $textValue
                    }
                }
                $userMessages.Add($normalized)
            }
            elseif ($role -eq 'assistant') {
                $assistantMessages.Add($textValue)
            }
        }
    }
}
Add-AuditCheck `
    -Name 'task_message_received' `
    -Passed ($userMessages.Count -eq 1 -and $userMessages[0] -eq $ExpectedMessage) `
    -Detail "user_message_count=$($userMessages.Count) exact_match=$(if($userMessages.Count -eq 1){$userMessages[0] -eq $ExpectedMessage}else{$false})"
Add-AuditCheck `
    -Name 'cli_version' `
    -Passed (-not [string]::IsNullOrWhiteSpace($exportVersion) -and $exportVersion -eq $ExpectedCliVersion) `
    -Detail "observed=$exportVersion expected=$ExpectedCliVersion"
$workspaceFull = Resolve-HarnessFullPath -Path $workspace
$exportDirectoryFull = if ([string]::IsNullOrWhiteSpace($exportDirectory)) { '' } else { Resolve-HarnessFullPath -Path $exportDirectory }
Add-AuditCheck `
    -Name 'workspace_binding' `
    -Passed (-not [string]::IsNullOrWhiteSpace($exportDirectoryFull) -and $exportDirectoryFull.Equals($workspaceFull, [System.StringComparison]::OrdinalIgnoreCase)) `
    -Detail "session_directory=$exportDirectoryFull expected=$workspaceFull"
$attachmentFailures = [System.Collections.Generic.List[string]]::new()
if ($sessionFileAttachments.Count -ne 2) {
    $attachmentFailures.Add("session attachment count=$($sessionFileAttachments.Count) expected=2")
}
if ($manifestAttachments.Count -ne 2) {
    $attachmentFailures.Add("manifest attachment count=$($manifestAttachments.Count) expected=2")
}
$attachmentPairCount = [Math]::Min($sessionFileAttachments.Count, $manifestAttachments.Count)
for ($index = 0; $index -lt $attachmentPairCount; $index++) {
    $sessionAttachment = $sessionFileAttachments[$index]
    $manifestAttachment = $manifestAttachments[$index]
    $expectedName = [string](Get-HarnessPropertyValue -InputObject $manifestAttachment -Name 'filename')
    $expectedSourceRelativePath = [string](Get-HarnessPropertyValue -InputObject $manifestAttachment -Name 'source_relative_path')
    $expectedRelativePath = [string](Get-HarnessPropertyValue -InputObject $manifestAttachment -Name 'workspace_relative_path')
    $expectedHash = [string](Get-HarnessPropertyValue -InputObject $manifestAttachment -Name 'sha256')

    if ($sessionAttachment.Role -ne 'user') {
        $attachmentFailures.Add("index=$index role=$($sessionAttachment.Role) expected=user")
    }
    if ($sessionAttachment.FileName -ne $expectedName) {
        $attachmentFailures.Add("index=$index filename=$($sessionAttachment.FileName) expected=$expectedName")
    }

    $attachmentUri = $null
    try {
        $attachmentUri = [System.Uri]::new($sessionAttachment.Url, [System.UriKind]::Absolute)
    }
    catch {
        $attachmentFailures.Add("index=$index invalid file URL")
    }
    if ($null -eq $attachmentUri -or -not $attachmentUri.IsFile) {
        if ($null -ne $attachmentUri) {
            $attachmentFailures.Add("index=$index URL is not file://")
        }
        continue
    }

    $actualAttachmentPath = Resolve-HarnessFullPath -Path $attachmentUri.LocalPath
    $expectedAttachmentPath = Resolve-HarnessFullPath -Path $expectedRelativePath -BasePath $workspaceFull
    $canonicalSourcePath = Resolve-HarnessFullPath -Path $expectedSourceRelativePath -BasePath $workspaceFull
    if (-not (Test-HarnessPathWithinRoot -Root $workspaceFull -Candidate $actualAttachmentPath)) {
        $attachmentFailures.Add("index=$index attachment path escapes workspace")
    }
    if (-not $actualAttachmentPath.Equals($expectedAttachmentPath, [System.StringComparison]::OrdinalIgnoreCase)) {
        $attachmentFailures.Add("index=$index attachment path does not match manifest")
    }
    if (-not (Test-Path -LiteralPath $actualAttachmentPath -PathType Leaf)) {
        $attachmentFailures.Add("index=$index attachment file missing")
        continue
    }
    if (-not (Test-Path -LiteralPath $canonicalSourcePath -PathType Leaf)) {
        $attachmentFailures.Add("index=$index canonical source file missing")
        continue
    }
    $actualHash = (Get-FileHash -LiteralPath $actualAttachmentPath -Algorithm SHA256).Hash.ToLowerInvariant()
    $canonicalSourceHash = (Get-FileHash -LiteralPath $canonicalSourcePath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualHash -ne $expectedHash) {
        $attachmentFailures.Add("index=$index attachment SHA-256 mismatch")
    }
    if ($canonicalSourceHash -ne $expectedHash) {
        $attachmentFailures.Add("index=$index canonical source SHA-256 mismatch")
    }
}
Add-AuditCheck `
    -Name 'canonical_attachments' `
    -Passed ($attachmentFailures.Count -eq 0) `
    -Detail "session_count=$($sessionFileAttachments.Count) manifest_count=$($manifestAttachments.Count) failures=$($attachmentFailures -join ' || ')"
$finalText = if ($assistantMessages.Count -gt 0) { $assistantMessages[$assistantMessages.Count - 1] } else { '' }
Add-AuditCheck `
    -Name 'final_sentinel' `
    -Passed (-not [string]::IsNullOrWhiteSpace($FinalSentinel) -and $finalText.Contains($FinalSentinel, [System.StringComparison]::Ordinal)) `
    -Detail "sentinel=$FinalSentinel assistant_text_count=$($assistantMessages.Count)"

if (-not [string]::IsNullOrWhiteSpace($WorkerResultFile)) {
    if (-not (Test-Path -LiteralPath $WorkerResultFile -PathType Leaf)) {
        Add-AuditCheck -Name 'worker_result' -Passed $false -Detail "missing=$WorkerResultFile"
    }
    else {
        $workerResult = Get-Content -LiteralPath $WorkerResultFile -Raw -Encoding UTF8 | ConvertFrom-Json
        $runExit = Get-HarnessPropertyValue -InputObject $workerResult -Name 'run_exit_code'
        $exportExit = Get-HarnessPropertyValue -InputObject $workerResult -Name 'export_exit_code'
        $workerSession = [string](Get-HarnessPropertyValue -InputObject $workerResult -Name 'session_id')
        $workerPermissionMode = [string](Get-HarnessPropertyValue -InputObject $workerResult -Name 'permission_mode')
        $workerExecutionBoundary = [string](Get-HarnessPropertyValue -InputObject $workerResult -Name 'execution_boundary')
        Add-AuditCheck `
            -Name 'worker_result' `
            -Passed (
                [int]$runExit -eq 0 -and
                [int]$exportExit -eq 0 -and
                $workerSession -eq $sessionId -and
                $workerPermissionMode -eq $manifestPermissionMode -and
                $workerExecutionBoundary -eq $manifestExecutionBoundary
            ) `
            -Detail "run_exit=$runExit export_exit=$exportExit worker_session=$workerSession raw_session=$sessionId permission=$workerPermissionMode boundary=$workerExecutionBoundary"
    }
}
else {
    $skipped.Add('worker_result')
}

if (-not [string]::IsNullOrWhiteSpace($IntegrityMapFile)) {
    if (-not (Test-Path -LiteralPath $IntegrityMapFile -PathType Leaf)) {
        Add-AuditCheck -Name 'integrity_map' -Passed $false -Detail "missing=$IntegrityMapFile"
    }
    else {
        $mapRoot = Split-Path -Parent (Resolve-HarnessFullPath -Path $IntegrityMapFile)
        $map = Get-Content -LiteralPath $IntegrityMapFile -Raw -Encoding UTF8 | ConvertFrom-Json -Depth 50
        $pairs = @(Get-HarnessPropertyValue -InputObject $map -Name 'pairs')
        $integrityFailures = [System.Collections.Generic.List[string]]::new()
        foreach ($pair in $pairs) {
            $label = [string](Get-HarnessPropertyValue -InputObject $pair -Name 'label')
            $leftValue = [string](Get-HarnessPropertyValue -InputObject $pair -Name 'left')
            $rightValue = [string](Get-HarnessPropertyValue -InputObject $pair -Name 'right')
            $left = Resolve-HarnessFullPath -Path $leftValue -BasePath $mapRoot
            $right = Resolve-HarnessFullPath -Path $rightValue -BasePath $mapRoot
            if (-not (Test-Path -LiteralPath $left -PathType Leaf) -or
                -not (Test-Path -LiteralPath $right -PathType Leaf)) {
                $integrityFailures.Add("${label}: missing pair member")
                continue
            }
            $leftHash = (Get-FileHash -LiteralPath $left -Algorithm SHA256).Hash
            $rightHash = (Get-FileHash -LiteralPath $right -Algorithm SHA256).Hash
            if ($leftHash -ne $rightHash) {
                $integrityFailures.Add("${label}: hash mismatch")
            }
        }
        Add-AuditCheck `
            -Name 'git_visible_integrity' `
            -Passed ($pairs.Count -gt 0 -and $integrityFailures.Count -eq 0) `
            -Detail "pairs=$($pairs.Count) failures=$($integrityFailures -join ',')"
    }
}
else {
    $skipped.Add('git_visible_integrity')
}

if (-not [string]::IsNullOrWhiteSpace($CredentialScanFile)) {
    if (-not (Test-Path -LiteralPath $CredentialScanFile -PathType Leaf)) {
        Add-AuditCheck -Name 'credential_value_scan' -Passed $false -Detail "missing=$CredentialScanFile"
    }
    else {
        $credentialScan = Get-Content -LiteralPath $CredentialScanFile -Raw -Encoding UTF8 | ConvertFrom-Json
        $credentialStatus = [string](Get-HarnessPropertyValue -InputObject $credentialScan -Name 'status')
        Add-AuditCheck `
            -Name 'credential_value_scan' `
            -Passed ($credentialStatus -eq 'PASS') `
            -Detail "status=$credentialStatus"
    }
}
else {
    $skipped.Add('credential_value_scan')
}

$verdict = if ($errors.Count -eq 0) { 'PASS' } else { 'FAIL' }
$limitations = [System.Collections.Generic.List[string]]::new()
$limitations.Add('Raw JSONL proves tool calls and reported exit metadata, but does not by itself prove byte-complete command stdout.')
$limitations.Add('The read-only runner receipt is evidence input for EngineeringResult; it does not mutate or complete EngineeringResult automatically.')
if ($manifestPermissionMode -eq 'AUTO') {
    $limitations.Add('--auto is post-run detection only and is not a security or side-effect-prevention boundary, even in an isolated clone.')
}
$result = [ordered]@{
    verdict = $verdict
    session_id = $sessionId
    mode = $manifestMode
    task_mode = $manifestTaskMode
    permission_mode = $manifestPermissionMode
    execution_boundary = $manifestExecutionBoundary
    completed_skills = $skillSet
    skill_sequence = @($observedSkills)
    tools = $tools
    bash_command_count = $observedCommands.Count
    read_count = $readPaths.Count
    cli_version = $exportVersion
    model_ids = @($modelIds)
    checks = $checks
    skipped_checks = @($skipped)
    limitations = @($limitations)
    errors = @($errors)
    checked_at = (Get-Date).ToString('o')
}
$resultJson = ($result | ConvertTo-Json -Depth 50) + "`n"
if (-not [string]::IsNullOrWhiteSpace($VerdictFile)) {
    Write-HarnessText -Path $VerdictFile -Text $resultJson
}
Write-Output $resultJson
if ($verdict -ne 'PASS') {
    exit 1
}
exit 0
