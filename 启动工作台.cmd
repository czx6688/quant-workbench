@echo off
setlocal
title Quant Workbench Launcher
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start-workbench.ps1" %*
if errorlevel 1 (
  echo.
  echo Startup failed. See the message above and var\logs.
  pause
)
endlocal
