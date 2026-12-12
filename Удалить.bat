@echo off
chcp 65001 >nul
echo WARNING! This deletes the AgentSecretary folder, including WORKING FILES.
echo External Ollama models and installed software are preserved.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0manager.ps1" -Mode uninstall
if errorlevel 1 echo Deletion cancelled or failed.
pause
