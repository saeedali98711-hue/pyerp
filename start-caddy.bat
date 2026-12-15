@echo off
REM PyERP behind Caddy reverse proxy (tools\Caddyfile).
REM Local test address: https://localhost:8443  ->  PyERP on 127.0.0.1:8069
REM Start PyERP first (start-server.bat), then run this.
cd /d "%~dp0"
if not exist "%~dp0tools\caddy.exe" (
  echo caddy.exe not found in tools\ - run tools\download-tools.ps1 first.
  pause
  exit /b 1
)
"%~dp0tools\caddy.exe" run --config "%~dp0tools\Caddyfile" --adapter caddyfile
pause
