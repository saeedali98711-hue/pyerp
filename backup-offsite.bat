@echo off
REM ============================================================
REM  Copy PyERP backups offsite with rclone (free).
REM  One-time setup (opens browser to sign in to Google Drive):
REM     tools\rclone.exe config
REM  Create a remote named:  pyerpbackups
REM  Then this script copies backups\*.sql to  pyerpbackups:PyERP
REM  Any cloud works: Google Drive (15GB free), OneDrive, S3, etc.
REM ============================================================
cd /d "%~dp0"
set RCLONE=%~dp0tools\rclone.exe
if not exist "%RCLONE%" (
  echo rclone.exe not found in tools\ - run tools\download-tools.ps1 first.
  pause
  exit /b 1
)
"%RCLONE%" listremotes | findstr /i /c:"pyerpbackups:" >nul
if errorlevel 1 (
  echo Remote "pyerpbackups" is not configured yet.
  echo Run:  tools\rclone.exe config   ^(create remote named pyerpbackups^)
  pause
  exit /b 1
)
echo Copying backups to pyerpbackups:PyERP ...
"%RCLONE%" copy backups pyerpbackups:PyERP --include "*.sql" --include "*.sqlite" --exclude "*restic*"
if errorlevel 1 ( echo ERROR: rclone copy failed. & pause & exit /b 1 )
echo Offsite copy complete.
pause
