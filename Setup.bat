@echo off
setlocal DisableDelayedExpansion
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0launch.ps1" -Setup -SetupOnly -Interactive
set "studioExit=%errorlevel%"
if not "%studioExit%"=="0" echo Setup failed. Read the message above and run Setup.bat again.
pause
exit /b %studioExit%
