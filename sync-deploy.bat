@echo off
cd /d "%~dp0"
py -3.13 sync_deploy.py
pause
