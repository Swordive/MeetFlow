@echo off
rem Put this file in the Homingo folder next to start-meetflow.cmd.
set ROOT=%~dp0

echo Closing frontend and tunnel windows...
taskkill /fi "WINDOWTITLE eq MeetFlow frontend*" /t /f >nul 2>&1
taskkill /fi "WINDOWTITLE eq MeetFlow tunnel*" /t /f >nul 2>&1

echo Stopping backend...
cd /d "%ROOT%backend"
docker compose --profile rooms stop

echo.
echo MeetFlow is off.
timeout /t 5 >nul
