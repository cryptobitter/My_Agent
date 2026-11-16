@echo off
title My Autonomous Agent
cd /d "C:\Users\2k24c\OneDrive\Desktop\projects\Agent\my-agent"
call .venv\Scripts\activate.bat

if not "%~1"=="" (
    python main.py %*
    exit /b
)

cls
echo ================================================================
echo  🤖 MY AUTONOMOUS AGENT (Windows 11)
echo  Just type your task and press Enter. (Type 'exit' to quit)
echo ================================================================

:loop
echo.
set "task="
set /p "task=👉 Task: "
if "%task%"=="" goto loop
if /i "%task%"=="exit" goto end
if /i "%task%"=="quit" goto end
if /i "%task%"=="clear" (
    cls
    goto loop
)

python main.py "%task%"
goto loop

:end
echo.
echo [Syncing to Google Drive...]
python -c "from agent.cloud_sync import sync_all; sync_all()" 2>nul
echo Goodbye!
timeout /t 2 >nul
