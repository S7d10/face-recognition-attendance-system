@echo off
REM Change the administrator username, name or password (saved in .env and the database).
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" (
  echo Run start.bat first to set up the system.
  pause
  exit /b 1
)
if not exist ".env" copy ".env.example" ".env" >nul
".venv\Scripts\python.exe" accounts.py
pause
