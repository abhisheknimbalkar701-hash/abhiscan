@echo off
cd /d "%~dp0"
title INDRA NSE Scanner v3.1
set OPENBLAS_NUM_THREADS=1
echo Checking packages...
python -m pip install -q -r requirements.txt
python -m pip install -q pya3 kotakneoapi pyotp >nul 2>&1
echo.
echo Dashboard: http://127.0.0.1:8770
echo Keep this window open. Close it to stop the scanner.
python app.py
pause
