@echo off
REM ==========================================================
REM  Face Recognition Attendance - one-click start
REM  Double-click this file. The first run sets everything up.
REM  Keep the project in a folder path with English letters only
REM  (dlib cannot open its model files from an Arabic path).
REM ==========================================================
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
title Face Recognition Attendance
set "PY=.venv\Scripts\python.exe"

if exist "%PY%" goto :check_admin
echo.
echo [1/3] First run: creating the Python 3.10 environment (takes a few minutes)...
py -3.10 -m venv .venv >nul 2>&1
if not exist "%PY%" python -m venv .venv
if not exist "%PY%" (
  echo.
  echo Python 3.10 was not found. Install Python 3.10 64-bit from https://www.python.org
  echo and tick "Add python.exe to PATH" during setup, then run start.bat again.
  pause
  exit /b 1
)
"%PY%" -c "import sys; sys.exit(0 if sys.version_info[:2]==(3,10) else 1)"
if errorlevel 1 (
  echo.
  echo The environment is not Python 3.10. The face library needs Python 3.10 on Windows.
  echo Delete the .venv folder, install Python 3.10, then run start.bat again.
  pause
  exit /b 1
)
"%PY%" -m pip install --upgrade pip >nul
"%PY%" -m pip install -r requirements-windows.txt
if errorlevel 1 goto :install_failed
"%PY%" -m pip install --no-deps face-recognition==1.3.0
if errorlevel 1 goto :install_failed
"%PY%" -c "import cv2, face_recognition; print('Setup OK')"
if errorlevel 1 goto :install_failed

:check_admin
if not exist ".env" (
  copy ".env.example" ".env" >nul
  echo Created the settings file .env from .env.example
)
echo.
echo [2/3] Checking the administrator account...
"%PY%" accounts.py --ensure-admin
if errorlevel 1 (
  echo.
  echo Try again: use a new username and a password of 12 characters or more.
  goto :check_admin
)

echo.
echo ==========================================================
echo   [3/3] The system is starting: http://127.0.0.1:8000
echo   Project page: http://127.0.0.1:8000/project
echo   Keep this window open while you use the system.
echo   To stop: close this window or press Ctrl+C
echo ==========================================================
start "" /min cmd /c "timeout /t 5 /nobreak >nul && start http://127.0.0.1:8000"
"%PY%" -m uvicorn main:app --host 127.0.0.1 --port 8000
echo.
echo The system has stopped.
pause
exit /b 0

:install_failed
echo.
echo Installing the libraries failed. Check the internet connection, delete the .venv folder,
echo and run start.bat again.
pause
exit /b 1
