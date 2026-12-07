# Local Startup Script — Unified Data Analysis & Document Studio
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "Starting Backend (127.0.0.1:8000) and Frontend (localhost:3000)..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$Root\backend'; .\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$Root\frontend'; npm run dev"

Write-Host ""
Write-Host "Workspace ready:" -ForegroundColor Green
Write-Host "  Application: http://localhost:3000"
Write-Host "  API Docs:    http://127.0.0.1:8000/docs"
