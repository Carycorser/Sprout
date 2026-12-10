@echo off
rem Starts Sprout quietly in the background (if it isn't running already) and opens it.
cd /d "%~dp0"
where pythonw >nul 2>nul
if errorlevel 1 (
  echo Python is not installed yet, or "Add python.exe to PATH" was not ticked.
  echo Install it from python.org/downloads, then try again.
  pause
  exit /b 1
)
start "" pythonw "%~dp0server.py"
timeout /t 2 /nobreak >nul
start "" http://127.0.0.1:8765
