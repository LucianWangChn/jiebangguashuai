# codearts_auto_dev.ps1 - auto type and submit PLAN_ONLY prompt into CodeArts Agent.
# Triggered from tablet via semantic_bridge.py. Verified base UI automation 2026-09-03.
# Sequence:
#   1. ensure CodeArts Agent is running (start if needed)
#   2. force window to foreground (minimize->restore->SetForegroundWindow->AppActivate)
#   3. Alt+U to open CodeArts chat panel
#   4. click chat input at (1100, 800) in scaled coords
#   5. paste prompt from clipboard
#   6. screenshot the ready state
#   7. press Enter automatically and screenshot the submitted state
# NOTE: the prompt itself is PLAN_ONLY, so auto Enter starts planning only; it does
# not authorize coding, cloud mutation, flashing, or physical-device operations.
# IMPORTANT: keep this file ASCII-only. Windows PowerShell 5.1 reads .ps1 with
# the ANSI codepage (GBK); any UTF-8 multibyte comment can corrupt line parsing.

param(
    [string]$Prompt = "",
    [string]$PromptFile = "",
    [string]$WorkDir = "",
    [string]$CodeArtsAgentPath = $env:CODEARTS_AGENT_EXE,
    [int]$ScreenshotDelaySeconds = 10,
    [switch]$ManualEnter
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Windows.Forms
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class W32CA {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int X, int Y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint f, uint dx, uint dy, uint d, IntPtr e);
}
"@
Add-Type -AssemblyName System.Drawing

$wshell = New-Object -ComObject WScript.Shell

function Resolve-CodeArtsAgent([string]$Requested) {
    $candidates = @(
        $Requested,
        (Get-Command 'codearts-agent.exe' -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1),
        (Join-Path $env:LOCALAPPDATA 'Programs\CodeArts Agent\codearts-agent.exe'),
        (Join-Path $env:ProgramFiles 'CodeArts Agent\codearts-agent.exe')
    )
    foreach ($candidate in $candidates) {
        if (-not [string]::IsNullOrWhiteSpace($candidate) -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            return [IO.Path]::GetFullPath($candidate)
        }
    }
    throw 'CodeArts Agent executable not found. Set CODEARTS_AGENT_EXE or pass -CodeArtsAgentPath.'
}

$agentExe = Resolve-CodeArtsAgent $CodeArtsAgentPath

function Get-AgentWindow {
    Get-Process -Name "codearts-agent" -ErrorAction SilentlyContinue |
        Where-Object { $_.MainWindowHandle -ne 0 } |
        Select-Object -First 1
}

function Wait-ForWindow([int]$TimeoutSeconds = 90) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $w = Get-AgentWindow
        if ($null -ne $w) { return $w }
        Start-Sleep -Milliseconds 500
    }
    return $null
}

function Force-Foreground($Window) {
    [W32CA]::ShowWindow($Window.MainWindowHandle, 6) | Out-Null
    Start-Sleep -Milliseconds 300
    [W32CA]::ShowWindow($Window.MainWindowHandle, 9) | Out-Null
    Start-Sleep -Milliseconds 400
    [W32CA]::SetForegroundWindow($Window.MainWindowHandle) | Out-Null
    [W32CA]::BringWindowToTop($Window.MainWindowHandle) | Out-Null
    Start-Sleep -Milliseconds 400
    $null = $wshell.AppActivate($Window.Id)
    Start-Sleep -Seconds 1
    $fg = [W32CA]::GetForegroundWindow()
    return ($fg -eq $Window.MainWindowHandle)
}

function Save-Screenshot($Window, [string]$Path) {
    if (-not $Window) { return $false }
    Add-Type -AssemblyName System.Drawing -ErrorAction SilentlyContinue
    Add-Type @"
using System;
using System.Runtime.InteropServices;
public class W32Cap2 {
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L,T,R,B; }
}
"@ -ErrorAction SilentlyContinue
    $rc = New-Object W32Cap2+RECT
    [W32Cap2]::GetWindowRect($Window.MainWindowHandle, [ref]$rc) | Out-Null
    $x = [int]$rc.L; $y = [int]$rc.T
    $w = [int]$rc.R - $x; $h = [int]$rc.B - $y
    if ($w -le 0 -or $h -le 0) { return $false }
    $bmp = New-Object System.Drawing.Bitmap $w, $h
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.CopyFromScreen($x, $y, 0, 0, (New-Object System.Drawing.Size($w, $h)))
    $bmp.Save($Path)
    $g.Dispose(); $bmp.Dispose()
    return $true
}

