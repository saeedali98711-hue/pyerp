@echo off
REM ============================================================
REM  PyERP full backup:
REM   1) pg_dump of the postgres database -> backups\*.sql
REM   2) restic encrypted snapshot of backups\ (optional, needs
REM      RESTIC_PASSWORD env var; repository defaults to
REM      backups-restic\repo - set RESTIC_REPOSITORY to point it
REM      at an external drive, e.g. D:\pyerp-backup\repo )
REM  Retention: 7 daily / 4 weekly / 6 monthly snapshots.
REM ============================================================
cd /d "%~dp0"
set PGDUMP=%~dp0pg\pgsql\bin\pg_dump.exe
set RESTIC=%~dp0tools\restic.exe
if not defined RESTIC_REPOSITORY set RESTIC_REPOSITORY=%~dp0backups-restic\repo

echo [1/2] Database dump...
py -m erp.backup --backend postgres --pg-host 127.0.0.1 --pg-port 5433 --pg-dbname pyerp --pg-user postgres --pg-dump "%PGDUMP%" --out backups
if errorlevel 1 (
  echo ERROR: database dump failed.
  pause
  exit /b 1
)

echo [2/2] Restic encrypted snapshot...
if not exist "%RESTIC%" (
  echo restic.exe not found in tools\ - run tools\download-tools.ps1 first.
  echo Plain dump above is still saved in backups\.
  pause
  exit /b 0
)
if not defined RESTIC_PASSWORD (
  echo RESTIC_PASSWORD is not set - skipping encrypted snapshot.
  echo Set it once ^(example^):  setx RESTIC_PASSWORD "your-strong-password"
  echo IMPORTANT: without this password the restic repo can never be restored.
  pause
  exit /b 0
)
"%RESTIC%" snapshots --repo "%RESTIC_REPOSITORY%" >nul 2>&1
if errorlevel 1 (
  echo Initializing restic repository: %RESTIC_REPOSITORY%
  "%RESTIC%" init --repo "%RESTIC_REPOSITORY%"
  if errorlevel 1 ( echo ERROR: restic init failed. & pause & exit /b 1 )
)
"%RESTIC%" backup --repo "%RESTIC_REPOSITORY%" backups
if errorlevel 1 ( echo ERROR: restic backup failed. & pause & exit /b 1 )
"%RESTIC%" forget --repo "%RESTIC_REPOSITORY%" --keep-daily 7 --keep-weekly 4 --keep-monthly 6 --prune
if errorlevel 1 ( echo WARNING: restic prune failed. )
echo.
echo Backup complete. Plain dumps: backups\   Encrypted repo: %RESTIC_REPOSITORY%
pause
