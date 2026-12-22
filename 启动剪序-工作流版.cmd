@echo off
setlocal
cd /d "%~dp0"
title JianXu - 127.0.0.1:18730
echo Starting local video editor at http://127.0.0.1:18730
echo Keep this window open during editing.
py -3.12 -X utf8 app.py --studio
if errorlevel 1 pause

