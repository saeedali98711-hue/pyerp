@echo off
REM Build a single-folder PyInstaller package (optional)
cd /d "%~dp0"
py -3.13 -m pip install pyinstaller >nul 2>&1
py -3.13 -m PyInstaller --noconfirm --clean --name PyERP-v14 ^
  --add-data "erp;erp" --add-data "modules;modules" --add-data "pg;pg" ^
  --icon "deploy\pyerp.ico" main.py
echo Build finished: dist\PyERP-v14
pause