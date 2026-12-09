@echo off
REM Backup the PostgreSQL database to the backups\ folder
cd /d "%~dp0"
set PGDUMP=%~dp0pg\pgsql\bin\pg_dump.exe
py -m erp.backup --backend postgres --pg-host 127.0.0.1 --pg-port 5433 --pg-dbname pyerp --pg-user postgres --pg-dump "%PGDUMP%" --out backups
pause