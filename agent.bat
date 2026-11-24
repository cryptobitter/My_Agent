@echo off
title My Autonomous Agent
cd /d "C:\Users\2k24c\OneDrive\Desktop\projects\Agent\my-agent"
call .venv\Scripts\activate.bat

python main.py %*
