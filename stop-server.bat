@echo off
REM Stop the PyERP server and its PostgreSQL (hidden launcher).
taskkill /IM postgres.exe /F >nul 2>&1
taskkill /IM python.exe /F >nul 2>&1
taskkill /IM py.exe /F >nul 2>&1
echo PyERP stopped.