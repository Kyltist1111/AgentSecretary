@echo off
chcp 65001 >nul
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
echo ============================================
echo   AgentSecretary - GitHub upload
 echo ============================================
if not exist "manager.ps1" (
  echo ERROR: Put this BAT next to manager.ps1 in AgentSecretary.
  pause
  exit /b 1
)
if not exist ".gitignore" (
  echo ERROR: Missing .gitignore. Upload stopped.
  pause
  exit /b 1
)
where git >nul 2>&1
if errorlevel 1 (
  echo Git for Windows is not installed.
  echo Download: https://git-scm.com/downloads/win
  echo Install Git, then rerun this file.
  pause
  exit /b 1
)
for /f "delims=" %%A in ('git config --global user.name 2^>nul') do set "GIT_NAME=%%A"
for /f "delims=" %%A in ('git config --global user.email 2^>nul') do set "GIT_EMAIL=%%A"
if not defined GIT_NAME (
  echo Git does not know your name.
  set /p "AUTHOR_NAME=Enter your GitHub username: "
  if not defined AUTHOR_NAME exit /b 1
  if not exist ".git" git init || goto :failure
  git config --local user.name "!AUTHOR_NAME!" || goto :failure
)
if not exist ".git" (
  git init || goto :failure
)
if not defined GIT_EMAIL (
  echo Enter your commit email. You can use your GitHub noreply email.
  set /p "AUTHOR_EMAIL=Commit email: "
  if not defined AUTHOR_EMAIL exit /b 1
  git config --local user.email "!AUTHOR_EMAIL!" || goto :failure
)
git branch -M main || goto :failure
for /f "delims=" %%A in ('git remote get-url origin 2^>nul') do set "EXISTING_ORIGIN=%%A"
if defined EXISTING_ORIGIN (
  if /i not "!EXISTING_ORIGIN!"=="https://github.com/Kyltist1111/AgentSecretary.git" if /i not "!EXISTING_ORIGIN!"=="https://github.com/Kyltist1111/AgentSecretary" (
    echo ERROR: This folder is linked to another remote: !EXISTING_ORIGIN!
    pause
    exit /b 1
  )
) else (
  git remote add origin https://github.com/Kyltist1111/AgentSecretary.git || goto :failure
)
echo.
echo Check the list before the upload. Models, venv, runtime and logs must be excluded.
git add -A || goto :failure
git status --short
 echo.
choice /C YN /M "Continue and upload these files to private GitHub repo"
if errorlevel 2 (
  echo Cancelled. No files uploaded.
  pause
  exit /b 0
)
git diff --cached --quiet
if errorlevel 1 (
  git commit -m "Initial release: AgentSecretary" || goto :failure
) else (
  echo No new files to commit.
)
echo Uploading to GitHub. Sign in in your browser if prompted.
git push -u origin main || goto :failure
echo.
echo SUCCESS: https://github.com/Kyltist1111/AgentSecretary
 echo You can delete this temporary BAT after verifying the repository.
pause
exit /b 0
:failure
echo.
echo ERROR. See messages above. Existing local files were not deleted.
pause
exit /b 1
