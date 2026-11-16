@echo off
title my-agent Web UI
cd /d "%~dp0"
call .venv\Scripts\activate.bat
echo Starting my-agent Web UI...
python web_app.py
pause
