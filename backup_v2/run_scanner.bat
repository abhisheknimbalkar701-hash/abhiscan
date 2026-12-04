@echo off
cd /d "%~dp0"
title INDRA NSE Scanner v2
set OPENBLAS_NUM_THREADS=1
echo Packages tapasat ahe...
python -m pip install -q -r requirements.txt
echo.
echo Dashboard: http://127.0.0.1:8770
python app.py
pause
