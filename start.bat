@echo off
title Khang's Magic Agent - Proxy
echo ========================================
echo   Khang's Magic Agent - Starting...
echo ========================================

REM Kill any old proxy on port 8000
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8000.*LISTENING" 2^>nul') do (
    taskkill /PID %%a /F >nul 2>&1
)

cd /d "%~dp0"
echo   Proxy running at http://localhost:8000/chat.html
echo   Press Ctrl+C to stop
echo ========================================
start "" "http://localhost:8000/chat.html"
python proxy.py
pause
