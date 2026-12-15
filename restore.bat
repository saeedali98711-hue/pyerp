@echo off
REM ============================================================
REM  PyERP database restore from backups\*.sql (pg_dump plain SQL)
REM  WARNING: this DROPS the current "pyerp" database and recreates
REM  it from the chosen dump. A safety snapshot of the current
REM  database is saved to backups\pre-restore_*.sql first.
REM  STOP the PyERP server (and close branch sessions) BEFORE
REM  running this script, or the drop will fail / corrupt sessions.
REM ============================================================
cd /d "%~dp0"
set PGBIN=%~dp0pg\pgsql\bin
set PSQL=%PGBIN%\psql.exe
set PGDUMP=%PGBIN%\pg_dump.exe

echo Available backups (newest first):
dir /b /o-d backups\*.sql 2>nul
if errorlevel 1 (
  echo No .sql backups found in backups\ - run backup.bat first.
  pause
  exit /b 1
)
set /p DUMPFILE=Copy the exact file name to restore: 
if not exist "backups\%DUMPFILE%" (
  echo File backups\%DUMPFILE% not found. Aborting.
  pause
  exit /b 1
)
echo.
echo You are about to REPLACE database "pyerp" with backups\%DUMPFILE%
set /p CONFIRM=Type RESTORE to continue: 
if not "%CONFIRM%"=="RESTORE" (
  echo Aborted.
  pause
  exit /b 1
)

echo [1/3] Safety snapshot of current database...
for /f "tokens=2 delims==" %%i in ('wmic os get localdatetime /value 2^>nul') set STAMP=%%i
set STAMP=%STAMP:~0,8%_%STAMP:~8,6%
"%PGDUMP%" -h 127.0.0.1 -p 5433 -U postgres -F p -f "backups\pre-restore_%STAMP%.sql" pyerp
if errorlevel 1 (
  echo ERROR: safety snapshot failed - aborting, nothing was changed.
  pause
  exit /b 1
)
echo Safety snapshot saved: backups\pre-restore_%STAMP%.sql

echo [2/3] Dropping and recreating database "pyerp"...
"%PSQL%" -h 127.0.0.1 -p 5433 -U postgres -d postgres -c "DROP DATABASE IF EXISTS pyerp WITH (FORCE);"
if errorlevel 1 ( echo ERROR: drop failed - is the PyERP server still running? & pause & exit /b 1 )
"%PSQL%" -h 127.0.0.1 -p 5433 -U postgres -d postgres -c "CREATE DATABASE pyerp OWNER postgres;"
if errorlevel 1 ( echo ERROR: create failed. & pause & exit /b 1 )

echo [3/3] Restoring backups\%DUMPFILE% ...
"%PSQL%" -h 127.0.0.1 -p 5433 -U postgres -d pyerp -f "backups\%DUMPFILE%"
if errorlevel 1 ( echo ERROR: restore failed - check the output above. & pause & exit /b 1 )
echo.
echo Restore complete. Start the server again: start-server.bat
pause
