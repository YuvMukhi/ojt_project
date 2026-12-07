# Local Zero-Docker Startup Script for InsightForge (Windows PowerShell)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "=== 1. Seeding local backend database (if needed) ===" -ForegroundColor Cyan
Push-Location "$Root\backend"
& ".\.venv\Scripts\python.exe" "scripts\seed_data.py"
Pop-Location

Write-Host "=== 2. Starting FastAPI (127.0.0.1:8000) and Next.js (localhost:3000) ===" -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$Root\backend'; .\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$Root\frontend'; npm run dev"

Write-Host ""
Write-Host "InsightForge is starting in open full-access mode (no login required)!" -ForegroundColor Green
Write-Host "  Frontend: http://localhost:3000"
Write-Host "  Backend:  http://localhost:8000/docs"
