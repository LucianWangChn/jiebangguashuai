# run.ps1 - run the Agent with the external stdx runtime first on PATH.

[CmdletBinding()]
param(
    [Parameter(Position = 0, ValueFromRemainingArguments = $true)]
    [string[]]$AgentArgs
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot

function Resolve-StdxPath {
    $candidates = @()
    if ($env:CANGJIE_STDX_PATH) {
        $candidates += $env:CANGJIE_STDX_PATH
    }

    $localLibRoot = [IO.Path]::GetFullPath((Join-Path $root "..\..\tools\CangjieMagic\libs"))
    if (Test-Path -LiteralPath $localLibRoot) {
        $httpCjos = Get-ChildItem -LiteralPath $localLibRoot -Recurse -Filter "stdx.net.http.cjo" -File
        foreach ($httpCjo in $httpCjos) {
            $candidates += $httpCjo.DirectoryName
        }
    }

    foreach ($candidate in $candidates) {
        if (-not $candidate) {
            continue
        }
        $resolved = [IO.Path]::GetFullPath($candidate)
        $cjo = Join-Path $resolved "stdx.net.http.cjo"
        $dll = Join-Path $resolved "libstdx.net.http.dll"
        if ((Test-Path -LiteralPath $cjo -PathType Leaf) -and
            (Test-Path -LiteralPath $dll -PathType Leaf)) {
            return $resolved
        }
    }

    throw "CANGJIE_STDX_PATH is missing or invalid; stdx.net.http.cjo and libstdx.net.http.dll are required"
}

$agentExe = Join-Path $root "build\bin\agent.exe"
if (-not (Test-Path -LiteralPath $agentExe -PathType Leaf)) {
    throw "agent.exe is missing; run agent\build.ps1 first"
}

$stdxPath = Resolve-StdxPath
$originalPath = $env:PATH
try {
    $env:PATH = "$stdxPath;$originalPath"
    & $agentExe @AgentArgs
    $agentExitCode = $LASTEXITCODE
} finally {
    $env:PATH = $originalPath
}

exit $agentExitCode
