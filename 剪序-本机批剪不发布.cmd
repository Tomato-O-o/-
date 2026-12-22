@echo off
setlocal
cd /d "%~dp0"
py -3.12 -X utf8 -B -u daily_batch.py --open
if errorlevel 1 pause
