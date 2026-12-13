@echo off
setlocal DisableDelayedExpansion
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0launch.ps1" -Desktop
set "studioExit=%errorlevel%"
if not "%studioExit%"=="0" (
  echo GUI startup failed. Run Setup.bat or check the error message.
  pause
)
exit /b %studioExit%
