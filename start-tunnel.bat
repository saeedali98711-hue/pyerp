@echo off
REM Public internet link for PyERP via Cloudflare quick tunnel.
REM Keep this running (hidden) so the link stays alive.
cd /d "%~dp0"
"%~dp0cloudflared\cloudflared.exe" tunnel --url http://localhost:8069 --no-autoupdate