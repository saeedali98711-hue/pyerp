@echo off
REM Quick PyERP health check: web server ping + bundled PostgreSQL.
cd /d "%~dp0"
echo --- Web server (http://127.0.0.1:8069/api/ping) ---
curl.exe -s -m 5 http://127.0.0.1:8069/api/ping
echo.
echo --- PostgreSQL (127.0.0.1:5433) ---
"%~dp0pg\pgsql\bin\pg_isready.exe" -h 127.0.0.1 -p 5433
echo --- Listening ports 8069 / 5433 ---
netstat -ano | findstr /c:":8069" /c:":5433" | findstr LISTENING
pause
