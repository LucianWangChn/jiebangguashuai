@echo off
setlocal
pwsh.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_xingju_ai.ps1" -CleanDesktop
if errorlevel 1 (
  echo.
  echo [FAILED] Xingju AI did not start. Please keep this window and read the error above.
  pause
)
endlocal
