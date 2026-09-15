[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string]$CredentialCsv,
    [string]$ProjectId = $env:PROJECT_ID,
    [string]$Region = 'cn-north-4',
    [Parameter(ValueFromRemainingArguments = $true)] [string[]]$PythonArgs
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$record = Import-Csv -LiteralPath $CredentialCsv |
    Where-Object { $_.'Access Key Id' -and $_.'Secret Access Key' } |
    Select-Object -First 1
if ($null -eq $record) { throw 'No AK/SK record was found in the supplied CSV.' }
if ([string]::IsNullOrWhiteSpace($ProjectId)) { throw 'Set PROJECT_ID or pass -ProjectId.' }

try {
    $env:HUAWEICLOUD_SIS_AK = $record.'Access Key Id'
    $env:HUAWEICLOUD_SIS_SK = $record.'Secret Access Key'
    $env:HUAWEICLOUD_SIS_PROJECT_ID = $ProjectId
    $env:HUAWEICLOUD_SIS_REGION = $Region
    $env:SIS_SDK_PATH = Join-Path $repoRoot '.local\sis-sdk'
    $env:SHERPA_ONNX_PATH = Join-Path $repoRoot '.local\sherpa'
    python -m voice.xiaoxing @PythonArgs
    exit $LASTEXITCODE
} finally {
    Remove-Item Env:HUAWEICLOUD_SIS_AK,Env:HUAWEICLOUD_SIS_SK -ErrorAction SilentlyContinue
}
