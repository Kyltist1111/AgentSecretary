@echo off
chcp 65001 >nul
setlocal
echo AgentSecretary - Установить
set "FAIL=0"
echo.
echo ==== OCR ====
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0manager.ps1" -Project OCR -Mode install
if errorlevel 1 set "FAIL=1"
echo.
echo ==== Vision ====
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0manager.ps1" -Project Vision -Mode install
if errorlevel 1 set "FAIL=1"
echo.
echo ==== OCRVision ====
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0manager.ps1" -Project OCRVision -Mode install
if errorlevel 1 set "FAIL=1"
echo.
echo ==== Light ====
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0manager.ps1" -Project Light -Mode install
if errorlevel 1 set "FAIL=1"
echo.
if "%FAIL%"=="1" (
 echo Some checks failed. Review the output above.
 ) else (
 echo All four projects completed.
 )
pause
exit /b %FAIL%
