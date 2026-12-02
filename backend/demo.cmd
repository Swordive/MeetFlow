@echo off
rem One command for the hackathon demo, on this laptop (localhost). Run from the backend folder:  demo.cmd
rem Starts the stack, loads the demo organisation, runs the scripted meeting through the real API and worker,
rem checks the result, and writes demo-report.md (live result + the stored accuracy benchmarks).
rem Needs Docker Desktop. For a real (not canned) result put your Gemini key in .env first (README: "Gemini key setup").
setlocal
set DEMO_PASSWORD=Demo-Pass-2026

echo [1/5] Starting the stack ...
docker compose up -d --build || goto :fail

echo [2/5] Waiting for the API ...
set /a tries=0
:wait
docker compose exec -T api python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/api/v1/health/ready', timeout=3).status==200 else 1)" >nul 2>&1 && goto :ready
set /a tries+=1
if %tries% GEQ 40 (echo The API did not become ready. Try: docker compose logs api & goto :fail)
timeout /t 3 /nobreak >nul
goto :wait
:ready

echo [3/5] Loading the demo organisation ...
docker compose exec -T api python scripts/seed_demo.py --password %DEMO_PASSWORD% --reset-passwords --fresh || goto :fail

echo [4/5] Running the demo meeting through the pipeline ...
docker compose exec -T api python scripts/demo_run.py --password %DEMO_PASSWORD% --output /app/demo-run.json || goto :fail
docker compose cp api:/app/demo-run.json .\demo-run.json || goto :fail

echo [5/5] Writing the report ...
docker compose cp accuracy-report-rescored.json api:/app/accuracy-report-rescored.json >nul 2>&1
docker compose cp verification-field-report-v3.json api:/app/verification-field-report-v3.json >nul 2>&1
docker compose cp demo-run.json api:/app/demo-run.json >nul 2>&1
docker compose exec -T api python scripts/demo_report.py --run /app/demo-run.json --accuracy /app/accuracy-report-rescored.json --verification /app/verification-field-report-v3.json --output /app/demo-report.md || goto :fail
docker compose cp api:/app/demo-report.md .\demo-report.md || goto :fail

echo.
echo Done. Open demo-report.md. API docs: http://localhost:8001/docs   Login: anita.rao@demo.example.com / %DEMO_PASSWORD%
exit /b 0

:fail
echo.
echo Demo stopped because a step failed (see the message above).
exit /b 1
