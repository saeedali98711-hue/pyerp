@echo off
REM ============================================================
REM  PyERP launcher (server PC + opens the app in the browser)
REM  Central server for all client computers on the LAN.
REM  Clients open:  http://THIS-PC-IP:8069
REM ============================================================
cd /d "%~dp0"

REM start bundled PostgreSQL (detached) if not already running
"%~dp0pg\pgsql\bin\pg_ctl.exe" -D "%~dp0pg\data" -o "-p 5433" -l "%~dp0pg\pg.log" start >nul 2>&1

REM wait until PostgreSQL is ready
:wait
"%~dp0pg\pgsql\bin\pg_isready.exe" -h 127.0.0.1 -p 5433 >nul 2>&1
if errorlevel 1 (
  timeout /t 1 >nul
  goto wait
)

REM run the server (HTTP) for all clients
py -3.13 main.py --host 0.0.0.0 --port 8069 --threads 32 ^
  --backend postgres --pg-host 127.0.0.1 --pg-port 5433 --pg-dbname pyerp --pg-user postgres ^
  --backup-every 24 --backup-dir backups