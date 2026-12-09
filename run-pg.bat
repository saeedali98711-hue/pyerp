@echo off
REM Run PyERP against the bundled PostgreSQL (PostgreSQL must be started first)
cd /d "%~dp0"
py main.py --backend postgres --pg-host 127.0.0.1 --pg-port 5433 --pg-dbname pyerp --pg-user postgres --port 8069