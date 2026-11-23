@echo off
title My Agent - Voice Interaction Mode
cd /d "C:\Users\2k24c\OneDrive\Desktop\projects\Agent\my-agent"
call .venv\Scripts\activate.bat

cls
python voice_main.py
pause
