@echo off
REM One-click: start PostgreSQL then run PyERP on http://127.0.0.1:8069
cd /d "%~dp0"
start "PyERP PostgreSQL" "%~dp0pg\pgsql\bin\postgres.exe" -D "%~dp0pg\data" -p 5433
timeout /t 3 /nobreak >nul
py main.py --backend postgres --pg-host 127.0.0.1 --pg-port 5433 --pg-dbname pyerp --pg-user postgres --port 8069