@echo off
cd /d "%~dp0"
title TRADE NSE Scanner v4 (DEMO)
set OPENBLAS_NUM_THREADS=1
python -m pip install -q -r requirements.txt
python app.py --demo
pause
