[CmdletBinding()]
param(
    [string]$PromptFile = '',
    [string]$WorkDir = '',
    [string]$Title = 'Xingju AI - Finals PLAN_ONLY',
    [switch]$ValidateOnly
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
if ([string]::IsNullOrWhiteSpace($WorkDir)) {
    $WorkDir = $root
}
$WorkDir = [IO.Path]::GetFullPath($WorkDir)
$secretFile = Join-Path $root '.local\secrets\codearts.env'
$validator = Join-Path $root 'engineering\tools\codearts-env-launcher.ps1'
$localDemo = Join-Path $root '.local\demo'
New-Item -ItemType Directory -Force -Path $localDemo | Out-Null

function Read-StrictEnvFile([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "CodeArts secret file missing: $Path"
    }
    $result = @{}
    foreach ($line in Get-Content -LiteralPath $Path -Encoding UTF8) {
        if ([string]::IsNullOrWhiteSpace($line)) { continue }
        $separator = $line.IndexOf('=')
        if ($separator -le 0) { throw 'Malformed CodeArts environment file.' }
        $name = $line.Substring(0, $separator).Trim()
        $value = $line.Substring($separator + 1).Trim()
        if ($name -notin @('CODEARTS_CLI_PATH', 'CODEARTS_CLI_AK', 'CODEARTS_CLI_SK')) {
            throw "Unexpected CodeArts environment key: $name"
        }
        if ([string]::IsNullOrWhiteSpace($value)) { throw "Empty CodeArts environment value: $name" }
        $result[$name] = $value
    }
    foreach ($name in @('CODEARTS_CLI_PATH', 'CODEARTS_CLI_AK', 'CODEARTS_CLI_SK')) {
        if (-not $result.ContainsKey($name)) { throw "Missing CodeArts environment key: $name" }
    }
    return $result
}

if (-not (Test-Path -LiteralPath $validator -PathType Leaf)) {
    throw "CodeArts environment validator missing: $validator"
}

# Reuse the repository's strict ignored-file / ACL validation before reading secrets.
& pwsh -NoProfile -File $validator -ValidateOnly
if ($LASTEXITCODE -ne 0) {
    throw 'CodeArts environment validation failed.'
}

$codearts = Read-StrictEnvFile $secretFile
$cli = [IO.Path]::GetFullPath([string]$codearts['CODEARTS_CLI_PATH'])
if (-not (Test-Path -LiteralPath $cli -PathType Leaf)) {
    throw "CodeArts CLI not found: $cli"
}

$env:CODEARTS_CLI_PATH = $cli
$env:CODEARTS_CLI_AK = [string]$codearts['CODEARTS_CLI_AK']
$env:CODEARTS_CLI_SK = [string]$codearts['CODEARTS_CLI_SK']
try {
    $version = (& $cli --version 2>&1 | Out-String).Trim()
    # The interactive demo depends on the vendor TUI contract, not the frozen
    # 26.8.8 audit receipt. Accept a released 26.x CLI and print its exact
    # version so an upgrade is visible rather than failing after the tablet
    # has already said “正在启动码道”.
    if ($version -notmatch '^26\.\d+\.\d+$') {
        throw "CodeArts CLI must be a released 26.x build, observed: $version"
    }
    Write-Host "[PASS] CodeArts CLI $version"

    if ($ValidateOnly) {
        Write-Host 'CODEARTS_FINALS_CLI_READY'
        exit 0
    }

    if ([string]::IsNullOrWhiteSpace($PromptFile)) {
        throw '-PromptFile is required unless -ValidateOnly is used.'
    }
    $PromptFile = [IO.Path]::GetFullPath($PromptFile)
    if (-not (Test-Path -LiteralPath $PromptFile -PathType Leaf)) {
        throw "PLAN_ONLY prompt missing: $PromptFile"
    }
    if (-not $PromptFile.StartsWith($root, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw 'PLAN_ONLY prompt must stay inside the repository working tree.'
    }

    # The visible child console inherits validated process-only credentials.  The
    # generated worker script contains paths and the fixed task only, never AK/SK.
    $env:JBG_FINALS_CODEARTS_PROMPT = $PromptFile
    $env:JBG_FINALS_CODEARTS_WORKDIR = $WorkDir
    $env:JBG_FINALS_CODEARTS_TITLE = $Title
    $env:JBG_FINALS_CODEARTS_MESSAGE = '请读取附件中的决赛 PLAN_ONLY 任务，先检查仓库现状，再输出需求分类、缺口、跨层影响、分阶段计划和验收矩阵。只做规划，不修改代码、不写云端、不烧录。'

    $workerFile = Join-Path $localDemo 'codearts-finals-worker.ps1'
    $worker = @'
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$Host.UI.RawUI.WindowTitle = $env:JBG_FINALS_CODEARTS_TITLE
Set-Location -LiteralPath $env:JBG_FINALS_CODEARTS_WORKDIR
Write-Host '=== Xingju AI / CodeArts CLI / PLAN_ONLY ===' -ForegroundColor Cyan
Write-Host ('Workspace: ' + $env:JBG_FINALS_CODEARTS_WORKDIR)
  Write-Host ('Prompt:    ' + $env:JBG_FINALS_CODEARTS_PROMPT)
  Write-Host ''
  $prompt = [IO.File]::ReadAllText($env:JBG_FINALS_CODEARTS_PROMPT, [Text.UTF8Encoding]::new($false))
  Write-Host 'Starting the interactive CodeArts TUI with the PLAN_ONLY prompt...' -ForegroundColor Yellow
  Write-Host 'Observe its task, tool, and planning panels. Do not approve any write action.' -ForegroundColor Yellow
  # `codearts <project>` is the vendor's interactive TUI.  `codearts run` is
  # intentionally not used here: it reduces the demonstration to a one-line
  # command and hides the planning trace the presenter needs to show.
  & $env:CODEARTS_CLI_PATH $env:JBG_FINALS_CODEARTS_WORKDIR --prompt $prompt
$exitCode = $LASTEXITCODE
Write-Host ''
Write-Host ('CodeArts finished with exit=' + $exitCode) -ForegroundColor Cyan
'@
    [IO.File]::WriteAllText($workerFile, $worker, [Text.UTF8Encoding]::new($false))

    $process = Start-Process -FilePath 'pwsh' -ArgumentList @(
        '-NoLogo', '-NoProfile', '-NoExit', '-File', $workerFile
    # This is deliberately a visible, independent terminal: the task asks the
    # presenter to show CodeArts' interactive TUI rather than a hidden runner.
    ) -WorkingDirectory $WorkDir -WindowStyle Normal -PassThru
    Write-Host ("CODEARTS_FINALS_PLAN_STARTED pid=" + $process.Id)
    exit 0
}
finally {
    Remove-Item Env:CODEARTS_CLI_PATH,Env:CODEARTS_CLI_AK,Env:CODEARTS_CLI_SK -ErrorAction SilentlyContinue
    Remove-Item Env:JBG_FINALS_CODEARTS_PROMPT,Env:JBG_FINALS_CODEARTS_WORKDIR,Env:JBG_FINALS_CODEARTS_TITLE,Env:JBG_FINALS_CODEARTS_MESSAGE -ErrorAction SilentlyContinue
}
