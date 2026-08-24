param(
    [string]$Environment = (Join-Path (Split-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) -Parent) ".local\ws63\environment.json")
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Test-RequiredPath([object]$Config, [string]$Name, [string]$PathType) {
    if ($Config.PSObject.Properties.Name -notcontains $Name -or
        [string]::IsNullOrWhiteSpace([string]$Config.$Name)) {
        return [pscustomobject]@{ name = $Name; ok = $false; path = $null; message = "missing config value" }
    }
    $path = [string]$Config.$Name
    $ok = Test-Path -LiteralPath $path -PathType $PathType
    [pscustomobject]@{ name = $Name; ok = $ok; path = $path; message = if ($ok) { "ok" } else { "path not found" } }
}

try {
    $environmentPath = (Resolve-Path -LiteralPath $Environment -ErrorAction Stop).ProviderPath
    $config = Get-Content -LiteralPath $environmentPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $checks = @(
        Test-RequiredPath $config "sdk_root" "Container"
        Test-RequiredPath $config "python" "Leaf"
        Test-RequiredPath $config "ccache" "Leaf"
        Test-RequiredPath $config "cmake" "Leaf"
        Test-RequiredPath $config "ninja" "Leaf"
        Test-RequiredPath $config "tool_env" "Container"
        Test-RequiredPath $config "burn_tool" "Leaf"
    )
    if (($checks | Where-Object name -eq "sdk_root").ok) {
        $buildEntry = Join-Path ([string]$config.sdk_root) "build.py"
        $checks += [pscustomobject]@{
            name = "sdk_build_entry"; ok = (Test-Path -LiteralPath $buildEntry -PathType Leaf)
            path = $buildEntry; message = if (Test-Path -LiteralPath $buildEntry -PathType Leaf) { "ok" } else { "path not found" }
        }
    }
    $checks | Format-Table name,ok,path,message -AutoSize
    $failed = @($checks | Where-Object { -not $_.ok })
    if ($failed.Count -gt 0) {
        Write-Host "ENVIRONMENT_INVALID ($($failed.Count) failed checks)" -ForegroundColor Red
        exit 20
    }
    Write-Host "ENVIRONMENT_OK" -ForegroundColor Green
    exit 0
} catch {
    Write-Host "ENVIRONMENT_INVALID: $($_.Exception.Message)" -ForegroundColor Red
    exit 20
}
