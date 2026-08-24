$ErrorActionPreference = "Stop"
$moduleRoot = Split-Path $PSScriptRoot -Parent
$overlay = Join-Path $moduleRoot "internal\install-overlay.ps1"

$collisionObserved = $false
try {
    & {
        param(
            [ValidateSet("ROOM_NODE", "ENV_NODE")]
            [string]$Profile = "ROOM_NODE"
        )
        $profile = "sdk-profile-file-content"
    } -Profile "ROOM_NODE"
} catch {
    $collisionObserved = $_.FullyQualifiedErrorId -eq "ValidateSetFailure"
}
if (-not $collisionObserved) {
    throw "PowerShell no longer demonstrated the case-insensitive Profile/profile ValidateSet collision."
}

$safeResult = & {
    param(
        [ValidateSet("ROOM_NODE", "ENV_NODE")]
        [string]$Profile = "ROOM_NODE"
    )
    $profileText = "sdk-profile-file-content"
    [pscustomobject]@{
        SelectedProfile = $Profile
        ProfileText = $profileText
    }
} -Profile "ENV_NODE"
if ($safeResult.SelectedProfile -ne "ENV_NODE" -or
    $safeResult.ProfileText -ne "sdk-profile-file-content") {
    throw "A distinct profileText local variable did not preserve the Profile parameter."
}

$tokens = $null
$parseErrors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile(
    $overlay,
    [ref]$tokens,
    [ref]$parseErrors
)
if ($parseErrors.Count -gt 0) {
    $parseErrors | Format-List
    throw "install-overlay.ps1 contains PowerShell parse errors."
}

$profileParameter = @($ast.ParamBlock.Parameters | Where-Object {
    $_.Name.VariablePath.UserPath -ceq "Profile"
})
if ($profileParameter.Count -ne 1 -or -not ($profileParameter[0].Attributes | Where-Object {
    $_.TypeName.Name -eq "ValidateSet"
})) {
    throw "install-overlay.ps1 must expose one validated Profile parameter."
}

$profileAssignments = @($ast.FindAll({
    param($node)
    $node -is [Management.Automation.Language.AssignmentStatementAst] -and
        $node.Left -is [Management.Automation.Language.VariableExpressionAst] -and
        $node.Left.VariablePath.UserPath -ieq "Profile"
}, $true))
if ($profileAssignments.Count -ne 0) {
    throw "install-overlay.ps1 reassigns Profile through a case-insensitive variable name."
}

$profileTextAssignments = @($ast.FindAll({
    param($node)
    $node -is [Management.Automation.Language.AssignmentStatementAst] -and
        $node.Left -is [Management.Automation.Language.VariableExpressionAst] -and
        $node.Left.VariablePath.UserPath -ceq "profileText" -and
        $node.Right.Extent.Text -match 'ReadAllText\(\$profilePath,\s*\[Text\.Encoding\]::UTF8\)'
}, $true))
if ($profileTextAssignments.Count -ne 1) {
    throw "install-overlay.ps1 must keep SDK profile file content in the distinct profileText local variable."
}

Write-Host "POWERSHELL_PROFILE_VARIABLE_COLLISION_TEST PASS"
