@echo off
REM PyERP v14 single-file-ish installer: bundled PostgreSQL + Python launcher
cd /d "%~dp0"
echo ============================================
echo   PyERP v14 - Quick Install / Start
echo ============================================
where py >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Python launcher not found. Install Python 3.12+ from python.org
  pause
  exit /b 1
)
"%~dp0pg\pgsql\bin\pg_ctl.exe" -D "%~dp0pg\data" -o "-p 5433" -l "%~dp0pg\pg.log" start >nul 2>&1
:wait
"%~dp0pg\pgsql\bin\pg_isready.exe" -h 127.0.0.1 -p 5433 >nul 2>&1
if errorlevel 1 (
  timeout /t 1 >nul
  goto wait
)
echo Starting PyERP on http://127.0.0.1:8069 ...
start "" http://127.0.0.1:8069
py -3.13 main.py --host 0.0.0.0 --port 8069 --threads 32 --backend postgres --pg-host 127.0.0.1 --pg-port 5433 --pg-dbname pyerp --pg-user postgres --backup-every 24 --backup-dir backups
pause