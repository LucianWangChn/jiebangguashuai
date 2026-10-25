[CmdletBinding()]
param(
    [switch]$Restore
)

# A reversible presentation workspace. Windows desktop icons are user-wide,
# so the original setting is saved before we hide them; a separate virtual
# desktop keeps ordinary work windows out of the presentation view.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$stateDir = Join-Path $root '.local\demo'
$stateFile = Join-Path $stateDir 'clean-desktop-state.json'
$advancedKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced'

function Refresh-DesktopShell() {
    # This asks Explorer to reread per-user desktop settings without restarting
    # it, so any running development tools stay open.
    & "$env:SystemRoot\System32\rundll32.exe" 'user32.dll,UpdatePerUserSystemParameters' '1, True'
}

function Open-NewVirtualDesktop() {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DemoDesktopKeys {
  [DllImport("user32.dll")] public static extern void keybd_event(byte key, byte scan, uint flags, UIntPtr extra);
}
'@ -ErrorAction SilentlyContinue
    $up = [uint32]2
    # Win + Ctrl + D is Windows' built-in "new virtual desktop" shortcut.
    [DemoDesktopKeys]::keybd_event(0x5B, 0, 0, [UIntPtr]::Zero)
    [DemoDesktopKeys]::keybd_event(0x11, 0, 0, [UIntPtr]::Zero)
    [DemoDesktopKeys]::keybd_event(0x44, 0, 0, [UIntPtr]::Zero)
    [DemoDesktopKeys]::keybd_event(0x44, 0, $up, [UIntPtr]::Zero)
    [DemoDesktopKeys]::keybd_event(0x11, 0, $up, [UIntPtr]::Zero)
    [DemoDesktopKeys]::keybd_event(0x5B, 0, $up, [UIntPtr]::Zero)
}

if ($Restore) {
    if (-not (Test-Path -LiteralPath $stateFile -PathType Leaf)) {
        Write-Host '[INFO] No saved desktop-icon setting; nothing to restore.'
        exit 0
    }
    $state = Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json
    Set-ItemProperty -Path $advancedKey -Name HideIcons -Type DWord -Value ([int]$state.previous_hide_icons)
    Refresh-DesktopShell
    Remove-Item -LiteralPath $stateFile -Force
    Write-Host '[PASS] Desktop icons restored to their previous setting.'
    exit 0
}

New-Item -ItemType Directory -Force -Path $stateDir | Out-Null
$createDesktop = -not (Test-Path -LiteralPath $stateFile -PathType Leaf)
if ($createDesktop) {
    $previous = (Get-ItemProperty -Path $advancedKey -Name HideIcons -ErrorAction SilentlyContinue).HideIcons
    if ($null -eq $previous) { $previous = 0 }
    [ordered]@{
        previous_hide_icons = [int]$previous
        created_at = (Get-Date).ToString('o')
    } | ConvertTo-Json | Set-Content -LiteralPath $stateFile -Encoding UTF8
}

if ($createDesktop) {
    Open-NewVirtualDesktop
    Start-Sleep -Milliseconds 350
}
Set-ItemProperty -Path $advancedKey -Name HideIcons -Type DWord -Value 1
Refresh-DesktopShell
Write-Host '[PASS] Opened a clean presentation desktop. Icons are hidden temporarily.'
Write-Host "       Restore later: pwsh -File `"$PSScriptRoot\open_clean_demo_desktop.ps1`" -Restore"
