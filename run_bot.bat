@echo off
title Telegram Agent Bot (aditya_ai_agent_bot)
cd /d "C:\Users\2k24c\OneDrive\Desktop\projects\Agent\my-agent"
call .venv\Scripts\activate.bat

cls
echo ================================================================
echo  🤖 TELEGRAM AGENT BOT IS RUNNING
echo  Bot: https://t.me/aditya_ai_agent_bot
echo ================================================================
echo.
echo Connected to Telegram. You can now message your bot from your phone!
echo Press Ctrl+C in this window to stop the bot.
echo.

python bot.py
pause