# 1. resolve prompt
$promptText = ""
if (-not [string]::IsNullOrWhiteSpace($PromptFile)) {
    $promptText = [System.IO.File]::ReadAllText($PromptFile, [System.Text.Encoding]::UTF8).Trim()
} elseif (-not [string]::IsNullOrWhiteSpace($Prompt)) {
    $promptText = $Prompt
}
if ([string]::IsNullOrWhiteSpace($promptText)) {
    Write-Output "ERROR: no prompt"
    exit 1
}

# 2. ensure CodeArts Agent running
$window = Get-AgentWindow
if ($null -eq $window) {
    Write-Output "starting CodeArts Agent..."
    if (-not (Test-Path $agentExe)) {
        Write-Output "ERROR: agent exe not found"
        exit 2
    }
    if (-not [string]::IsNullOrWhiteSpace($WorkDir)) {
        Start-Process -FilePath $agentExe -ArgumentList "`"$WorkDir`""
    } else {
        Start-Process -FilePath $agentExe
    }
    $window = Wait-ForWindow -TimeoutSeconds 90
    if ($null -eq $window) {
        Write-Output "ERROR: no window appeared"
        exit 3
    }
    Start-Sleep -Seconds 12
} else {
    Write-Output "CodeArts Agent already running"
}

# 2b. if window shows welcome page (no workspace) and WorkDir given, open folder
$title = $window.MainWindowTitle
Write-Output ("window title: " + $title)
if ($title -match "Welcome|welcome" -and -not [string]::IsNullOrWhiteSpace($WorkDir)) {
    Write-Output "welcome page; opening repo folder..."
    $cli = Join-Path (Split-Path -Parent $agentExe) 'bin\codearts-agent.cmd'
    if (-not (Test-Path -LiteralPath $cli -PathType Leaf)) {
        throw "CodeArts workspace launcher not found next to executable: $cli"
    }
    Start-Process -FilePath $cli -ArgumentList "-r `"$WorkDir`"" -Wait:$false
    Start-Sleep -Seconds 15
    $window = Get-AgentWindow
    $title = $window.MainWindowTitle
    Write-Output ("title after open: " + $title)
}

# 3. force foreground
$fgOk = Force-Foreground $window
Write-Output ("foreground ok: " + $fgOk)
Start-Sleep -Seconds 1

# 4. Alt+U to open chat panel
[System.Windows.Forms.SendKeys]::SendWait("%u")
Start-Sleep -Seconds 4
Write-Output "pressed Alt+U (chat panel)"

# 5. click chat input at verified scaled coords (1100, 800)
$ix = 1100
$iy = 800
Write-Output ("input target: $ix,$iy")
[W32CA]::SetCursorPos($ix, $iy) | Out-Null
Start-Sleep -Milliseconds 400
[W32CA]::mouse_event(0x02, 0, 0, 0, [IntPtr]::Zero) | Out-Null
[W32CA]::mouse_event(0x04, 0, 0, 0, [IntPtr]::Zero) | Out-Null
Start-Sleep -Seconds 1

# 6. paste prompt
Set-Clipboard -Value $promptText
Start-Sleep -Milliseconds 600
[System.Windows.Forms.SendKeys]::SendWait("^v")
Start-Sleep -Seconds 2
Write-Output "pasted prompt"

# 7. capture the ready state
$preShot = Join-Path $env:USERPROFILE ("Desktop\codearts_auto_ready_" + (Get-Date -Format 'HHmmss') + ".png")
Save-Screenshot $window $preShot | Out-Null
Write-Output ("ready screenshot: " + $preShot)

if ($ManualEnter) {
    Write-Output "PROMPT_READY_IN_INPUT (ManualEnter requested)"
    exit 0
}

# 8. submit automatically. PLAN_ONLY keeps this side-effect-free beyond planning.
[System.Windows.Forms.SendKeys]::SendWait("{ENTER}")
Write-Output "pressed Enter (PLAN_ONLY submitted)"
Start-Sleep -Seconds 2

$postShot = Join-Path $env:USERPROFILE ("Desktop\codearts_auto_submitted_" + (Get-Date -Format 'HHmmss') + ".png")
Save-Screenshot $window $postShot | Out-Null
Write-Output ("submitted screenshot: " + $postShot)
Write-Output "PROMPT_SUBMITTED_PLAN_ONLY"
exit 0
