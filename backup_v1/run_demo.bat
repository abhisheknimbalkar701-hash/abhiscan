@echo off
cd /d "%~dp0"
title NSE Day Scanner (DEMO)
python -m pip install -q -r requirements.txt
python app.py --demo
pause
