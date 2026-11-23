@echo off
title My Autonomous Agent (PC Voice + Telegram)
cd /d "C:\Users\2k24c\OneDrive\Desktop\projects\Agent\my-agent"
call .venv\Scripts\activate.bat

if not "%~1"=="" (
    python main.py %*
    exit /b
)

:: Start Telegram Bot in minimized background window
echo [1/2] Connecting Telegram Bot in background...
start "TelegramAgentBot" /min python bot.py

cls
echo ================================================================
echo  🤖 MY AUTONOMOUS AGENT (Windows 11)
echo  📱 Telegram Bot: ONLINE (https://t.me/aditya_ai_agent_bot)
echo  🎙️ Voice Input and Output: ACTIVE
echo  ----------------------------------------------------------------
echo  • Type your task and press Enter
echo  • OR just press Enter (or type 'v') to SPEAK your task!
echo  • Send voice notes or messages from phone via Telegram
echo  • Type 'exit' to quit
echo ================================================================

:loop
echo.
set "task="
set /p "task=👉 Task (or press Enter to speak): "
if /i "%task%"=="exit" goto end
if /i "%task%"=="quit" goto end
if /i "%task%"=="clear" (
    cls
    goto loop
)
if "%task%"=="" (
    python main.py --voice-input
    goto loop
)
if /i "%task%"=="v" (
    python main.py --voice-input
    goto loop
)
if /i "%task%"=="voice" (
    python main.py --voice-input
    goto loop
)

python main.py "%task%"
goto loop

:end
echo.
echo [Stopping background Telegram bot...]
taskkill /FI "WINDOWTITLE eq TelegramAgentBot*" /F >nul 2>&1
echo [Syncing to Google Drive...]
python -c "from agent.cloud_sync import sync_all; sync_all()" 2>nul
echo Goodbye!
timeout /t 2 >nul
