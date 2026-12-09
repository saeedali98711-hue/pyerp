@echo off
REM ============================================================
REM  PyERP - central server for branches over the INTERNET.
REM  Run this on the central machine (cloud/VPS or a PC with
REM  a public IP / port forwarding).
REM  Clients connect from any branch via a browser:
REM     https://YOUR-SERVER-IP-OR-DOMAIN:8069
REM ============================================================
cd /d "%~dp0"

"%~dp0pg\pgsql\bin\pg_ctl.exe" -D "%~dp0pg\data" -o "-p 5433" -l "%~dp0pg\pg.log" start >nul 2>&1

:wait
"%~dp0pg\pgsql\bin\pg_isready.exe" -h 127.0.0.1 -p 5433 >nul 2>&1
if errorlevel 1 (
  timeout /t 1 >nul
  goto wait
)

py main.py --host 0.0.0.0 --port 8069 --threads 64 ^
  --backend postgres --pg-host 127.0.0.1 --pg-port 5433 --pg-dbname pyerp --pg-user postgres ^
  --tls-cert deploy\certs\server.pem --tls-key deploy\certs\server.key ^
  --backup-every 12 --backup-dir backups