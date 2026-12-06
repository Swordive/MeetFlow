@echo off
rem Put this file in the Homingo folder (the one that contains "backend" and "frontend").
set ROOT=%~dp0

if not exist "%ROOT%backend" (
  echo Could not find the backend folder next to this file.
  echo Move start-meetflow.cmd into the Homingo folder and try again.
  pause
  exit /b 1
)

echo Waiting for Docker to be ready... (start Docker Desktop if it is not running)
:waitdocker
docker info >nul 2>&1
if errorlevel 1 (
  timeout /t 5 >nul
  goto waitdocker
)

echo Starting backend...
cd /d "%ROOT%backend"
docker compose --profile rooms up -d

echo Starting frontend and tunnel...
start "MeetFlow frontend" cmd /k "cd /d %ROOT%frontend && npm run build && npm run dev"
start "MeetFlow tunnel" cmd /k "devtunnel host meetflow"

echo.
echo Done. Share: https://4jr6n0fp-3000.inc1.devtunnels.ms
timeout /t 10 >nul
