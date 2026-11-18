@echo off
title Stop Telegram Agent
echo ================================================================
echo  Stopping Telegram Agent Bot...
echo ================================================================
echo.
powershell -NoProfile -Command "Get-Process -Name pythonw -ErrorAction SilentlyContinue | Stop-Process -Force"
taskkill /F /FI "WINDOWTITLE eq Telegram Agent Bot*" 2>nul
echo.
echo  ✅ Telegram Agent Bot has been completely stopped!
echo.
timeout /t 3 >nul
