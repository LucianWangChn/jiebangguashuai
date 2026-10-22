# Local toolchain paths are kept in ignored configuration, never in source.
param(
    [ValidateSet('Doctor','Build','Tests','Run')][string]$Action = 'Doctor',
    [string]$ConfigPath,
    [Parameter(ValueFromRemainingArguments=$true)][string[]]$AgentArgs
)
$ErrorActionPreference = 'Stop'
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
if (-not $ConfigPath) { $ConfigPath = Join-Path $repo '.local/toolchain.json' }
if (-not (Test-Path -LiteralPath $ConfigPath -PathType Leaf)) {
    throw 'Missing local toolchain config. Use engineering/tools/toolchain.example.json as the shape.'
}
$config = Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
$sdk = [IO.Path]::GetFullPath($config.cangjie_home)
$stdx = [IO.Path]::GetFullPath($config.stdx_path)
$python = [IO.Path]::GetFullPath($config.python_path)
foreach ($file in @((Join-Path $sdk 'envsetup.ps1'), (Join-Path $sdk 'bin/cjc.exe'),
    (Join-Path $stdx 'stdx.net.http.cjo'),(Join-Path $stdx 'libstdx.net.http.dll'),$python)) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw 'Configured toolchain artifact is missing' }
}
$workspace = $repo
if ($config.workspace_alias) {
    $item = Get-Item -LiteralPath $config.workspace_alias
    if ($item.LinkType -ne 'Junction' -or [IO.Path]::GetFullPath($item.Target) -ne $repo) {
        throw 'workspace_alias must be a junction to this exact repository'
    }
    $workspace = $item.FullName
}
$previousPath = $env:PATH
$previousHome = $env:CANGJIE_HOME
$previousStdx = $env:CANGJIE_STDX_PATH
try {
    . (Join-Path $sdk 'envsetup.ps1')
    $env:CANGJIE_STDX_PATH = $stdx
    $env:PATH = (Split-Path -Parent $python) + ';' + $env:PATH
    $compilerVersion = (& (Join-Path $sdk 'bin/cjc.exe') --version | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $compilerVersion -notmatch 'Compiler: 1\.0\.0\s') {
        throw 'This project requires Cangjie 1.0.0'
    }
    if ($Action -eq 'Doctor') { Write-Output 'AGENT_TOOLCHAIN_OK cangjie=1.0.0 stdx=present python=present'; exit 0 }
    if ($Action -eq 'Build') { & (Join-Path $workspace 'agent/build.ps1') -SkipRun }
    elseif ($Action -eq 'Tests') { & (Join-Path $workspace 'agent/build.ps1') -Tests }
    else { & (Join-Path $workspace 'agent/run.ps1') @AgentArgs }
    if ($LASTEXITCODE -ne 0) { throw "Agent command failed with exit code $LASTEXITCODE" }
} finally {
    $env:PATH = $previousPath
    $env:CANGJIE_HOME = $previousHome
    $env:CANGJIE_STDX_PATH = $previousStdx
}
