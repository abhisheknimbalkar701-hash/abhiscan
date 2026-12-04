@echo off
cd /d "%~dp0"
title INDRA NSE Scanner v2 (DEMO)
set OPENBLAS_NUM_THREADS=1
python -m pip install -q -r requirements.txt
python app.py --demo
pause
