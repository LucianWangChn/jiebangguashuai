[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
try {
    Write-Host 'CodeArts CLI authorization. Paste the two values locally; input is hidden.'
    $secureAK = Read-Host 'Access Key Id (AK)' -AsSecureString
    $secureSK = Read-Host 'Secret Access Key (SK)' -AsSecureString
    $env:CODEARTS_CLI_AK = ConvertFrom-SecureString $secureAK -AsPlainText
    $env:CODEARTS_CLI_SK = ConvertFrom-SecureString $secureSK -AsPlainText
    $localCli = (Get-Command codearts -ErrorAction Stop).Source
    $env:CODEARTS_CLI_PATH = $localCli
    & (Join-Path $projectRoot 'engineering/tools/codearts-env-launcher.ps1') -InitializeSecretFileFromProcess -RepositoryRoot $projectRoot
    if (-not $?) { throw 'Local configuration was not saved.' }
    $env:CODEARTS_CLI_AK = ConvertFrom-SecureString $secureAK -AsPlainText
    $env:CODEARTS_CLI_SK = ConvertFrom-SecureString $secureSK -AsPlainText
    $env:CODEARTS_CLI_PATH = $localCli
    & $localCli models
    if ($LASTEXITCODE -ne 0) { throw 'CodeArts model access is not confirmed.' }
    Write-Host 'Dedicated local configuration saved. Return to the home dashboard and start the development task.'
}
finally {
    Remove-Item Env:CODEARTS_CLI_AK,Env:CODEARTS_CLI_SK,Env:CODEARTS_CLI_PATH -ErrorAction SilentlyContinue
    Remove-Variable secureAK,secureSK -ErrorAction SilentlyContinue
}
