@echo off
setlocal
cd /d "%~dp0"
echo PyERP Setup
if exist server_url.txt (
  set /p URL=<server_url.txt
) else (
  set "URL="
)
echo URL=%URL%
echo Done
pause