@echo off
REM Start the bundled PostgreSQL server (port 5433)
"%~dp0pg\pgsql\bin\postgres.exe" -D "%~dp0pg\data" -p 5433