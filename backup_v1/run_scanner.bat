@echo off
cd /d "%~dp0"
title NSE Day Scanner
echo Packages tapasat ahe...
python -m pip install -q -r requirements.txt
echo.
echo Dashboard: http://127.0.0.1:8770
python app.py
pause
