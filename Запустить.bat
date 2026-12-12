@echo off
chcp 65001 >nul
setlocal
echo AgentSecretary - Запустить
echo 1 - OCR
echo 2 - Vision
echo 3 - OCR + Vision
echo 4 - OCR + Vision Light
choice /C 1234 /M "Choose a project"
set "V=OCR"
if errorlevel 4 set "V=Light"
if errorlevel 3 if not errorlevel 4 set "V=OCRVision"
if errorlevel 2 if not errorlevel 3 set "V=Vision"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0manager.ps1" -Project %V% -Mode start
if errorlevel 1 echo AgentSecretary finished with an error.
pause
