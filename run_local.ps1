# Local Zero-Docker Startup Script for InsightForge (Windows PowerShell)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "=== 1. Seeding local backend database (if needed) ===" -ForegroundColor Cyan
Push-Location "$Root\backend"
& ".\.venv\Scripts\python.exe" "scripts\seed_data.py"
Pop-Location

Write-Host "=== 2. Running Better Auth SQLite migration ===" -ForegroundColor Cyan
Push-Location "$Root\frontend"
node scripts\migrate-sqlite.mjs
Pop-Location

Write-Host "=== 3. Starting FastAPI (:8000) and Next.js (:3000) ===" -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$Root\backend'; .\.venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000 --reload"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$Root\frontend'; npm run dev"

Write-Host ""
Write-Host "InsightForge is starting!" -ForegroundColor Green
Write-Host "  Frontend: http://localhost:3000"
Write-Host "  Backend:  http://localhost:8000/docs"
Write-Host ""
Write-Host "Note: When you sign up, check the Next.js terminal window for the email verification link." -ForegroundColor Yellow
