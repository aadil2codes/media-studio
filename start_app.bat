@echo off
cd /d "%~dp0"
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":5050" ^| findstr "LISTENING"') do (
    taskkill /F /PID %%a >nul 2>&1
)
echo Starting Personal Media Studio at http://127.0.0.1:5050 ...
start "" http://127.0.0.1:5050
python app.py
pause
