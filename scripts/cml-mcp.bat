@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0cml-mcp.ps1" %*
exit /b %ERRORLEVEL%
